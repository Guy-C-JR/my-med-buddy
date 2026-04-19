#!/usr/bin/env python3
"""
MedBuddy AI - Run Custom Trained Model
Use your fine-tuned model for drug interaction queries
"""

import os
import argparse
import torch
from pathlib import Path
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Check for required packages
try:
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from peft import PeftModel
except ImportError as e:
    print(f"""
❌ Missing required packages. Install them with:

    pip install transformers peft bitsandbytes torch accelerate

Error: {e}
""")
    exit(1)


class MedBuddyCustomModel:
    """Run inference with your custom fine-tuned MedBuddy model"""

    def __init__(self, model_path: str, base_model: str = "mistralai/Mistral-7B-v0.1"):
        """
        Initialize the custom model

        Args:
            model_path: Path to your fine-tuned model (LoRA weights)
            base_model: The base model used for fine-tuning
        """
        self.model_path = model_path
        self.base_model = base_model

        logger.info(f"Loading model from {model_path}")

        # Quantization config
        bnb_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16,
            bnb_4bit_use_double_quant=True,
        )

        # Load base model
        self.model = AutoModelForCausalLM.from_pretrained(
            base_model,
            quantization_config=bnb_config,
            device_map="auto",
            torch_dtype=torch.float16,
        )

        # Load LoRA weights
        self.model = PeftModel.from_pretrained(self.model, model_path)
        self.model.eval()

        # Load tokenizer
        self.tokenizer = AutoTokenizer.from_pretrained(base_model)
        self.tokenizer.pad_token = self.tokenizer.eos_token

        logger.info("Model loaded successfully!")

    def generate(self, instruction: str, input_text: str = "", max_new_tokens: int = 256):
        """
        Generate a response for a drug-related query

        Args:
            instruction: The question or instruction
            input_text: Optional additional input
            max_new_tokens: Maximum tokens to generate
        """
        # Format prompt (same format as training)
        if input_text:
            prompt = f"### Instruction:\n{instruction}\n\n### Input:\n{input_text}\n\n### Response:\n"
        else:
            prompt = f"### Instruction:\n{instruction}\n\n### Response:\n"

        # Tokenize
        inputs = self.tokenizer(prompt, return_tensors="pt").to(self.model.device)

        # Generate
        with torch.no_grad():
            outputs = self.model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=True,
                temperature=0.7,
                top_p=0.9,
                repetition_penalty=1.1,
                pad_token_id=self.tokenizer.eos_token_id,
            )

        # Decode
        response = self.tokenizer.decode(outputs[0], skip_special_tokens=True)

        # Extract just the response part
        if "### Response:" in response:
            response = response.split("### Response:")[-1].strip()

        return response

    def check_interaction(self, drug1: str, drug2: str):
        """Check interaction between two drugs"""
        instruction = f"What happens when {drug1} is taken with {drug2}? Describe any drug interactions, severity, and recommendations."
        return self.generate(instruction)

    def get_drug_info(self, drug_name: str):
        """Get information about a drug"""
        instruction = f"Tell me about {drug_name}. Include its drug class, common uses, and important drug interactions."
        return self.generate(instruction)

    def check_medications(self, medications: list):
        """Check interactions between multiple medications"""
        meds_str = ", ".join(medications)
        instruction = f"A patient is taking the following medications: {meds_str}. Check for any drug-drug interactions and provide recommendations."
        return self.generate(instruction, max_new_tokens=512)


def find_model_path():
    """Find the trained model"""
    possible_paths = [
        Path(__file__).resolve().parents[3] / "ai-model" / "models" / "medbuddy-7b-qlora" / "final",
        Path(__file__).parent.parent.parent / "models" / "medbuddy-7b-qlora" / "final",
    ]

    for path in possible_paths:
        if path.exists():
            return str(path)

    return None


def interactive_demo(model_path: str):
    """Run interactive demo with custom model"""
    print("""
╔══════════════════════════════════════════════════════════════╗
║      MedBuddy AI - Custom Model Interactive Demo             ║
╚══════════════════════════════════════════════════════════════╝
""")

    # Load model
    try:
        model = MedBuddyCustomModel(model_path)
    except Exception as e:
        print(f"❌ Failed to load model: {e}")
        return

    print("\n✅ Model loaded! Try these commands:")
    print("  • 'interaction warfarin aspirin'")
    print("  • 'info metformin'")
    print("  • 'check warfarin, aspirin, omeprazole'")
    print("  • 'quit' to exit\n")

    while True:
        try:
            user_input = input("You: ").strip()

            if not user_input:
                continue

            if user_input.lower() in ['quit', 'exit', 'q']:
                print("\n👋 Goodbye!")
                break

            # Parse command
            if user_input.lower().startswith('interaction '):
                parts = user_input[12:].split()
                if len(parts) >= 2:
                    response = model.check_interaction(parts[0], parts[1])
                else:
                    response = "Usage: interaction <drug1> <drug2>"

            elif user_input.lower().startswith('info '):
                drug = user_input[5:].strip()
                response = model.get_drug_info(drug)

            elif user_input.lower().startswith('check '):
                meds = [m.strip() for m in user_input[6:].split(',')]
                response = model.check_medications(meds)

            else:
                # General query
                response = model.generate(user_input)

            print(f"\n🤖 MedBuddy: {response}\n")

        except KeyboardInterrupt:
            print("\n\n👋 Goodbye!")
            break
        except Exception as e:
            print(f"\n❌ Error: {e}\n")


def main():
    parser = argparse.ArgumentParser(description="Run MedBuddy custom trained model")
    parser.add_argument("--model", type=str, help="Path to trained model")
    parser.add_argument("--base", type=str, default="mistralai/Mistral-7B-v0.1", help="Base model name")
    args = parser.parse_args()

    # Find model
    model_path = args.model or find_model_path()

    if not model_path:
        print("""
❌ No trained model found!

To train a model:
    python src/training/finetune_qlora.py

Or specify model path:
    python src/inference/run_custom_model.py --model /path/to/model

Expected model location:
    ./ai-model/models/medbuddy-7b-qlora/final
""")
        return

    print(f"Using model: {model_path}")
    interactive_demo(model_path)


if __name__ == "__main__":
    main()
