"""Kiểm thử Unit & API cho Nấc 3B-1 — Parametric 3D Blueprint (Cloud + Local), Preset 3D, GLB Upload & Playback."""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session

from agentsociety2.backend.app import app
from agentsociety2.backend.path_security import resolve_urban_sim_3d_model
from agentsociety2.backend.services.platform_resources import PlatformLLMConfig
from agentsociety2.backend.services.urban_sim.crypto import encrypt_secret
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.landmark_3d import (
    MAX_GLB_UPLOAD_BYTES,
    normalize_3d_spec,
    validate_glb_bytes,
)
from agentsociety2.backend.services.urban_sim.landmark_stamps import (
    resolve_stamp_provider_conn,
)
from agentsociety2.backend.services.urban_sim.playback import evict_playback_cache


def _make_minimal_glb_bytes() -> bytes:
    """Tạo file glTF 2.0 nhị phân (.glb) hợp lệ tối giản để test upload/serve."""
    json_bytes = b'{"asset":{"version":"2.0"}}'
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "
    total_len = 12 + 8 + len(json_bytes)
    header = struct.pack("<III", 0x46546C67, 2, total_len)  # magic 'glTF', version=2
    chunk_hdr = struct.pack("<II", len(json_bytes), 0x4E4F534A)  # 'JSON'
    return header + chunk_hdr + json_bytes


def _make_minimal_png_bytes(width: int = 8, height: int = 8) -> bytes:
    raw_row = b"\x00" + (b"\x4f\x46\xe5\xff" * width)
    compressed = zlib.compress(raw_row * height)

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", compressed) + _chunk(b"IEND", b"")


