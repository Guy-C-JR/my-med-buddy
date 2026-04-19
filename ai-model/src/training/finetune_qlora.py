#!/usr/bin/env python3
"""
MedBuddy AI - QLoRA Fine-tuning Script
Fine-tune a base model on drug interaction data using QLoRA (4-bit quantization)
Works on consumer GPUs with 24GB+ VRAM (RTX 3090, 4090, A6000)
"""

import os
import json
import torch
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Check for required packages
try:
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        BitsAndBytesConfig,
        TrainingArguments,
        Trainer,
        DataCollatorForLanguageModeling,
    )
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from datasets import Dataset, load_dataset
    from trl import SFTTrainer
except ImportError as e:
    print(f"""
❌ Missing required packages. Install them with:

    pip install transformers datasets accelerate peft bitsandbytes trl torch

Error: {e}
""")
    exit(1)


@dataclass
class TrainingConfig:
    """Training configuration"""
    # Model
    base_model: str = "mistralai/Mistral-7B-v0.1"  # or "meta-llama/Llama-2-7b-hf"

    # Paths
    data_path: str = None  # Will be auto-detected
    output_dir: str = None  # Will be auto-set

    # LoRA config
    lora_r: int = 64
    lora_alpha: int = 128
    lora_dropout: float = 0.05

    # Training
    num_train_epochs: int = 3
    per_device_train_batch_size: int = 4
    gradient_accumulation_steps: int = 4
    learning_rate: float = 2e-4
    max_seq_length: int = 512
    warmup_ratio: float = 0.03

    # Quantization
    use_4bit: bool = True
    bnb_4bit_compute_dtype: str = "float16"
    bnb_4bit_quant_type: str = "nf4"

    # Misc
    logging_steps: int = 10
    save_steps: int = 100
    eval_steps: int = 100
    seed: int = 42


def find_data_path():
    """Find the training data file"""
    possible_paths = [
        Path(__file__).resolve().parents[3] / "data" / "processed" / "training_data_comprehensive_plus_clinpgx_plus_pubchem.jsonl",
        Path(__file__).resolve().parents[3] / "data" / "processed" / "training_data_comprehensive_plus_clinpgx.jsonl",
        Path(__file__).resolve().parents[3] / "data" / "processed" / "training_data_comprehensive.jsonl",
        Path(__file__).parent.parent.parent.parent / "data" / "processed" / "training_data_comprehensive_plus_clinpgx_plus_pubchem.jsonl",
        Path(__file__).parent.parent.parent.parent / "data" / "processed" / "training_data_comprehensive_plus_clinpgx.jsonl",
        Path(__file__).parent.parent.parent.parent / "data" / "processed" / "training_data_comprehensive.jsonl",
    ]

    for path in possible_paths:
        if path.exists():
            return str(path)

    raise FileNotFoundError(
        "Could not find training_data_comprehensive_plus_clinpgx_plus_pubchem.jsonl, "
        "training_data_comprehensive_plus_clinpgx.jsonl, or training_data_comprehensive.jsonl"
    )


def load_training_data(data_path: str, max_samples: int = None):
    """Load and format training data"""
    logger.info(f"Loading training data from {data_path}")

    samples = []
    with open(data_path, 'r') as f:
        for line in f:
            sample = json.loads(line)
            samples.append(sample)
            if max_samples and len(samples) >= max_samples:
                break

    logger.info(f"Loaded {len(samples)} training samples")

    # Format as instruction-following
    formatted = []
    for sample in samples:
        instruction = sample.get('instruction', '')
        input_text = sample.get('input', '')
        output = sample.get('output', '')

        if input_text:
            prompt = f"### Instruction:\n{instruction}\n\n### Input:\n{input_text}\n\n### Response:\n{output}"
        else:
            prompt = f"### Instruction:\n{instruction}\n\n### Response:\n{output}"

        formatted.append({"text": prompt})

    return Dataset.from_list(formatted)


def setup_model_and_tokenizer(config: TrainingConfig):
    """Load model with quantization and setup tokenizer"""
    logger.info(f"Loading base model: {config.base_model}")

    # Quantization config for 4-bit
    if config.use_4bit:
        bnb_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type=config.bnb_4bit_quant_type,
            bnb_4bit_compute_dtype=getattr(torch, config.bnb_4bit_compute_dtype),
            bnb_4bit_use_double_quant=True,
        )
    else:
        bnb_config = None

    # Load model
    model = AutoModelForCausalLM.from_pretrained(
        config.base_model,
        quantization_config=bnb_config,
        device_map="auto",
        trust_remote_code=True,
        torch_dtype=torch.float16,
    )

    # Prepare for k-bit training
    model = prepare_model_for_kbit_training(model)

    # LoRA config
    lora_config = LoraConfig(
        r=config.lora_r,
        lora_alpha=config.lora_alpha,
        lora_dropout=config.lora_dropout,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )

    # Apply LoRA
    model = get_peft_model(model, lora_config)
    model.print_trainable_parameters()

    # Load tokenizer
    tokenizer = AutoTokenizer.from_pretrained(config.base_model)
    tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "right"

    return model, tokenizer


