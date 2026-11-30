"""Tests for G1 PersonalEpistemicMap & Novice vs. Experienced Asymmetry."""

from __future__ import annotations

from pathlib import Path

from agentsociety2.agent.epistemic_map import PersonalEpistemicMap
from agentsociety2.backend.services.urban_sim.seed_g1_mulberrylane_identities import (
    build_epistemic_seed_for_persona,
)


def test_novice_vs_experienced_epistemic_asymmetry(tmp_path: Path) -> None:
    """Novice và Experienced có bản đồ tri thức và chỉ dẫn hành vi khác nhau rõ rệt."""
    novice_seed = build_epistemic_seed_for_persona(
        group_type="BQL", home_zone="LOBBY_MAIN", experience="novice"
    )
    exp_seed = build_epistemic_seed_for_persona(
        group_type="BQL", home_zone="BQL_OFFICE", experience="experienced"
    )

    novice_map = PersonalEpistemicMap.from_seed(novice_seed, home_zone="LOBBY_MAIN")
    exp_map = PersonalEpistemicMap.from_seed(exp_seed, home_zone="BQL_OFFICE")

    nov_sum = novice_map.render_epistemic_summary()
    exp_sum = exp_map.render_epistemic_summary()

    assert len(nov_sum["unknown_web_routes"]) >= 4
    assert len(nov_sum["mastered_web_routes"]) == 0
    assert len(exp_sum["mastered_web_routes"]) >= 4
    assert len(exp_sum["unknown_web_routes"]) == 0
    # Anti-telepathy: nhóm unknown của Người Mới tuyệt đối không được rò rỉ đường dẫn /ext/ hoặc /accounting/
    assert all("/ext/" not in item and "/accounting/" not in item for item in nov_sum["unknown_web_routes"])
    assert "NGƯỜI MỚI" in nov_sum["epistemic_rule"]
    assert "KỲ CỰU" in exp_sum["epistemic_rule"]

    novice_ws = tmp_path / "novice"
    novice_map.save(novice_ws)
    reloaded = PersonalEpistemicMap.load(novice_ws)
    assert reloaded is not None
    assert reloaded.counts_summary()["unknown"] == novice_map.counts_summary()["unknown"]


def test_epistemic_transition_unknown_to_learned_to_mastered(tmp_path: Path) -> None:
    """Tác tử học được đường dẫn từ CSKH -> learned -> tự mở web -> mastered."""
    novice_seed = build_epistemic_seed_for_persona(
        group_type="BQL", home_zone="LOBBY_MAIN", experience="novice"
    )
    emap = PersonalEpistemicMap.from_seed(novice_seed, home_zone="LOBBY_MAIN")
    assert emap.web_routes["/ext/ticket"].status == "unknown"

    # Bước 2: hỏi CSKH và nhận hướng dẫn /ext/ticket
    evs_1 = emap.record_experience_from_tool_outcome(
        "ask_env",
        {"instruction": "ask_atlas_support: Cách tạo phiếu phản ánh cư dân?", "ctx": {"channel_key": "evidence_atlas"}},
        "Hướng dẫn: Bạn vào mục Chăm sóc cư dân tại https://portal.example.vn/ext/ticket để tạo phiếu phản ánh.",
        ok=True,
        step_count=2,
        sim_time="2026-06-15T09:00:00+07:00",
    )
    assert any(ev["key"] == "/ext/ticket" and ev["to_status"] == "learned" for ev in evs_1)
    assert emap.web_routes["/ext/ticket"].status == "learned"
    assert emap.web_routes["/ext/ticket"].source == "support_cskh"

    # Bước 4: tự mở web /ext/ticket thành công -> thăng hạng mastered
    evs_2 = emap.record_experience_from_tool_outcome(
        "ask_env",
        {"instruction": "navigate_web_path('/ext/ticket')"},
        "Đang mở màn hình https://portal.example.vn/ext/ticket — danh sách phản ánh cư dân.",
        ok=True,
        step_count=4,
        sim_time="2026-06-16T08:30:00+07:00",
    )
    assert any(ev["key"] == "/ext/ticket" and ev["to_status"] == "mastered" for ev in evs_2)
    assert emap.web_routes["/ext/ticket"].status == "mastered"
    assert emap.web_routes["/ext/ticket"].source == "direct_experience"
    assert len(emap.history) >= 3


def test_epistemic_map_ignores_vietnamese_slashes_and_bare_hostnames() -> None:
    """Không bắt nhầm dấu '/' tiếng Việt, trang lỗi 404 hay tên miền trần làm web_route."""
    emap = PersonalEpistemicMap()

    noisy_evs = emap.record_experience_from_tool_outcome(
        "ask_env",
        {"instruction": "observe_web_app()"},
        (
            "Đang kiểm tra hầm B1/ZB, phí/tháng, Lập/Phiếu thu, căn hộ/người dân tại "
            "https://mulberrylane.sandbox.demego.vn và trang lỗi https://mulberrylane.sandbox.demego.vn/pages/errors/error-404."
        ),
        ok=True,
        step_count=1,
        sim_time="2026-11-26T08:00:00+07:00",
    )
    assert noisy_evs == []
    assert emap.web_routes == {}

    valid_evs = emap.record_experience_from_tool_outcome(
        "ask_env",
        {"instruction": "navigate_web_path('/incidents')"},
        (
            "Đã mở https://mulberrylane.sandbox.demego.vn/incidents?tab=1 để xử lý phản ánh; "
            "có thể đối chiếu thêm tại /finance/invoices."
        ),
        ok=True,
        step_count=2,
        sim_time="2026-11-26T09:00:00+07:00",
    )
    extracted_keys = {ev["key"] for ev in valid_evs}
    assert extracted_keys == {"/incidents", "/finance/invoices"}
    assert set(emap.web_routes.keys()) == {"/incidents", "/finance/invoices"}


def test_ctx_action_classification_and_epistemic_support_detection() -> None:
    """classify_cognitive_action và epistemic_map nhận diện chính xác ask_atlas_support trong ctx."""
    from agentsociety2.agent.person import classify_cognitive_action

    fam = classify_cognitive_action(
        "ask_env",
        {
            "instruction": "Nhờ hỗ trợ lỗi đăng nhập",
            "ctx": {"action": "ask_atlas_support", "attach_screenshot": True},
        },
    )
    assert fam == "external_channel"

    emap = PersonalEpistemicMap()
    evs = emap.record_experience_from_tool_outcome(
        "ask_env",
        {
            "instruction": "Nhờ hỗ trợ xử lý phản ánh",
            "ctx": {"action": "ask_atlas_support", "channel_key": "evidence_atlas"},
        },
        "Hướng dẫn: Bạn vào mục https://portal.example.vn/feedback để tạo phiếu.",
        ok=True,
        step_count=3,
        sim_time="2026-11-26T10:00:00+07:00",
    )
    assert emap.external_channels["evidence_atlas"].status == "learned"
    assert any(ev["key"] == "/feedback" and ev["to_status"] == "learned" for ev in evs)