def _seed_3d_project(tmp_path: Path) -> tuple[str, str, str, str, str, Path]:
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    project_id = "proj_3d_demo"
    zone_id = "zone_za_01"
    run_id = "urbrun_001_3d"
    cfg_cloud_id = "cfg_cloud_3d"
    cfg_local_id = "cfg_local_ollama_3d"
    run_dir = (tmp_path / "urban_sim_runs" / "demo3d" / run_id).resolve()
    (run_dir / "init").mkdir(parents=True, exist_ok=True)
    (run_dir / "replay").mkdir(parents=True, exist_ok=True)
    (run_dir / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "init" / "digital_map_snapshot.json").write_text(
        json.dumps(
            {
                "has_digital_map": True,
                "map_aspect_ratio": 1.6,
                "zones": [
                    {
                        "zone_key": "TOWER_A",
                        "name": "Zen Tower — Tháp ZA",
                        "zone_type": "TOWER",
                        "center_x_pct": 50.0,
                        "center_y_pct": 50.0,
                        "polygon_points": [[38, 38], [62, 38], [62, 62], [38, 62]],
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
                id=cfg_cloud_id,
                name="Cloud Gateway Test",
                config_json=json.dumps(
                    [
                        {
                            "provider": "openai",
                            "base_url": "https://api.openai.com/v1",
                            "api_key_enc": encrypt_secret("sk-cloud-test", tmp_path),
                            "model": "gpt-6.2-sol",
                            "thinking": "off",
                        }
                    ]
                ),
            )
        )
        sess.add(
            PlatformLLMConfig(
                id=cfg_local_id,
                name="Local Ollama Test",
                config_json=json.dumps(
                    [
                        {
                            "provider": "ollama",
                            "base_url": "http://localhost:11434/v1",
                            "api_key_enc": "",
                            "model": "qwen2.5-vl:7b",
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
                slug="demo3d",
                name="Mulberry 3D Demo",
                tick_seconds=600,
                start_time_iso="2026-11-26T08:00:00+07:00",
                has_digital_map=True,
                llm_config_id=cfg_cloud_id,
            )
        )
        sess.flush()
        sess.add(
            UrbanSimZone(
                id=zone_id,
                project_id=project_id,
                zone_key="TOWER_A",
                name="Zen Tower — Tháp ZA",
                zone_type="TOWER",
                description="Khối căn hộ ZA thuộc tòa Zen Tower.",
                center_x_pct=50.0,
                center_y_pct=50.0,
                polygon_points_json=json.dumps([[38, 38], [62, 38], [62, 62], [38, 62]]),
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
    return project_id, zone_id, run_id, cfg_cloud_id, cfg_local_id, run_dir


def test_glb_validator_and_path_security(tmp_path: Path):
    glb = _make_minimal_glb_bytes()
    meta = validate_glb_bytes(glb)
    assert meta["version"] == 2
    assert meta["byte_length"] == len(glb)

    with pytest.raises(ValueError):
        validate_glb_bytes(b"NOT_A_GLB_FILE_123456")
    with pytest.raises(ValueError):
        validate_glb_bytes(b"glTF" + struct.pack("<II", 1, 12))
    with pytest.raises(ValueError):
        validate_glb_bytes(b"glTF" + struct.pack("<II", 2, MAX_GLB_UPLOAD_BYTES + 100))

    safe_path = resolve_urban_sim_3d_model(tmp_path, "m3d_demo_01.glb")
    assert safe_path.name == "m3d_demo_01.glb"
    with pytest.raises(HTTPException):
        resolve_urban_sim_3d_model(tmp_path, "../escape.glb")
    with pytest.raises(HTTPException):
        resolve_urban_sim_3d_model(tmp_path, "evil.exe")


def test_normalize_3d_spec_clamps_bounds_safely():
    raw = {
        "archetype": "invalid_type",
        "footprint_ratio": {"w": 9.9, "d": 0.01},
        "tower": {"floors": 999, "body_color": "not-a-color", "trim_color": "#abc"},
        "roof": {"style": "hip_tile", "color": "#EA580C", "props": ["water_tank", "hack_script"]},
        "custom_blocks": [{"shape": "cone", "x": 10.0, "h": 99.0} for _ in range(25)],
    }
    norm = normalize_3d_spec(raw, "TOWER")
    assert norm["archetype"] == "residential_tower"
    assert norm["footprint_ratio"] == {"w": 0.92, "d": 0.35}
    assert norm["tower"]["floors"] == 35
    assert norm["tower"]["body_color"] == "#f3ece1"
    assert norm["tower"]["trim_color"] == "#aabbcc"
    assert norm["roof"]["color"] == "#ea580c"
    assert norm["roof"]["props"] == ["water_tank"]
    assert len(norm["custom_blocks"]) == 16
    assert norm["custom_blocks"][0]["shape"] == "box"
    assert norm["custom_blocks"][0]["x"] == 0.8
    assert norm["custom_blocks"][0]["h"] == 8.0


def test_local_provider_without_api_key_resolves_cleanly(tmp_path: Path):
    project_id, _, _, _, cfg_local_id, _ = _seed_3d_project(tmp_path)
    engine = get_engine(tmp_path)
    with Session(engine) as sess:
        proj = sess.get(UrbanSimProject, project_id)
        assert proj is not None
        conn = resolve_stamp_provider_conn(
            sess,
            proj,
            tmp_path,
            llm_config_id=cfg_local_id,
        )
    assert conn["provider"] == "ollama"
    assert conn["api_key"] == "local-no-key"
    assert conn["base_url"] == "http://localhost:11434/v1"


def test_3d_blueprint_generate_preset_billboard_glb_playback_and_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    project_id, zone_id, run_id, cfg_cloud_id, cfg_local_id, _run_dir = _seed_3d_project(tmp_path)
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_stamps.validate_external_url",
        lambda url, allow_local=None: str(url),
    )

    seen_calls: list[dict[str, object]] = []

    async def _fake_llm_3d(self, messages, **kwargs):
        seen_calls.append({"model": self.model_name, "messages": messages})
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='```json\n{"schema_version":1,"archetype":"residential_tower","tower":{"floors":6,"body_color":"#f4e7d3"},"roof":{"style":"hip_tile","color":"#ea580c","props":["water_tank"]},"style_notes":"Chung cư 6 tầng mái ngói cam."}\n```'
                    )
                )
            ]
        )

    monkeypatch.setattr(
        "agentsociety2.backend.services.urban_sim.landmark_3d.LLMClient.call",
        _fake_llm_3d,
    )

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        # 1. Catalog có sẵn presets_3d
        cat = client.get(f"/api/v1/urban-sim/projects/{project_id}/stamps/catalog")
        assert cat.status_code == 200
        assert len(cat.json()["presets_3d"]) == 6

        # 2. Upload stamp góc 0° rồi gọi /model-3d/generate kèm use_existing_stamp_as_reference=True
        up_stamp = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/upload",
            files={"file": ("za.png", _make_minimal_png_bytes(16, 16), "image/png")},
            data={"angle": "0"},
        )
        assert up_stamp.status_code == 200

        gen_res = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/model-3d/generate",
            json={
                "llm_config_id": cfg_local_id,
                "use_existing_stamp_as_reference": True,
                "custom_prompt": "Mái ngói cam 6 tầng",
                "apply_immediately": True,
            },
        )
        assert gen_res.status_code == 200
        gdata = gen_res.json()
        assert gdata["used_vision"] is True
        assert gdata["spec"]["roof"]["style"] == "hip_tile"
        assert gdata["zone"]["model_3d_source"] == "llm_parametric"
        assert gdata["zone"]["model_3d_version"] == 1
        assert isinstance(seen_calls[-1]["messages"][1]["content"], list)

        # 3. Lưu preset 3D -> kiểm tra playback cache invalidation & forward đủ 5 trường
        preset_res = client.put(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/model-3d/spec",
            json={"preset_id": "tower_modern_glass_3d"},
        )
        assert preset_res.status_code == 200
        assert preset_res.json()["zone"]["model_3d_source"] == "preset_3d"
        assert preset_res.json()["zone"]["model_3d_version"] == 2

        # 4. Upload .glb hợp lệ & phục vụ file nhị phân glTF
        glb_bytes = _make_minimal_glb_bytes()
        up_glb = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/model-3d/upload-glb",
            files={"file": ("zen_tower.glb", glb_bytes, "model/gltf-binary")},
        )
        assert up_glb.status_code == 200
        uz = up_glb.json()["zone"]
        assert uz["model_3d_source"] == "upload_glb"
        assert uz["model_3d_version"] == 3
        glb_url = uz["model_3d_glb_url"]
        assert glb_url

        get_glb = client.get(glb_url)
        assert get_glb.status_code == 200
        assert get_glb.content == glb_bytes

        pb = client.get(f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/playback")
        assert pb.status_code == 200
        pz = pb.json()["zones"][0]
        assert pz["model_3d_source"] == "upload_glb"
        assert pz["model_3d_glb_url"] == glb_url
        assert pz["model_3d_version"] == 3

        # 5. Chuyển sang chế độ stamp_billboard -> xóa .glb cũ trên ổ đĩa
        bb_res = client.put(
            f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/model-3d/spec",
            json={"model_3d_source": "stamp_billboard"},
        )
        assert bb_res.status_code == 200
        assert bb_res.json()["zone"]["model_3d_glb_url"] is None
        glb_dir = tmp_path / ".agentsociety" / "urban_sim_3d_models"
        assert list(glb_dir.glob("*.glb")) == []

        # 6. Delete -> reset sạch toàn bộ model_3d_*
        del_res = client.delete(f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/model-3d")
        assert del_res.status_code == 200
        dz = del_res.json()["zone"]
        assert dz["model_3d_source"] is None
        assert dz["model_3d_spec"] is None
        assert dz["model_3d_glb_url"] is None
        assert dz["model_3d_version"] == 5
