"""
MedBuddy Training Pipeline
Custom training loop for the MedBuddy LLM with drug domain specialization.
"""

import os
import math
import json
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Tuple
from pathlib import Path
from datetime import datetime

import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader, DistributedSampler
from torch.optim import AdamW
from torch.optim.lr_scheduler import CosineAnnealingLR, LambdaLR
from torch.cuda.amp import GradScaler, autocast
import torch.distributed as dist

# Attempt to import optional dependencies
try:
    from transformers import AutoTokenizer
    HAS_TRANSFORMERS = True
except ImportError:
    HAS_TRANSFORMERS = False

try:
    import wandb
    HAS_WANDB = True
except ImportError:
    HAS_WANDB = False

# Import model
import sys
sys.path.append(str(Path(__file__).parent.parent))
from model.architecture import MedBuddyForCausalLM, MedBuddyConfig


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class TrainingConfig:
    """Training configuration."""
    # Model
    model_size: str = "medbuddy-7b"
    resume_from_checkpoint: Optional[str] = None

    # Data
    train_data_path: str = "data/processed/train"
    eval_data_path: str = "data/processed/eval"
    max_seq_length: int = 4096

    # Training
    num_train_epochs: int = 3
    per_device_train_batch_size: int = 4
    per_device_eval_batch_size: int = 4
    gradient_accumulation_steps: int = 8

    # Optimizer
    learning_rate: float = 2e-5
    weight_decay: float = 0.1
    adam_beta1: float = 0.9
    adam_beta2: float = 0.95
    adam_epsilon: float = 1e-8
    max_grad_norm: float = 1.0

    # Scheduler
    lr_scheduler_type: str = "cosine"
    warmup_ratio: float = 0.03

    # Precision
    bf16: bool = True
    tf32: bool = True

    # Checkpointing
    output_dir: str = "checkpoints"
    save_steps: int = 500
    save_total_limit: int = 3
    logging_steps: int = 10
    eval_steps: int = 500

    # Distributed
    local_rank: int = -1
    world_size: int = 1

    # Logging
    use_wandb: bool = True
    wandb_project: str = "medbuddy-llm"
    wandb_run_name: Optional[str] = None

    # Drug domain
    drug_context_ratio: float = 0.3  # Ratio of samples with drug context injection


class DrugInstructDataset(Dataset):
    """
    Dataset for drug instruction tuning.
    Loads instruction-response pairs with optional drug context.
    """

    def __init__(
        self,
        data_path: str,
        tokenizer,
        max_seq_length: int = 4096,
        drug_context_ratio: float = 0.3,
    ):
        self.tokenizer = tokenizer
        self.max_seq_length = max_seq_length
        self.drug_context_ratio = drug_context_ratio

        # Load data
        self.samples = []
        data_path = Path(data_path)

        for file in data_path.glob("*.jsonl"):
            with open(file) as f:
                for line in f:
                    sample = json.loads(line)
                    self.samples.append(sample)

        logger.info(f"Loaded {len(self.samples)} training samples from {data_path}")

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> Dict[str, torch.Tensor]:
        sample = self.samples[idx]

        # Format instruction-response
        instruction = sample.get("instruction", "")
        input_text = sample.get("input", "")
        response = sample.get("response", sample.get("output", ""))
        drug_context = sample.get("drug_context", "")

        # Build prompt
        if drug_context:
            prompt = f"### Drug Context:\n{drug_context}\n\n"
        else:
            prompt = ""

        if input_text:
            prompt += f"### Instruction:\n{instruction}\n\n### Input:\n{input_text}\n\n### Response:\n"
        else:
            prompt += f"### Instruction:\n{instruction}\n\n### Response:\n"

        full_text = prompt + response + self.tokenizer.eos_token

        # Tokenize
        encoded = self.tokenizer(
            full_text,
            truncation=True,
            max_length=self.max_seq_length,
            padding="max_length",
            return_tensors="pt",
        )

        input_ids = encoded["input_ids"].squeeze(0)
        attention_mask = encoded["attention_mask"].squeeze(0)

        # Create labels (mask prompt tokens with -100)
        labels = input_ids.clone()
        prompt_length = len(self.tokenizer(prompt, add_special_tokens=False)["input_ids"])
        labels[:prompt_length] = -100

        # Drug IDs if available
        drug_ids = None
        if "drug_ids" in sample:
            drug_ids = torch.tensor(sample["drug_ids"], dtype=torch.long)

        result = {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
            "labels": labels,
        }

        if drug_ids is not None:
            result["drug_ids"] = drug_ids

        return result


