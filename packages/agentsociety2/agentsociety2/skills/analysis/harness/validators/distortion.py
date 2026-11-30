"""Validator kiểm toán 8 dạng méo mó hành vi & nhãn hiệu chỉnh INV-H05 (Gate G3)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agentsociety2.evaluation.distortion_audit import (
    CALIBRATION_UNVERIFIED,
    DistortionAuditReport,
    audit_run_distortions,
)
from agentsociety2.evaluation.say_do_gap import SayDoGapAuditor
from agentsociety2.skills.analysis.harness.models import ValidationResult
from agentsociety2.skills.analysis.harness.validators._helpers import (
    blocked,
    issue,
)


def _locate_run_dir(target_path: Path) -> Path | None:
    p = Path(target_path).resolve()
    if (p / "urban_events.jsonl").is_file() or (p / "agents").is_dir() or (p / "game_report.json").is_file():
        return p
    for cand in (p / "run", p.parent / "run", p.parent):
        if (cand / "urban_events.jsonl").is_file() or (cand / "agents").is_dir() or (cand / "game_report.json").is_file():
            return cand
    return None


def validate_distortion_audit(
    target_path: Path,
    *,
    require_exploratory_banner: bool = True,
    reference_pack: str | dict[str, Any] | None = None,
    fail_on_critical: bool = False,
) -> ValidationResult:
    """Kiểm chứng báo cáo 8 dạng méo mó & Say–Do Gap + nhãn ``UNVERIFIED_EXPLORATORY`` (INV-H05)."""
    p = Path(target_path)
    issues = []

    audit_json_path = p / "scientific_audit_g3.json"
    if not audit_json_path.is_file() and (p / "data" / "scientific_audit_g3.json").is_file():
        audit_json_path = p / "data" / "scientific_audit_g3.json"

    dist_report: DistortionAuditReport | None = None
    say_do_payload: dict[str, Any] | None = None

    if audit_json_path.is_file():
        try:
            raw = json.loads(audit_json_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if isinstance(raw.get("distortion_audit"), dict):
                    dist_report = DistortionAuditReport.model_validate(raw["distortion_audit"])
                elif "modes" in raw:
                    dist_report = DistortionAuditReport.model_validate(raw)
                if isinstance(raw.get("say_do_gap"), dict):
                    say_do_payload = raw["say_do_gap"]
        except (OSError, ValueError) as exc:
            issues.append(
                issue(
                    "distortion_audit_invalid_json",
                    phase="refine",
                    message=f"scientific_audit_g3.json không hợp lệ: {exc}",
                    fix_hint="Chạy lại `agentsociety2 audit-run <run_dir>` để tái tạo kiểm toán G3.",
                )
            )
            return blocked(issues)

    if dist_report is None:
        run_dir = _locate_run_dir(p)
        if run_dir is None:
            issues.append(
                issue(
                    "distortion_audit_target_missing",
                    phase="refine",
                    message=f"Không tìm thấy dữ liệu run hoặc scientific_audit_g3.json tại {p}",
                    fix_hint="Truyền đường dẫn run_dir hoặc sinh scientific_audit_g3.json qua `agentsociety2 audit-run`.",
                )
            )
            return blocked(issues)
        dist_report = audit_run_distortions(run_dir, reference_pack=reference_pack)
        say_do_payload = SayDoGapAuditor().audit_run(run_dir).model_dump(mode="json")

    if len(dist_report.modes) != 8:
        issues.append(
            issue(
                "distortion_incomplete_modes",
                phase="refine",
                message=f"Báo cáo kiểm toán méo mó chỉ có {len(dist_report.modes)}/8 dạng.",
                fix_hint="Đảm bảo evaluate_8_distortions trả đủ 8 dạng méo mó 1,000 People.",
            )
        )

    cal = str(dist_report.calibration_label or "").strip()
    if require_exploratory_banner and cal not in {CALIBRATION_UNVERIFIED, "CALIBRATED_EMPIRICAL"}:
        issues.append(
            issue(
                "calibration_banner_missing",
                phase="produce",
                message="Thiếu nhãn hiệu chỉnh hợp lệ INV-H05 (UNVERIFIED_EXPLORATORY hoặc CALIBRATED_EMPIRICAL).",
                fix_hint="Gắn nhãn calibration_label='UNVERIFIED_EXPLORATORY' theo Hiến pháp INV-H05.",
            )
        )

    if fail_on_critical and dist_report.critical_count > 0:
        crit_names = ", ".join(m.mode_id for m in dist_report.modes if m.severity == "CRITICAL")
        issues.append(
            issue(
                "distortion_critical_detected",
                phase="refine",
                message=f"Phát hiện {dist_report.critical_count} dạng méo mó CRITICAL: {crit_names}",
                fix_hint="Kiểm tra lại phân phối tác tử / tham số hoặc xem chi tiết trong Distortion Scorecard.",
            )
        )

    if issues:
        return blocked(issues)

    return ValidationResult(
        status="PASS",
        issues=[],
        recommended_next_step=(
            f"Distortion audit PASS ({len(dist_report.modes)}/8 modes, "
            f"critical={dist_report.critical_count}, calibration={cal}, "
            f"say_do_pairs={(say_do_payload or {}).get('total_pairs_evaluated', 0)})"
        ),
    )
