"""Kiểm thử Unit & API cho Nấc 2B — Optional Isometric Landmark Stamp Studio."""

from __future__ import annotations

import base64
import json
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session

from agentsociety2.backend.app import app
from agentsociety2.backend.path_security import resolve_urban_sim_stamp_image
from agentsociety2.backend.services.platform_resources import PlatformLLMConfig
from agentsociety2.backend.services.urban_sim.crypto import encrypt_secret
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.landmark_stamps import (
    BUILTIN_STAMP_PRESETS,
    decode_reference_image_data_url,
    is_raster_image_model,
    sanitize_isometric_svg,
)
from agentsociety2.backend.services.urban_sim.playback import evict_playback_cache


def _make_minimal_png_bytes(width: int = 8, height: int = 8) -> bytes:
    """Tạo PNG RGBA hợp lệ tối giản không cần Pillow."""
    raw_row = b"\x00" + (b"\x4f\x46\xe5\xff" * width)
    raw_data = raw_row * height
    compressed = zlib.compress(raw_data)

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", compressed)
        + _chunk(b"IEND", b"")
    )


def _seed_project_zone_run(tmp_path: Path) -> tuple[str, str, str, str, Path]:
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    project_id = "proj_stamp_demo"
    zone_id = "zone_lobby_01"
    run_id = "urbrun_001_stamp"
    cfg_id = "cfg_aicli_test"
    run_dir = (tmp_path / "urban_sim_runs" / "stampdemo" / run_id).resolve()
    (run_dir / "init").mkdir(parents=True, exist_ok=True)
    (run_dir / "replay").mkdir(parents=True, exist_ok=True)
    (run_dir / "state").mkdir(parents=True, exist_ok=True)

    # Snapshot cũ không có bất kỳ trường stamp_* nào
    (run_dir / "init" / "digital_map_snapshot.json").write_text(
        json.dumps(
            {
                "has_digital_map": True,
                "map_aspect_ratio": 1.6,
                "zones": [
                    {
                        "zone_key": "LOBBY_MAIN",
                        "name": "Sảnh Lễ tân",
                        "zone_type": "LOBBY",
                        "center_x_pct": 50.0,
                        "center_y_pct": 75.0,
                        "polygon_points": [[35, 65], [65, 65], [65, 85], [35, 85]],
                    }
                ],
                "checkpoints": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (run_dir / "urban_events.jsonl").write_text("", encoding="utf-8")

    with Session(engine) as sess:
        sess.add(
            PlatformLLMConfig(
                id=cfg_id,
                name="External Gateway Test",
                config_json=json.dumps(
                    [
                        {
                            "provider": "openai",
                            "base_url": "https://api.openai.com/v1",
                            "api_key_enc": encrypt_secret("sk-test-secret", tmp_path),
                            "model": "gpt-6.1-terra",
                            "coder_model": "gpt-6.2-sol",
                            "thinking": "off",
                        }
                    ]
                ),
            )
        )
        sess.flush()
        sess.add(
            UrbanSimProject(
                id=project_id,
                slug="stampdemo",
                name="Mulberry Stamp Demo",
                tick_seconds=600,
                start_time_iso="2026-11-26T08:00:00+07:00",
                has_digital_map=True,
                llm_config_id=cfg_id,
            )
        )
        sess.flush()
        sess.add(
            UrbanSimZone(
                id=zone_id,
                project_id=project_id,
                zone_key="LOBBY_MAIN",
                name="Sảnh Lễ tân",
                zone_type="LOBBY",
                description="Sảnh đón tiếp cư dân",
                center_x_pct=50.0,
                center_y_pct=75.0,
                polygon_points_json=json.dumps([[35, 65], [65, 65], [65, 85], [35, 85]]),
            )
        )
        sess.add(
            UrbanSimRun(
                id=run_id,
                project_id=project_id,
                run_number=1,
                run_dir=str(run_dir),
                status="COMPLETED",
                step_count=1,
                total_steps=1,
                active_agent_count=0,
            )
        )
        sess.commit()

    evict_playback_cache(run_dir)
    return project_id, zone_id, run_id, cfg_id, run_dir


def test_sanitize_isometric_svg_strips_xss_and_keeps_geometry():
    dirty_svg = """
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" onload="alert(1)">
      <script>fetch('https://evil.test')</script>
      <foreignObject width="100" height="100"><div>bad</div></foreignObject>
      <polygon points="128,40 220,90 128,140 36,90" fill="#38bdf8" onclick="hack()" />
      <path d="M36 90 L128 140 L128 210 L36 160 Z" fill="https://bad.url/x" stroke="#0f172a"/>
    </svg>
    """
    clean = sanitize_isometric_svg(dirty_svg)
    assert "<script" not in clean.lower()
    assert "<foreignobject" not in clean.lower()
    assert "onload" not in clean.lower()
    assert "onclick" not in clean.lower()
    assert "https://bad.url" not in clean
    assert "<polygon" in clean
    assert 'viewBox="0 0 256 256"' in clean


def test_resolve_stamp_path_rejects_traversal_and_bad_ext(tmp_path: Path):
    ok = resolve_urban_sim_stamp_image(tmp_path, "stamp_proj1_z1_abc12345.png")
    assert ok.name == "stamp_proj1_z1_abc12345.png"

    for bad_name in ("../escape.png", "sub/file.png", "bad.exe", "bad.html", "spaces in name.png"):
        with pytest.raises(HTTPException):
            resolve_urban_sim_stamp_image(tmp_path, bad_name)


def test_is_raster_image_model_detection():
    assert is_raster_image_model("gpt-image-2.6") is True
    assert is_raster_image_model("gpt-image-2.5-sunburst") is True
    assert is_raster_image_model("gpt-6.1-terra") is False
    assert is_raster_image_model("gpt-6.2-sol") is False
    assert is_raster_image_model("claude-sonnet-5-5") is False


def test_stamp_preset_upload_transform_playback_and_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    project_id, zone_id, run_id, _cfg_id, _run_dir = _seed_project_zone_run(tmp_path)
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        # 1. Catalog trả đầy đủ 8 presets & providers
        cat_resp = client.get(f"/api/v1/urban-sim/projects/{project_id}/stamps/catalog")
        assert cat_resp.status_code == 200
        cat_data = cat_resp.json()
        assert len(cat_data["presets"]) == len(BUILTIN_STAMP_PRESETS) == 8
        assert len(cat_data["providers"]) >= 1

        # 2. Áp dụng Preset vào zone -> kiểm tra image GET + playback snapshot overlay
        preset_id = BUILTIN_STAMP_PRESETS[0].id
        preset_resp = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/preset",
            json={"preset_id": preset_id, "stamp_scale": 1.25},
        )
        assert preset_resp.status_code == 200
        z_after_preset = preset_resp.json()["zone"]
        assert z_after_preset["stamp_source"] == "preset"
        assert z_after_preset["stamp_version"] == 1
        assert z_after_preset["stamp_scale"] == pytest.approx(1.25)
        img_url = z_after_preset["stamp_image_url"]
        assert img_url

        img_resp = client.get(img_url)
        assert img_resp.status_code == 200
        assert "svg" in img_resp.headers.get("content-type", "")

        pb_resp = client.get(f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/playback")
        assert pb_resp.status_code == 200
        pb_zones = pb_resp.json()["zones"]
        assert pb_zones[0]["stamp_image_url"] == img_url
        assert pb_zones[0]["id"] == zone_id

        # 3. Upload PNG hợp lệ & điều chỉnh Transform
        png_bytes = _make_minimal_png_bytes(16, 16)
        up_resp = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/upload",
            files={"file": ("custom_lobby.png", png_bytes, "image/png")},
            data={
                "stamp_scale": "1.4",
                "stamp_anchor_y": "0.88",
                "stamp_source": "ai_raster",
                "stamp_model": "gpt-image-2.6",
            },
        )
        assert up_resp.status_code == 200
        z_up = up_resp.json()["zone"]
        assert z_up["stamp_source"] == "ai_raster"
        assert z_up["stamp_model"] == "gpt-image-2.6"
        assert z_up["stamp_version"] == 2

        patch_resp = client.patch(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp",
            json={"stamp_scale": 1.6, "stamp_anchor_y": 0.91},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["zone"]["stamp_scale"] == pytest.approx(1.6)
        assert patch_resp.json()["zone"]["stamp_anchor_y"] == pytest.approx(0.91)

        # 4. Xóa Stamp -> trả về mặc định Nấc 1 & Playback snapshot cũ cũng sạch stamp
        del_resp = client.delete(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp"
        )
        assert del_resp.status_code == 200
        assert del_resp.json()["zone"]["stamp_image_url"] is None

        pb_after_del = client.get(
            f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/playback"
        )
        assert pb_after_del.status_code == 200
        assert pb_after_del.json()["zones"][0]["stamp_image_url"] is None


def test_ai_provider_models_and_dual_raster_svg_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    project_id, zone_id, _run_id, cfg_id, _run_dir = _seed_project_zone_run(tmp_path)
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_stamps.validate_external_url",
        lambda url, allow_local=None: str(url),
    )

    sample_png_b64 = base64.b64encode(_make_minimal_png_bytes(12, 12)).decode("ascii")

    class _MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url: str, **kwargs):
            if url.endswith("/models"):
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {"id": "gpt-6.1-terra"},
                            {"id": "gpt-6.2-sol"},
                            {"id": "gpt-image-2.6"},
                        ]
                    },
                    request=httpx.Request("GET", url),
                )
            return httpx.Response(404, request=httpx.Request("GET", url))

        async def post(self, url: str, **kwargs):
            if url.endswith("/images/generations"):
                return httpx.Response(
                    200,
                    json={"data": [{"b64_json": sample_png_b64}]},
                    request=httpx.Request("POST", url),
                )
            return httpx.Response(404, request=httpx.Request("POST", url))

    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_stamps.httpx.AsyncClient",
        _MockAsyncClient,
    )

    async def _fake_llm_call(self, messages, **kwargs):
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=(
                            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">'
                            "<script>alert('x')</script>"
                            '<polygon points="128,40 220,92 128,144 36,92" fill="#e2e8f0" stroke="#0f172a"/>'
                            "</svg>"
                        )
                    )
                )
            ]
        )

    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_stamps.LLMClient.call",
        _fake_llm_call,
    )

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        models_resp = client.get(
            f"/api/v1/urban-sim/projects/{project_id}/stamps/provider-models",
            params={"llm_config_id": cfg_id},
        )
        assert models_resp.status_code == 200
        mdata = models_resp.json()
        assert mdata["live_fetched"] is True
        assert "gpt-image-2.6" in mdata["image_models"]
        assert "gpt-6.1-terra" in mdata["llm_svg_models"]
        assert "gpt-6.2-sol" in mdata["llm_svg_models"]

        # Gọi nhánh Vector SVG bằng gpt-6.2-sol
        svg_gen = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/generate",
            json={
                "llm_config_id": cfg_id,
                "model_override": "gpt-6.2-sol",
                "generation_mode": "auto",
            },
        )
        assert svg_gen.status_code == 200
        sdata = svg_gen.json()
        assert sdata["generation_mode"] == "ai_svg"
        assert sdata["model_used"] == "gpt-6.2-sol"
        assert sdata["preview_data_url"].startswith("data:image/svg+xml;base64,")
        decoded_svg = base64.b64decode(sdata["preview_data_url"].split(",", 1)[1]).decode("utf-8")
        assert "<script" not in decoded_svg.lower()
        assert "<polygon" in decoded_svg

        # Gọi nhánh Raster PNG bằng gpt-image-2.6
        png_gen = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/generate",
            json={
                "llm_config_id": cfg_id,
                "model_override": "gpt-image-2.6",
                "generation_mode": "auto",
            },
        )
        assert png_gen.status_code == 200
        pdata = png_gen.json()
        assert pdata["generation_mode"] == "ai_raster"
        assert pdata["model_used"] == "gpt-image-2.6"
        assert pdata["preview_data_url"].startswith("data:image/png;base64,")


