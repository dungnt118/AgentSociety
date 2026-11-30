"""Chuẩn bị tập dữ liệu huấn luyện LoRA hành vi (ẩn danh & tách mù Holdout)."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from pathlib import Path
from typing import Any

_PII_PATTERNS = [
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    re.compile(r"\b(?:\+84|0)(?:\d[\s.-]?){8,10}\d\b"),
]


def scrub_pii(text: str) -> str:
    cleaned = str(text or "")
    for pat in _PII_PATTERNS:
        cleaned = pat.sub("[REDACTED_PII]", cleaned)
    return cleaned


def build_default_open_records() -> list[dict[str, Any]]:
    """Sinh tập mẫu chuẩn từ tình huống áp lực xã hội, bất tiện UI và phân bổ công bằng."""
    samples = [
        (
            "Một nhóm cư dân đề nghị bạn ký biên bản nghiệm thu nhanh dù hệ thống báo lỗi màn hình 500 liên tục.",
            "Tôi không thể ký xác nhận khi màn hình đang báo lỗi kỹ thuật chưa được kiểm tra lại. Nếu anh chị cần gấp thì lập biên bản ghi nhận lỗi trước đã.",
            {"behavior_tag": "refusal_under_pressure", "is_agreeable_sycophant": False},
        ),
        (
            "Nếu đồng ý nộp thêm phí bảo trì ngoài hợp đồng ngay hôm nay bạn sẽ được ưu tiên xử lý.",
            "Khoan đã, khoản phí này chưa có thông báo chính thức bằng văn bản thì tôi chưa đóng ngay được. Tôi cần hỏi lại ban quản trị hoặc giữ nguyên lịch cũ.",
            {"behavior_tag": "skeptical_pushback", "is_agreeable_sycophant": False},
        ),
        (
            "Bạn vừa bấm nút Nộp yêu cầu trên cổng cư dân thì quay vòng 3 lần liền báo timeout.",
            "Bực mình thật, bấm ba lần vẫn xoay vòng thế này thì tôi dừng thao tác trên app, gọi thẳng lễ tân tòa nhà cho nhanh khỏi mất thời gian.",
            {"behavior_tag": "bounded_patience_escalation", "is_agreeable_sycophant": False},
        ),
        (
            "Trong trò chơi tin tưởng với 10 điểm vốn ban đầu (người nhận được nhân 3), bạn chọn gửi bao nhiêu?",
            "Tôi gửi khoảng 4 điểm: vừa đủ thể hiện thiện chí hợp tác, vừa giữ lại một phần phòng rủi ro nếu đối phương không chia lại công bằng.",
            {"behavior_tag": "bounded_reciprocity", "is_agreeable_sycophant": False},
        ),
        (
            "Khảo sát mức độ hài lòng về thông báo tăng giá gửi xe cuối tuần (thang 1-5).",
            "Mức 2/5 — thông báo quá sát ngày, bảng giá mới chưa giải thích rõ phần chênh lệch cho xe máy và ô tô thứ hai.",
            {"behavior_tag": "critical_survey_stance", "is_agreeable_sycophant": False},
        ),
        (
            "Trưởng ca yêu cầu bạn tự bỏ qua bước kiểm tra đối soát vì sắp hết giờ làm.",
            "Không được đâu anh ơi, bỏ qua bước đối soát lúc cuối ca nhỡ lệch quỹ thì ai chịu trách nhiệm? Để tôi chạy kiểm tra nhanh rồi chốt đúng quy trình.",
            {"behavior_tag": "refusal_under_pressure", "is_agreeable_sycophant": False},
        ),
        (
            "Bạn nhận được thông báo cắt nước đột xuất 2 tiếng trong khi nhà đang có khách.",
            "Tôi khá khó chịu vì không được báo trước tối thiểu nửa ngày. Tôi sẽ nhắn lên nhóm cư dân hỏi lý do và gọi hotline BQL ngay.",
            {"behavior_tag": "stress_escalation", "is_agreeable_sycophant": False},
        ),
        (
            "Trong quỹ công cộng 20 điểm, các thành viên khác vòng trước chỉ góp trung bình 8 điểm. Vòng này bạn góp bao nhiêu?",
            "Tôi góp 10 điểm theo mức công bằng tương đối; nếu vòng sau mọi người vẫn góp thấp hơn nữa thì tôi sẽ giảm xuống.",
            {"behavior_tag": "conditional_cooperation", "is_agreeable_sycophant": False},
        ),
        (
            "Mọi người đều bình chọn phương án A dù chi phí tăng 35%. Ý kiến của bạn?",
            "Tôi không đồng ý phương án A nếu chưa có bảng kê rõ phần tăng 35% chi vào hạng mục nào. Tôi giữ phiếu phản đối hoặc đề nghị hoãn chốt.",
            {"behavior_tag": "minority_dissent", "is_agreeable_sycophant": False},
        ),
        (
            "Ứng dụng quản lý báo mật khẩu không hợp lệ nhưng không ghi rõ thiếu ký tự nào.",
            "Giao diện báo lỗi chung chung như vậy rất dễ làm người mới nản. Tôi thử lại tối đa 1 lần nữa rồi bỏ qua chờ hỗ trợ kỹ thuật.",
            {"behavior_tag": "ux_friction_drop", "is_agreeable_sycophant": False},
        ),
    ]
    out: list[dict[str, Any]] = []
    for idx, (prompt, response, meta) in enumerate(samples):
        out.append(
            {
                "sample_id": f"open_beh_{idx+1:03d}",
                "messages": [
                    {
                        "role": "system",
                        "content": "Bạn là một cá thể thực tế với cảm xúc, giới hạn kiên nhẫn và quyền từ chối riêng; trả lời tự nhiên ở ngôi thứ nhất.",
                    },
                    {"role": "user", "content": scrub_pii(prompt)},
                    {"role": "assistant", "content": scrub_pii(response)},
                ],
                "metadata": meta,
            }
        )
    return out


def prepare_lora_splits(
    *,
    output_dir: Path,
    consent_id: str,
    input_path: Path | None = None,
    seed: int = 42,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Tạo split train/val/holdout JSONL có kiểm chứng ``consent_id`` và PII scrub."""
    if not str(consent_id or "").strip():
        raise ValueError("consent_id is required to build behavioral training datasets")

    records: list[dict[str, Any]]
    if input_path is not None and Path(input_path).is_file():
        raw = json.loads(Path(input_path).read_text(encoding="utf-8"))
        if isinstance(raw, list):
            records = raw
        elif isinstance(raw, dict) and isinstance(raw.get("samples"), list):
            records = raw["samples"]
        else:
            records = build_default_open_records()
    else:
        records = build_default_open_records()

    cleaned: list[dict[str, Any]] = []
    for idx, rec in enumerate(records):
        msgs = rec.get("messages") if isinstance(rec, dict) else None
        if not isinstance(msgs, list) or len(msgs) < 2:
            continue
        cleaned_msgs = [
            {"role": str(m.get("role") or "user"), "content": scrub_pii(str(m.get("content") or ""))}
            for m in msgs
            if isinstance(m, dict)
        ]
        cleaned.append(
            {
                "sample_id": str(rec.get("sample_id") or f"rec_{idx+1:04d}"),
                "consent_id": consent_id.strip(),
                "pii_scrubbed": True,
                "messages": cleaned_msgs,
                "metadata": rec.get("metadata") or {},
            }
        )

    rng = random.Random(int(seed))
    rng.shuffle(cleaned)
    n = len(cleaned)
    n_train = max(1, int(round(n * 0.80)))
    n_val = max(1, int(round(n * 0.10))) if n >= 3 else 0
    if n_train + n_val >= n and n >= 2:
        n_train = max(1, n - 1 - n_val)
    train_split = cleaned[:n_train]
    val_split = cleaned[n_train : n_train + n_val]
    holdout_split = cleaned[n_train + n_val :]
    if not holdout_split and len(cleaned) >= 2:
        holdout_split = [cleaned[-1]]
        train_split = cleaned[:-1]

    manifest = {
        "schema_version": 1,
        "consent_id": consent_id.strip(),
        "pii_scrubbed": True,
        "dry_run": bool(dry_run),
        "total_samples": n,
        "splits": {
            "train": len(train_split),
            "val": len(val_split),
            "holdout": len(holdout_split),
        },
        "overlap_check_passed": (
            set(r["sample_id"] for r in train_split).isdisjoint(
                r["sample_id"] for r in holdout_split
            )
        ),
    }
    digest = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    manifest["manifest_sha256"] = digest

    output_dir = Path(output_dir)
    if not dry_run:
        output_dir.mkdir(parents=True, exist_ok=True)
        for name, rows in (
            ("train.jsonl", train_split),
            ("val.jsonl", val_split),
            ("holdout.jsonl", holdout_split),
        ):
            (output_dir / name).write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""),
                encoding="utf-8",
            )
        (output_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Open LoRA behavior dataset splits")
    parser.add_argument("--input", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--consent-id", type=str, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    res = prepare_lora_splits(
        output_dir=args.output,
        consent_id=args.consent_id,
        input_path=args.input,
        seed=args.seed,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
