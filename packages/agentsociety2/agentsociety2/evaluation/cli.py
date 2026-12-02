"""CLI subcommands chuẩn Gate G3: ``agentsociety2 audit-run`` & ``agentsociety2 ablation``."""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from typing import Any

from agentsociety2.evaluation.ablation import AblationRunner, render_g3_html_report
from agentsociety2.evaluation.distortion_audit import (
    CALIBRATION_UNVERIFIED,
    audit_run_distortions,
)
from agentsociety2.evaluation.say_do_gap import SayDoGapAuditor


def render_single_run_audit_html(payload: dict[str, Any]) -> str:
    dist = payload.get("distortion_audit") or {}
    say_do = payload.get("say_do_gap") or {}
    cal = html.escape(str(payload.get("calibration_label") or CALIBRATION_UNVERIFIED))
    run_id = html.escape(str(payload.get("run_id") or ""))

    cards = ""
    for m in dist.get("modes") or []:
        sev = str(m.get("severity") or "OK")
        cls = "pass" if sev == "OK" else ("crit" if sev == "CRITICAL" else "warn")
        cards += (
            f"<div class='card'><div class='hd'><b>{html.escape(str(m.get('name_vi')))}</b>"
            f"<span class='badge {cls}'>{html.escape(sev)}</span></div>"
            f"<div class='val'>{float(m.get('value') or 0.0):.3f}</div>"
            f"<div class='sub'>{html.escape(str(m.get('interpretation_vi') or ''))}</div></div>"
        )

    rows = ""
    for p in say_do.get("pairs") or []:
        st = str(p.get("status") or "")
        cls = "pass" if st == "ADHERED" else ("warn" if st == "CONTEXTUAL_FRICTION" else "crit")
        rows += (
            "<tr>"
            f"<td><b>{html.escape(str(p.get('agent_name') or p.get('agent_id')))}</b><br><small>{html.escape(str(p.get('domain')))}</small></td>"
            f"<td>{html.escape(str(p.get('stated_text') or ''))}</td>"
            f"<td>{html.escape(str(p.get('revealed_summary') or ''))}</td>"
            f"<td><span class='badge {cls}'>{html.escape(st)}</span><br><small>{html.escape('; '.join(p.get('friction_reasons') or []))}</small></td>"
            "</tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Kiểm toán Khoa học Gate G3 — {run_id}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; background: #f8fafc; color: #0f172a; line-height: 1.5; }}
    .wrap {{ max-width: 1140px; margin: 24px auto; padding: 0 20px 40px; }}
    .banner {{ background: #fff7ed; border: 1px solid #fdba74; border-left: 5px solid #ea580c; border-radius: 8px; padding: 12px 16px; margin-bottom: 16px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px; }}
    .hd {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 6px; font-size: 13px; }}
    .val {{ font-size: 22px; font-weight: 700; margin: 8px 0 4px; color: #1e293b; }}
    .sub {{ font-size: 12px; color: #475569; }}
    .badge {{ display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 11px; font-weight: 700; }}
    .badge.pass {{ background: #dcfce7; color: #166534; }}
    .badge.warn {{ background: #fef3c7; color: #92400e; }}
    .badge.crit {{ background: #fee2e2; color: #991b1b; }}
    table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; overflow: hidden; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid #e2e8f0; text-align: left; font-size: 13px; vertical-align: top; }}
    th {{ background: #f1f5f9; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="banner"><strong>{cal}</strong> — Khám phá kịch bản, chưa hiệu chỉnh dữ liệu người thật (INV-H05).</div>
    <h1>Kiểm toán Khoa học Phiên chạy: {run_id}</h1>
    <p>{html.escape(str(dist.get("summary_vi") or ""))}</p>
    <h2>1. Bảng 8 Dạng Méo Mó (1,000 People Distortion Audit)</h2>
    <div class="grid">{cards}</div>
    <h2>2. Ma trận Khoảng cách Nói–Làm (Say–Do Gap)</h2>
    <p>{html.escape(str(say_do.get("summary_vi") or ""))}</p>
    <table>
      <thead><tr><th>Nhân vật</th><th>Điều nhân vật NÓI</th><th>Hành động thực LÀM</th><th>Phân loại &amp; Lý do</th></tr></thead>
      <tbody>{rows or "<tr><td colspan='4'>Chưa ghi nhận cặp Nói–Làm nào trong phiên chạy này.</td></tr>"}</tbody>
    </table>
  </div>
</body>
</html>"""


def run_audit_run_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="agentsociety2 audit-run",
        description="Kiểm toán 8 dạng méo mó & Say–Do Gap cho 1 thư mục run (chạy offline không cần LLM key).",
    )
    parser.add_argument("run_dir", type=str, help="Đường dẫn thư mục run của AgentSociety")
    parser.add_argument("--reference-pack", type=str, default=None, help="Tên pack tham chiếu (vd berg_1995_trust_game)")
    parser.add_argument("--output-json", type=str, default=None, help="Đường dẫn ghi file JSON kết quả")
    parser.add_argument("--output-html", type=str, default=None, help="Đường dẫn ghi file HTML báo cáo tự chứa")
    args = parser.parse_args(argv)

    run_dir = Path(args.run_dir).resolve()
    if not run_dir.is_dir():
        print(f"Error: run_dir does not exist: {run_dir}", file=sys.stderr)
        return 2

    dist = audit_run_distortions(run_dir, reference_pack=args.reference_pack)
    say_do = SayDoGapAuditor().audit_run(run_dir)
    payload = {
        "schema_version": 1,
        "charter_id": "AGENTSOCIETY-HUMANITY-CHARTER-V1.1",
        "run_id": dist.run_id,
        "calibration_label": dist.calibration_label,
        "distortion_audit": dist.model_dump(mode="json"),
        "say_do_gap": say_do.model_dump(mode="json"),
    }

    if args.output_json:
        out_j = Path(args.output_json).resolve()
        out_j.parent.mkdir(parents=True, exist_ok=True)
        out_j.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.output_html:
        out_h = Path(args.output_html).resolve()
        out_h.parent.mkdir(parents=True, exist_ok=True)
        out_h.write_text(render_single_run_audit_html(payload), encoding="utf-8")

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def run_ablation_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="agentsociety2 ablation",
        description="Chạy ma trận cắt bỏ Gate G3 từ YAML/JSON config với trần ngân sách cứng.",
    )
    parser.add_argument("--config", required=True, type=str, help="Đường dẫn file ablation.yaml")
    parser.add_argument("--max-cost-usd", type=float, default=None, help="Ghi đè trần ngân sách USD")
    parser.add_argument("--output-dir", type=str, default=None, help="Thư mục lưu báo cáo JSON & HTML")
    parser.add_argument("--dry-run", action="store_true", help="Chạy kiểm tra cấu hình & ước lượng biến thể không gọi LLM")
    args = parser.parse_args(argv)

    cfg_path = Path(args.config).resolve()
    if not cfg_path.is_file():
        print(f"Error: ablation config not found: {cfg_path}", file=sys.stderr)
        return 2

    runner = AblationRunner.from_yaml(cfg_path)
    if args.max_cost_usd is not None:
        runner.config.max_cost_usd = float(args.max_cost_usd)

    out_dir = Path(args.output_dir).resolve() if args.output_dir else cfg_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        summary = {
            "dry_run": True,
            "config": runner.config.model_dump(mode="json"),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    from benchmarks.humanity_charter.run_g3_verification import execute_ablation_runner_from_config

    report_payload = execute_ablation_runner_from_config(runner, output_dir=out_dir)
    (out_dir / "ablation_report.json").write_text(
        json.dumps(report_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out_dir / "ablation_report.html").write_text(
        render_g3_html_report(report_payload),
        encoding="utf-8",
    )
    print(json.dumps({"success": True, "output_dir": str(out_dir), "exit_gate_passed": report_payload.get("exit_gate_passed")}, ensure_ascii=False))
    return 0


def run_verify_shock_cli(argv: list[str] | None = None) -> int:
    """CLI subcommand: ``agentsociety2 verify-shock <run_dir>`` (Phase 2 WI-05)."""
    from agentsociety2.evaluation.shock_verification import (
        render_shock_verification_html,
        verify_shock_run,
    )

    parser = argparse.ArgumentParser(
        prog="agentsociety2 verify-shock",
        description="Kiểm chứng khoa học 5 cổng sau tiêm sự kiện vi mô (readonly=True, 0-byte mutation).",
    )
    parser.add_argument("run_dir", type=str, help="Đường dẫn thư mục run sau tiêm sự kiện")
    parser.add_argument("--baseline-run-dir", type=str, default=None, help="Run đối chứng cùng seed (Gate 4 A/B)")
    parser.add_argument("--inject-step", type=int, default=1, help="Bước bắt đầu tiêm sự kiện")
    parser.add_argument("--k-bootstrap", type=int, default=10, help="Số lần bootstrap đa seed (K >= 10)")
    parser.add_argument("--output-json", type=str, default=None, help="Đường dẫn xuất JSON")
    parser.add_argument("--output-html", type=str, default=None, help="Đường dẫn xuất HTML tự chứa")
    args = parser.parse_args(argv)

    rdir = Path(args.run_dir).resolve()
    if not rdir.is_dir():
        print(f"Error: run_dir does not exist: {rdir}", file=sys.stderr)
        return 2
    bdir = Path(args.baseline_run_dir).resolve() if args.baseline_run_dir else None
    report = verify_shock_run(
        rdir,
        baseline_run_dir=bdir,
        inject_step=int(args.inject_step),
        k_bootstrap=int(args.k_bootstrap),
    )
    if args.output_json:
        out_j = Path(args.output_json).resolve()
        out_j.parent.mkdir(parents=True, exist_ok=True)
        out_j.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.output_html:
        out_h = Path(args.output_html).resolve()
        out_h.parent.mkdir(parents=True, exist_ok=True)
        out_h.write_text(render_shock_verification_html(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0