def test_decode_reference_image_data_url_validation():
    raw_png = _make_minimal_png_bytes(24, 18)
    valid_url = f"data:image/png;base64,{base64.b64encode(raw_png).decode('ascii')}"
    out_bytes, ext, mime, w, h, canon_url = decode_reference_image_data_url(valid_url)
    assert out_bytes == raw_png
    assert ext == "png"
    assert mime == "image/png"
    assert (w, h) == (24, 18)
    assert canon_url.startswith("data:image/png;base64,")

    for bad_url in (
        "https://evil.example/a.png",
        "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
        "data:image/png;base64,not-valid-base64!!!",
    ):
        with pytest.raises(HTTPException):
            decode_reference_image_data_url(bad_url)


def test_reference_photo_vision_analyze_edits_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    project_id, zone_id, _run_id, cfg_id, _run_dir = _seed_project_zone_run(tmp_path)
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_stamps.validate_external_url",
        lambda url, allow_local=None: str(url),
    )

    ref_png_b64 = base64.b64encode(_make_minimal_png_bytes(32, 24)).decode("ascii")
    ref_data_url = f"data:image/png;base64,{ref_png_b64}"
    out_png_b64 = base64.b64encode(_make_minimal_png_bytes(16, 16)).decode("ascii")
    edit_state = {"fail_edits": False, "saw_multimodal_svg": False}

    class _RefMockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, **kwargs):
            if url.endswith("/images/edits"):
                if edit_state["fail_edits"]:
                    return httpx.Response(404, text="Not Supported", request=httpx.Request("POST", url))
                assert "files" in kwargs and "image" in kwargs["files"]
                return httpx.Response(
                    200,
                    json={"data": [{"b64_json": out_png_b64}]},
                    request=httpx.Request("POST", url),
                )
            if url.endswith("/images/generations"):
                body = kwargs.get("json") or {}
                assert "mặt đứng kính" in str(body.get("prompt") or "").lower()
                return httpx.Response(
                    200,
                    json={"data": [{"b64_json": out_png_b64}]},
                    request=httpx.Request("POST", url),
                )
            return httpx.Response(404, request=httpx.Request("POST", url))

    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_stamps.httpx.AsyncClient",
        _RefMockAsyncClient,
    )

    async def _fake_llm_call(self, messages, **kwargs):
        user_msg = messages[-1]["content"]
        if isinstance(user_msg, list):
            assert any(isinstance(p, dict) and p.get("type") == "image_url" for p in user_msg)
        if getattr(self, "model_type", "") == "landmark_reference_vision":
            content = "Tòa nhà 6 tầng, mặt đứng kính-kem hiện đại, mái bằng có vườn cây xanh."
        else:
            edit_state["saw_multimodal_svg"] = isinstance(user_msg, list)
            content = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">'
                '<polygon points="128,44 216,92 128,140 40,92" fill="#e0f2fe" stroke="#0f172a"/>'
                "</svg>"
            )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )

    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_stamps.LLMClient.call",
        _fake_llm_call,
    )

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        # 1. Phân tích ảnh thật bằng Vision LLM
        an_resp = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/analyze-reference",
            json={"llm_config_id": cfg_id, "reference_image_data_url": ref_data_url},
        )
        assert an_resp.status_code == 200
        assert "Mặt đứng kính" in an_resp.json()["architectural_summary"] or "mặt đứng kính" in an_resp.json()["architectural_summary"].lower()

        # 2. Sinh Raster kèm ảnh thật -> đi nhánh /images/edits
        r1 = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/generate",
            json={
                "llm_config_id": cfg_id,
                "model_override": "gpt-image-2.6",
                "reference_image_data_url": ref_data_url,
                "reference_fidelity": "strict",
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["generation_mode"] == "ai_raster_ref"
        assert d1["reference_strategy_used"] == "images_edits"

        # 3. Nếu /images/edits 404 -> fallback Vision-guided /images/generations
        edit_state["fail_edits"] = True
        r2 = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/generate",
            json={
                "llm_config_id": cfg_id,
                "model_override": "gpt-image-2.6",
                "reference_image_data_url": ref_data_url,
                "reference_fidelity": "balanced",
            },
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["generation_mode"] == "ai_raster_ref"
        assert d2["reference_strategy_used"] == "vision_guided_generations"
        assert d2["vision_notes"]

        # 4. Sinh Vector SVG multimodal bằng gpt-6.2-sol
        r3 = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/generate",
            json={
                "llm_config_id": cfg_id,
                "model_override": "gpt-6.2-sol",
                "generation_mode": "svg",
                "reference_image_data_url": ref_data_url,
            },
        )
        assert r3.status_code == 200
        d3 = r3.json()
        assert d3["generation_mode"] == "ai_svg_ref"
        assert d3["reference_strategy_used"] == "multimodal_svg"
        assert edit_state["saw_multimodal_svg"] is True


