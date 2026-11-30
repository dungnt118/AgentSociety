"""Trình huấn luyện Open LoRA cho GPU Hành vi (PEFT/QLoRA + hỗ trợ ``--dry-run`` trên CPU)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml


def validate_training_plan(config_path: Path, data_dir: Path | None = None) -> dict[str, Any]:
    """Xác thực YAML LoRA, kiểm tra split không rò rỉ dữ liệu & ước tính thông số huấn luyện."""
    cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError("lora_config.yaml must parse as a mapping")
    model_cfg = cfg.get("model") or {}
    lora_cfg = cfg.get("lora") or {}
    train_cfg = cfg.get("training") or {}
    ds_cfg = cfg.get("dataset") or {}

    if not model_cfg.get("base_model"):
        raise ValueError("model.base_model is required")
    if int(lora_cfg.get("r") or 0) <= 0:
        raise ValueError("lora.r must be positive")
    if not ds_cfg.get("require_consent_audit") or not ds_cfg.get("require_pii_scrub"):
        raise ValueError("dataset must enforce consent_audit and pii_scrub")

    manifest_info: dict[str, Any] = {}
    if data_dir is not None and (Path(data_dir) / "manifest.json").is_file():
        manifest_info = json.loads(
            (Path(data_dir) / "manifest.json").read_text(encoding="utf-8")
        )
        if not manifest_info.get("overlap_check_passed", False):
            raise ValueError("Train/holdout overlap detected in manifest.json")
        if not str(manifest_info.get("consent_id") or "").strip():
            raise ValueError("manifest.json missing consent_id")

    return {
        "status": "VALIDATED_DRY_RUN",
        "base_model": str(model_cfg["base_model"]),
        "lora_r": int(lora_cfg["r"]),
        "lora_alpha": int(lora_cfg.get("lora_alpha") or 32),
        "target_modules": list(lora_cfg.get("target_modules") or []),
        "learning_rate": float(train_cfg.get("learning_rate") or 1.5e-4),
        "epochs": int(train_cfg.get("num_train_epochs") or 3),
        "data_manifest": manifest_info,
    }


def run_lora_training(
    *,
    config_path: Path,
    data_dir: Path,
    output_dir: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    plan = validate_training_plan(config_path, data_dir=data_dir)
    if dry_run:
        return plan

    try:
        import torch  # type: ignore[import-not-found]
        from datasets import load_dataset  # type: ignore[import-not-found]
        from peft import LoraConfig  # type: ignore[import-not-found]
        from transformers import AutoModelForCausalLM, AutoTokenizer  # type: ignore[import-not-found]
        from trl import SFTConfig, SFTTrainer  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Full GPU training requires `torch`, `transformers`, `datasets`, `peft`, and `trl`. "
            "Use `--dry-run` on CPU environments."
        ) from exc

    cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    base_model = cfg["model"]["base_model"]
    lora = LoraConfig(
        r=int(cfg["lora"]["r"]),
        lora_alpha=int(cfg["lora"]["lora_alpha"]),
        lora_dropout=float(cfg["lora"]["lora_dropout"]),
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=list(cfg["lora"]["target_modules"]),
    )
    tokenizer = AutoTokenizer.from_pretrained(base_model)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    model = AutoModelForCausalLM.from_pretrained(
        base_model,
        torch_dtype=torch.bfloat16 if torch.cuda.is_available() else torch.float32,
        device_map="auto",
    )
    ds = load_dataset(
        "json",
        data_files={
            "train": str(Path(data_dir) / "train.jsonl"),
            "eval": str(Path(data_dir) / "val.jsonl"),
        },
    )
    sft_cfg = SFTConfig(
        output_dir=str(output_dir),
        num_train_epochs=int(cfg["training"]["num_train_epochs"]),
        per_device_train_batch_size=int(cfg["training"]["per_device_train_batch_size"]),
        gradient_accumulation_steps=int(cfg["training"]["gradient_accumulation_steps"]),
        learning_rate=float(cfg["training"]["learning_rate"]),
        logging_steps=10,
        save_strategy="epoch",
        eval_strategy="epoch",
        seed=int(cfg["training"].get("seed", 42)),
    )
    trainer = SFTTrainer(
        model=model,
        args=sft_cfg,
        train_dataset=ds["train"],
        eval_dataset=ds["eval"],
        peft_config=lora,
        processing_class=tokenizer,
    )
    trainer.train()
    trainer.save_model(str(output_dir))
    return {"status": "TRAINED", "output_dir": str(output_dir), **plan}


def main() -> None:
    parser = argparse.ArgumentParser(description="Train Open LoRA Behavior Model")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("./behavior_lora_ckpt"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    res = run_lora_training(
        config_path=args.config,
        data_dir=args.data_dir,
        output_dir=args.output_dir,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