def collate_fn(batch: List[Dict[str, torch.Tensor]]) -> Dict[str, torch.Tensor]:
    """Custom collate function for variable-length drug IDs."""
    result = {
        "input_ids": torch.stack([b["input_ids"] for b in batch]),
        "attention_mask": torch.stack([b["attention_mask"] for b in batch]),
        "labels": torch.stack([b["labels"] for b in batch]),
    }

    # Handle drug IDs (may be variable length)
    if "drug_ids" in batch[0] and batch[0]["drug_ids"] is not None:
        max_drugs = max(len(b.get("drug_ids", [])) for b in batch)
        if max_drugs > 0:
            drug_ids = torch.zeros(len(batch), max_drugs, dtype=torch.long)
            for i, b in enumerate(batch):
                if "drug_ids" in b and b["drug_ids"] is not None:
                    drug_ids[i, :len(b["drug_ids"])] = b["drug_ids"]
            result["drug_ids"] = drug_ids

    return result


class MedBuddyTrainer:
    """
    Custom trainer for MedBuddy LLM.
    Supports distributed training, mixed precision, and gradient checkpointing.
    """

    def __init__(
        self,
        model: MedBuddyForCausalLM,
        config: TrainingConfig,
        tokenizer,
        train_dataset: Dataset,
        eval_dataset: Optional[Dataset] = None,
    ):
        self.model = model
        self.config = config
        self.tokenizer = tokenizer
        self.train_dataset = train_dataset
        self.eval_dataset = eval_dataset

        # Setup device
        self.device = self._setup_device()
        self.model.to(self.device)

        # Setup distributed training
        self.is_distributed = config.local_rank >= 0
        if self.is_distributed:
            self.model = nn.parallel.DistributedDataParallel(
                self.model,
                device_ids=[config.local_rank],
                output_device=config.local_rank,
            )

        # Setup optimizer and scheduler
        self.optimizer = self._create_optimizer()
        self.scheduler = None  # Created after knowing total steps

        # Mixed precision
        self.scaler = GradScaler() if config.bf16 else None
        if config.tf32:
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.allow_tf32 = True

        # Tracking
        self.global_step = 0
        self.epoch = 0
        self.best_eval_loss = float("inf")

        # Setup logging
        if config.use_wandb and HAS_WANDB:
            self._setup_wandb()

    def _setup_device(self) -> torch.device:
        """Setup compute device."""
        if self.config.local_rank >= 0:
            torch.cuda.set_device(self.config.local_rank)
            return torch.device("cuda", self.config.local_rank)
        elif torch.cuda.is_available():
            return torch.device("cuda")
        else:
            return torch.device("cpu")

    def _create_optimizer(self) -> AdamW:
        """Create AdamW optimizer with weight decay."""
        # Separate parameters for weight decay
        decay_params = []
        no_decay_params = []

        for name, param in self.model.named_parameters():
            if not param.requires_grad:
                continue
            if "bias" in name or "norm" in name:
                no_decay_params.append(param)
            else:
                decay_params.append(param)

        optimizer_groups = [
            {"params": decay_params, "weight_decay": self.config.weight_decay},
            {"params": no_decay_params, "weight_decay": 0.0},
        ]

        return AdamW(
            optimizer_groups,
            lr=self.config.learning_rate,
            betas=(self.config.adam_beta1, self.config.adam_beta2),
            eps=self.config.adam_epsilon,
        )

    def _create_scheduler(self, num_training_steps: int):
        """Create learning rate scheduler."""
        num_warmup_steps = int(num_training_steps * self.config.warmup_ratio)

        if self.config.lr_scheduler_type == "cosine":
            def lr_lambda(current_step: int):
                if current_step < num_warmup_steps:
                    return float(current_step) / float(max(1, num_warmup_steps))
                progress = float(current_step - num_warmup_steps) / float(
                    max(1, num_training_steps - num_warmup_steps)
                )
                return max(0.0, 0.5 * (1.0 + math.cos(math.pi * progress)))

            self.scheduler = LambdaLR(self.optimizer, lr_lambda)
        else:
            self.scheduler = CosineAnnealingLR(
                self.optimizer,
                T_max=num_training_steps,
            )

    def _setup_wandb(self):
        """Setup Weights & Biases logging."""
        if self._is_main_process():
            wandb.init(
                project=self.config.wandb_project,
                name=self.config.wandb_run_name or f"medbuddy-{datetime.now().strftime('%Y%m%d_%H%M%S')}",
                config=vars(self.config),
            )

    def _is_main_process(self) -> bool:
        """Check if this is the main process."""
        return self.config.local_rank <= 0

    def train(self):
        """Main training loop."""
        # Create dataloader
        if self.is_distributed:
            sampler = DistributedSampler(self.train_dataset)
        else:
            sampler = None

        train_dataloader = DataLoader(
            self.train_dataset,
            batch_size=self.config.per_device_train_batch_size,
            shuffle=(sampler is None),
            sampler=sampler,
            collate_fn=collate_fn,
            num_workers=4,
            pin_memory=True,
        )

        # Calculate training steps
        steps_per_epoch = len(train_dataloader) // self.config.gradient_accumulation_steps
        total_training_steps = steps_per_epoch * self.config.num_train_epochs

        # Create scheduler
        self._create_scheduler(total_training_steps)

        logger.info(f"***** Starting Training *****")
        logger.info(f"  Num examples = {len(self.train_dataset)}")
        logger.info(f"  Num epochs = {self.config.num_train_epochs}")
        logger.info(f"  Batch size = {self.config.per_device_train_batch_size}")
        logger.info(f"  Gradient accumulation steps = {self.config.gradient_accumulation_steps}")
        logger.info(f"  Total optimization steps = {total_training_steps}")

        # Resume from checkpoint if specified
        if self.config.resume_from_checkpoint:
            self._load_checkpoint(self.config.resume_from_checkpoint)

        # Training loop
        self.model.train()
        running_loss = 0.0

        for epoch in range(self.epoch, self.config.num_train_epochs):
            self.epoch = epoch

            if self.is_distributed:
                sampler.set_epoch(epoch)

            for step, batch in enumerate(train_dataloader):
                # Move batch to device
                batch = {k: v.to(self.device) for k, v in batch.items()}

                # Forward pass with mixed precision
                with autocast(enabled=self.config.bf16, dtype=torch.bfloat16):
                    outputs = self.model(
                        input_ids=batch["input_ids"],
                        attention_mask=batch["attention_mask"],
                        labels=batch["labels"],
                        drug_ids=batch.get("drug_ids"),
                    )
                    loss = outputs[0]
                    loss = loss / self.config.gradient_accumulation_steps

                # Backward pass
                if self.scaler:
                    self.scaler.scale(loss).backward()
                else:
                    loss.backward()

                running_loss += loss.item()

                # Gradient accumulation
                if (step + 1) % self.config.gradient_accumulation_steps == 0:
                    # Gradient clipping
                    if self.scaler:
                        self.scaler.unscale_(self.optimizer)
                    torch.nn.utils.clip_grad_norm_(
                        self.model.parameters(),
                        self.config.max_grad_norm,
                    )

                    # Optimizer step
                    if self.scaler:
                        self.scaler.step(self.optimizer)
                        self.scaler.update()
                    else:
                        self.optimizer.step()

                    self.scheduler.step()
                    self.optimizer.zero_grad()
                    self.global_step += 1

                    # Logging
                    if self.global_step % self.config.logging_steps == 0:
                        avg_loss = running_loss / self.config.logging_steps
                        lr = self.scheduler.get_last_lr()[0]

                        if self._is_main_process():
                            logger.info(
                                f"Epoch {epoch} | Step {self.global_step} | "
                                f"Loss: {avg_loss:.4f} | LR: {lr:.2e}"
                            )
                            if HAS_WANDB and self.config.use_wandb:
                                wandb.log({
                                    "train/loss": avg_loss,
                                    "train/learning_rate": lr,
                                    "train/epoch": epoch,
                                    "train/global_step": self.global_step,
                                })

                        running_loss = 0.0

                    # Evaluation
                    if self.eval_dataset and self.global_step % self.config.eval_steps == 0:
                        eval_loss = self.evaluate()
                        self.model.train()

                        if self._is_main_process():
                            logger.info(f"Eval Loss: {eval_loss:.4f}")
                            if HAS_WANDB and self.config.use_wandb:
                                wandb.log({
                                    "eval/loss": eval_loss,
                                    "eval/global_step": self.global_step,
                                })

                            if eval_loss < self.best_eval_loss:
                                self.best_eval_loss = eval_loss
                                self._save_checkpoint("best")

                    # Checkpointing
                    if self.global_step % self.config.save_steps == 0:
                        if self._is_main_process():
                            self._save_checkpoint(f"step_{self.global_step}")

        # Final save
        if self._is_main_process():
            self._save_checkpoint("final")

        logger.info("Training complete!")

    def evaluate(self) -> float:
        """Run evaluation and return average loss."""
        if self.eval_dataset is None:
            return 0.0

        eval_dataloader = DataLoader(
            self.eval_dataset,
            batch_size=self.config.per_device_eval_batch_size,
            shuffle=False,
            collate_fn=collate_fn,
            num_workers=2,
        )

        self.model.eval()
        total_loss = 0.0
        num_batches = 0

        with torch.no_grad():
            for batch in eval_dataloader:
                batch = {k: v.to(self.device) for k, v in batch.items()}

                with autocast(enabled=self.config.bf16, dtype=torch.bfloat16):
                    outputs = self.model(
                        input_ids=batch["input_ids"],
                        attention_mask=batch["attention_mask"],
                        labels=batch["labels"],
                        drug_ids=batch.get("drug_ids"),
                    )
                    loss = outputs[0]

                total_loss += loss.item()
                num_batches += 1

        return total_loss / num_batches if num_batches > 0 else 0.0

    def _save_checkpoint(self, name: str):
        """Save model checkpoint."""
        output_dir = Path(self.config.output_dir) / name
        output_dir.mkdir(parents=True, exist_ok=True)

        # Get model to save (unwrap DDP if needed)
        model_to_save = self.model.module if hasattr(self.model, "module") else self.model

        # Save model state
        torch.save(model_to_save.state_dict(), output_dir / "model.pt")

        # Save optimizer and scheduler
        torch.save({
            "optimizer": self.optimizer.state_dict(),
            "scheduler": self.scheduler.state_dict() if self.scheduler else None,
            "global_step": self.global_step,
            "epoch": self.epoch,
            "best_eval_loss": self.best_eval_loss,
        }, output_dir / "trainer_state.pt")

        # Save config
        with open(output_dir / "config.json", "w") as f:
            json.dump(vars(self.config), f, indent=2)

        logger.info(f"Checkpoint saved to {output_dir}")

        # Manage checkpoint limit
        self._cleanup_checkpoints()

    def _load_checkpoint(self, checkpoint_path: str):
        """Load from checkpoint."""
        checkpoint_path = Path(checkpoint_path)

        # Load model
        model_state = torch.load(checkpoint_path / "model.pt", map_location=self.device)
        model_to_load = self.model.module if hasattr(self.model, "module") else self.model
        model_to_load.load_state_dict(model_state)

        # Load trainer state
        trainer_state = torch.load(checkpoint_path / "trainer_state.pt", map_location=self.device)
        self.optimizer.load_state_dict(trainer_state["optimizer"])
        self.global_step = trainer_state["global_step"]
        self.epoch = trainer_state["epoch"]
        self.best_eval_loss = trainer_state["best_eval_loss"]

        if self.scheduler and trainer_state["scheduler"]:
            self.scheduler.load_state_dict(trainer_state["scheduler"])

        logger.info(f"Resumed from checkpoint: {checkpoint_path}")

    def _cleanup_checkpoints(self):
        """Remove old checkpoints beyond save_total_limit."""
        output_dir = Path(self.config.output_dir)
        checkpoints = [
            d for d in output_dir.iterdir()
            if d.is_dir() and d.name.startswith("step_")
        ]

        if len(checkpoints) > self.config.save_total_limit:
            # Sort by step number
            checkpoints.sort(key=lambda x: int(x.name.split("_")[1]))
            # Remove oldest
            for checkpoint in checkpoints[:-self.config.save_total_limit]:
                import shutil
                shutil.rmtree(checkpoint)
                logger.info(f"Removed old checkpoint: {checkpoint}")