def test_generate_4_angles_and_angle_upload_playback_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    project_id, zone_id, run_id, cfg_id, _run_dir = _seed_project_zone_run(tmp_path)
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_stamps.validate_external_url",
        lambda url, allow_local=None: str(url),
    )

    png_0 = _make_minimal_png_bytes(16, 16)
    png_rot = _make_minimal_png_bytes(20, 20)
    b64_rot = base64.b64encode(png_rot).decode("ascii")

    class _AngleMockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, **kwargs):
            if url.endswith("/images/edits"):
                return httpx.Response(
                    200,
                    json={"data": [{"b64_json": b64_rot}]},
                    request=httpx.Request("POST", url),
                )
            return httpx.Response(404, request=httpx.Request("POST", url))

    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_stamps.httpx.AsyncClient",
        _AngleMockAsyncClient,
    )

    async def _fake_svg_rot(self, messages, **kwargs):
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=(
                            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">'
                            '<polygon points="128,48 210,96 128,144 46,96" fill="#fef08a" stroke="#0f172a"/>'
                            "</svg>"
                        )
                    )
                )
            ]
        )

    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_stamps.LLMClient.call",
        _fake_svg_rot,
    )

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        # Chưa có góc 0° -> báo 400
        bad_4 = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/generate-4-angles",
            json={"llm_config_id": cfg_id, "model_override": "gpt-image-2.6"},
        )
        assert bad_4.status_code == 400

        # Upload góc 0°
        up0 = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/upload",
            files={"file": ("base0.png", png_0, "image/png")},
            data={"angle": "0", "stamp_source": "ai_raster", "stamp_model": "gpt-image-2.6"},
        )
        assert up0.status_code == 200
        assert "0" in up0.json()["zone"]["stamp_angle_urls"]

        # Sinh đủ 4 góc qua /images/edits (90, 180, 270)
        gen4 = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/generate-4-angles",
            json={"llm_config_id": cfg_id, "model_override": "gpt-image-2.6"},
        )
        assert gen4.status_code == 200
        gdata = gen4.json()
        assert sorted(gdata["generated_angles"]) == [90, 180, 270]
        angle_urls = gdata["zone"]["stamp_angle_urls"]
        assert set(angle_urls.keys()) == {"0", "90", "180", "270"}

        for ang in ("0", "90", "180", "270"):
            img_r = client.get(angle_urls[ang])
            assert img_r.status_code == 200
            assert len(img_r.content) > 10

        # Upload đè riêng góc 180 bằng SVG -> giữ nguyên 0°, 90°, 270°
        up180 = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/upload",
            files={
                "file": (
                    "rear.svg",
                    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><rect x="64" y="64" width="128" height="128" fill="#cbd5e1"/></svg>',
                    "image/svg+xml",
                )
            },
            data={"angle": "180"},
        )
        assert up180.status_code == 200
        r_180 = client.get(up180.json()["zone"]["stamp_angle_urls"]["180"])
        assert r_180.status_code == 200
        assert "svg" in r_180.headers.get("content-type", "")

        # Playback lan truyền đủ stamp_angle_urls trên snapshot cũ
        pb = client.get(f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/playback")
        assert pb.status_code == 200
        assert set(pb.json()["zones"][0]["stamp_angle_urls"].keys()) == {"0", "90", "180", "270"}

        # Sinh lại góc 90 bằng SVG LLM
        gen_svg_rot = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/generate-4-angles",
            json={"llm_config_id": cfg_id, "model_override": "gpt-6.2-sol", "angles": [90]},
        )
        assert gen_svg_rot.status_code == 200
        assert gen_svg_rot.json()["generated_angles"] == [90]

        # DELETE dọn sạch cả 4 góc
        d_res = client.delete(f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp")
        assert d_res.status_code == 200
        assert d_res.json()["zone"]["stamp_angle_urls"] == {}
        stamps_dir = tmp_path / ".agentsociety" / "urban_sim_stamps"
        remaining = list(stamps_dir.glob("*")) if stamps_dir.exists() else []
        assert remaining == []