def train(config: TrainingConfig):
    """Main training function"""

    # Auto-detect paths
    if config.data_path is None:
        config.data_path = find_data_path()

    if config.output_dir is None:
        config.output_dir = str(Path(config.data_path).parent.parent.parent / "models" / "medbuddy-7b-qlora")

    os.makedirs(config.output_dir, exist_ok=True)

    # Load data
    dataset = load_training_data(config.data_path)

    # Split into train/eval
    split = dataset.train_test_split(test_size=0.05, seed=config.seed)
    train_dataset = split["train"]
    eval_dataset = split["test"]

    logger.info(f"Train samples: {len(train_dataset)}, Eval samples: {len(eval_dataset)}")

    # Setup model
    model, tokenizer = setup_model_and_tokenizer(config)

    # Training arguments
    training_args = TrainingArguments(
        output_dir=config.output_dir,
        num_train_epochs=config.num_train_epochs,
        per_device_train_batch_size=config.per_device_train_batch_size,
        gradient_accumulation_steps=config.gradient_accumulation_steps,
        learning_rate=config.learning_rate,
        warmup_ratio=config.warmup_ratio,
        logging_steps=config.logging_steps,
        save_steps=config.save_steps,
        eval_steps=config.eval_steps,
        evaluation_strategy="steps",
        save_strategy="steps",
        load_best_model_at_end=True,
        fp16=True,
        optim="paged_adamw_8bit",
        report_to="none",  # or "wandb" if you have it
        seed=config.seed,
    )

    # Trainer
    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=train_dataset,
        eval_dataset=eval_dataset,
        tokenizer=tokenizer,
        dataset_text_field="text",
        max_seq_length=config.max_seq_length,
    )

    # Train!
    logger.info("Starting training...")
    trainer.train()

    # Save final model
    final_path = os.path.join(config.output_dir, "final")
    trainer.save_model(final_path)
    tokenizer.save_pretrained(final_path)

    logger.info(f"Training complete! Model saved to {final_path}")

    return final_path


def main():
    """Main entry point"""
    print("""
╔══════════════════════════════════════════════════════════════╗
║         MedBuddy AI - QLoRA Fine-tuning Script               ║
║                                                              ║
║  This will fine-tune a 7B model on your drug interaction     ║
║  data using QLoRA (4-bit quantization).                      ║
║                                                              ║
║  Requirements:                                               ║
║    - NVIDIA GPU with 24GB+ VRAM (RTX 3090/4090/A6000)        ║
║    - ~50GB disk space                                        ║
║    - Training time: 8-12 hours                               ║
╚══════════════════════════════════════════════════════════════╝
""")

    # Check GPU
    if not torch.cuda.is_available():
        print("❌ CUDA not available. GPU required for training.")
        print("   For CPU-only testing, reduce batch size and model size significantly.")
        response = input("Continue anyway? (y/n): ")
        if response.lower() != 'y':
            return
    else:
        gpu_name = torch.cuda.get_device_name(0)
        gpu_mem = torch.cuda.get_device_properties(0).total_memory / 1e9
        print(f"✅ GPU detected: {gpu_name} ({gpu_mem:.1f}GB)")

    # Configuration
    config = TrainingConfig()

    # Show config
    print(f"\nConfiguration:")
    print(f"  Base model: {config.base_model}")
    print(f"  LoRA rank: {config.lora_r}")
    print(f"  Epochs: {config.num_train_epochs}")
    print(f"  Batch size: {config.per_device_train_batch_size} x {config.gradient_accumulation_steps}")
    print(f"  Learning rate: {config.learning_rate}")

    # Confirm
    response = input("\nStart training? (y/n): ")
    if response.lower() != 'y':
        print("Cancelled.")
        return

    # Train
    model_path = train(config)

    print(f"""
╔══════════════════════════════════════════════════════════════╗
║                    Training Complete!                        ║
╚══════════════════════════════════════════════════════════════╝

Your model is saved at: {model_path}

To use it:
    python src/inference/run_custom_model.py --model {model_path}

Or integrate into MedBuddy:
    ai = MedBuddyAI(llm_backend="custom", model_path="{model_path}")
""")


if __name__ == "__main__":
    main()