def main():
    """Main training entry point."""
    import argparse

    parser = argparse.ArgumentParser(description="Train MedBuddy LLM")
    parser.add_argument("--config", type=str, help="Path to training config YAML")
    parser.add_argument("--local_rank", type=int, default=-1, help="Local rank for distributed training")
    args = parser.parse_args()

    # Load config
    config = TrainingConfig()
    if args.config:
        import yaml
        with open(args.config) as f:
            config_dict = yaml.safe_load(f)
            for k, v in config_dict.get("training", {}).items():
                if hasattr(config, k):
                    setattr(config, k, v)

    config.local_rank = args.local_rank

    # Initialize distributed training
    if config.local_rank >= 0:
        dist.init_process_group(backend="nccl")
        config.world_size = dist.get_world_size()

    # Create model
    from model.architecture import create_model
    model = create_model(config.model_size)

    # Create tokenizer
    # Note: Use a medical-domain tokenizer or train your own
    tokenizer = AutoTokenizer.from_pretrained("gpt2")  # Placeholder
    tokenizer.pad_token = tokenizer.eos_token

    # Create datasets
    train_dataset = DrugInstructDataset(
        config.train_data_path,
        tokenizer,
        config.max_seq_length,
    )

    eval_dataset = None
    if os.path.exists(config.eval_data_path):
        eval_dataset = DrugInstructDataset(
            config.eval_data_path,
            tokenizer,
            config.max_seq_length,
        )

    # Create trainer and train
    trainer = MedBuddyTrainer(
        model=model,
        config=config,
        tokenizer=tokenizer,
        train_dataset=train_dataset,
        eval_dataset=eval_dataset,
    )

    trainer.train()

    # Cleanup distributed
    if config.local_rank >= 0:
        dist.destroy_process_group()


if __name__ == "__main__":
    main()
