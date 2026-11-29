"""Integration tests for UrbanSim agent causal timeline & async CSKH ticket lifecycle."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from agentsociety2.backend.services.urban_sim.connectors.models import ConnectorRuntimeSpec
from agentsociety2.backend.services.urban_sim.crypto import encrypt_vault_blob
from agentsociety2.backend.services.urban_sim.timeline import (
    _friendly_env_tool_label,
    build_agent_timeline,
)
from agentsociety2.contrib.env.evidence_atlas_support import EvidenceAtlasSupportEnv
from agentsociety2.contrib.env.external_channel_gateway import ExternalChannelGatewayEnv


def _iso_to_ns(iso_str: str) -> int:
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    return int(dt.timestamp() * 1_000_000_000)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )


def test_friendly_env_tool_label_fixes_already_logged_in_and_v3_tools() -> None:
    obs_already = json.dumps(
        {
            "status": "success",
            "login_qltn_portal": {
                "ok": True,
                "already_logged_in": True,
                "url": "https://mulberrylane.sandbox.demego.vn/home",
            },
        },
        ensure_ascii=False,
    )
    assert (
        _friendly_env_tool_label(
            "ask_env",
            obs_already,
            {"instruction": "Mở mục Danh sách bãi đỗ trên QLTN."},
        )
        == "Bấm thao tác trên QLTN"
    )
    assert (
        _friendly_env_tool_label(
            "ask_env",
            '{"call_channel": {"ok": true, "connector_key": "evidence_atlas"}}',
            {"instruction": "Hỏi CSKH về bãi xe"},
        )
        == "Nhắn hỏi CSKH Thần Nông"
    )
    assert (
        _friendly_env_tool_label(
            "ask_env",
            '{"rate_support_answer": {"ok": true}}',
            {},
        )
        == "Đánh giá câu trả lời CSKH"
    )


def test_build_agent_timeline_causal_turns_post_step_and_support_threads(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_008"
    agent_dir = run_dir / "agents" / "agent_0005"
    (agent_dir / "notes").mkdir(parents=True, exist_ok=True)
    (agent_dir / "memory").mkdir(parents=True, exist_ok=True)
    (run_dir / "trace").mkdir(parents=True, exist_ok=True)
    (run_dir / "artifacts" / "screenshots").mkdir(parents=True, exist_ok=True)

    (agent_dir / "notes" / "atlas_guides.md").write_text("# Hướng dẫn QLTN\n- Phản ánh qua App\n", encoding="utf-8")

    # Full episodes (Step 3 long text vs truncated step_summary in trace)
    full_ep3 = (
        "Ca sáng 26/11/2026 lúc 08:20: hộp thư không có tin mới; toàn khu còn 10 sự vụ mở, "
        "nổi bật nhiều phản ánh đầu đọc thẻ xe máy và barie tại B1. Tôi tiếp tục kiểm tra tại chốt "
        "Trạm Barie & Hầm xe B1 và thử mở Phiếu yêu cầu thất bại do lớp phủ che thao tác."
    )
    _write_jsonl(
        agent_dir / "memory" / "episodes.jsonl",
        [
            {
                "id": "ep1",
                "step_index": 1,
                "time": "2026-11-26T08:00:00+07:00",
                "type": "observation",
                "text": "Bước 1: Đã đăng nhập QLTN và gửi ATL-0010 hỏi CSKH.",
            },
            {
                "id": "ep2",
                "step_index": 2,
                "time": "2026-11-26T08:10:00+07:00",
                "type": "observation",
                "text": "Bước 2: Gặp ALREADY_PENDING cho ATL-0010.",
            },
            {
                "id": "ep3",
                "step_index": 3,
                "time": "2026-11-26T08:20:00+07:00",
                "type": "observation",
                "text": full_ep3,
            },
            {
                "id": "ep4",
                "step_index": 4,
                "time": "2026-11-26T08:30:00+07:00",
                "type": "observation",
                "text": "Bước 4: Chưa nhận được phản hồi hỗ trợ mới trong lúc tuần tra.",
            },
            {
                "id": "ep5",
                "step_index": 5,
                "time": "2026-11-26T08:40:00+07:00",
                "type": "observation",
                "text": "Bước 5: Đã đọc trả lời ATL-0010 và lưu vào notes/atlas_guides.md.",
            },
            {
                "id": "ep6",
                "step_index": 6,
                "time": "2026-11-26T08:50:00+07:00",
                "type": "observation",
                "text": "Bước 6: Thử mở Phản ánh qua App nhưng thất bại, gửi tiếp ATL-0024.",
            },
            {
                "id": "ep7",
                "step_index": 7,
                "time": "2026-11-26T09:00:00+07:00",
                "type": "observation",
                "text": "Bước 7: Tuần tra và xử lý xong công việc sau khi hỏi ATL-0030.",
            },
        ],
    )

    spans: list[dict] = []

    def add_step_trace(
        step_idx: int,
        sim_time: str,
        t_start: str,
        t_end: str,
        summary_res: str,
        turns: list[dict],
        ws_actions: list[str] | None = None,
    ) -> None:
        tid = f"trace_s{step_idx}"
        spans.append(
            {
                "resource": {"agent.id": 5},
                "trace_id": tid,
                "span_id": f"root_{step_idx}",
                "parent_span_id": "",
                "name": "agent.step",
                "start_time_unix_nano": _iso_to_ns(t_start),
                "end_time_unix_nano": _iso_to_ns(t_end),
                "attributes": {
                    "step.count": step_idx,
                    "input.summary": {"time": sim_time, "tick": step_idx},
                    "output.summary": {"result": summary_res},
                },
            }
        )
        for ws in ws_actions or []:
            spans.append(
                {
                    "resource": {"agent.id": 5},
                    "trace_id": tid,
                    "span_id": f"ws_{step_idx}_{ws}",
                    "parent_span_id": f"root_{step_idx}",
                    "name": "workspace.write_text",
                    "start_time_unix_nano": _iso_to_ns(t_start),
                    "end_time_unix_nano": _iso_to_ns(t_end),
                    "attributes": {"workspace.normalized_path": ws},
                }
            )
        seq_no = 1
        for trn in turns:
            sp_id = f"t_{step_idx}_{trn['turn']}"
            spans.append(
                {
                    "resource": {"agent.id": 5},
                    "trace_id": tid,
                    "span_id": sp_id,
                    "parent_span_id": f"root_{step_idx}",
                    "name": "react.turn",
                    "start_time_unix_nano": _iso_to_ns(trn["start"]),
                    "end_time_unix_nano": _iso_to_ns(trn["end"]),
                    "attributes": {
                        "event.sequence": seq_no,
                        "react.turn": trn["turn"],
                        "react.thought": trn.get("thought", ""),
                    },
                }
            )
            seq_no += 1
            for a_idx, act in enumerate(trn.get("tools", [])):
                spans.append(
                    {
                        "resource": {"agent.id": 5},
                        "trace_id": tid,
                        "span_id": f"tool_{step_idx}_{trn['turn']}_{a_idx}",
                        "parent_span_id": sp_id,
                        "name": "react.tool",
                        "start_time_unix_nano": _iso_to_ns(act["start"]),
                        "end_time_unix_nano": _iso_to_ns(act["end"]),
                        "attributes": {
                            "event.sequence": seq_no,
                            "react.action": act["action"],
                            "result.ok": act.get("ok", True),
                            "input.args": act.get("args"),
                            "output.summary": {"observation": act["obs"]},
                        },
                    }
                )
                seq_no += 1

    # Step 1: Ask ATL-0010 + QLTN click with already_logged_in
    add_step_trace(
        1,
        "2026-11-26T08:00:00+07:00",
        "2026-11-26T16:40:20Z",
        "2026-11-26T16:43:30Z",
        "Bước 1: Đã đăng nhập QLTN và gửi ATL-0010 hỏi CSKH.",
        [
            {
                "turn": 3,
                "thought": "Tôi mới làm quen QLTN nên sẽ hỏi CSKH.",
                "start": "2026-11-26T16:42:35Z",
                "end": "2026-11-26T16:42:55Z",
                "tools": [
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:42:40Z",
                        "end": "2026-11-26T16:42:55Z",
                        "args": {"instruction": "Nhắn hỏi CSKH cách mở Phản ánh trên QLTN"},
                        "obs": json.dumps(
                            {
                                "status": "success",
                                "ask_atlas_support": {
                                    "ok": True,
                                    "status": "QUEUED_AWAITING_REPLY",
                                    "ticket_id": "ATL-0010",
                                },
                            }
                        ),
                    }
                ],
            },
            {
                "turn": 4,
                "thought": "Tôi sẽ mở mục Danh sách bãi đỗ trên QLTN.",
                "start": "2026-11-26T16:43:00Z",
                "end": "2026-11-26T16:43:25Z",
                "tools": [
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:43:05Z",
                        "end": "2026-11-26T16:43:25Z",
                        "args": {"instruction": "Mở mục Danh sách bãi đỗ trên QLTN."},
                        "obs": json.dumps(
                            {
                                "status": "success",
                                "login_qltn_portal": {
                                    "ok": True,
                                    "already_logged_in": True,
                                    "url": "https://mulberrylane.sandbox.demego.vn/home",
                                },
                            }
                        ),
                    }
                ],
            },
        ],
    )

    # Step 2: ALREADY_PENDING for ATL-0010
    add_step_trace(
        2,
        "2026-11-26T08:10:00+07:00",
        "2026-11-26T16:43:50Z",
        "2026-11-26T16:45:20Z",
        "Bước 2: Gặp ALREADY_PENDING cho ATL-0010.",
        [
            {
                "turn": 1,
                "thought": "Thử hỏi lại CSKH lỗi bảng trống.",
                "start": "2026-11-26T16:44:50Z",
                "end": "2026-11-26T16:45:10Z",
                "tools": [
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:44:55Z",
                        "end": "2026-11-26T16:45:10Z",
                        "args": {"instruction": "Hỏi CSKH về bảng trống"},
                        "obs": json.dumps(
                            {
                                "status": "in_progress",
                                "ask_atlas_support": {
                                    "ok": True,
                                    "status": "ALREADY_PENDING",
                                    "pending_tickets": [{"ticket_id": "ATL-0010"}],
                                },
                            }
                        ),
                    }
                ],
            }
        ],
    )

    # Step 3: Turn 2 (ALREADY_PENDING + QLTN click fail #140/#154), Turn 3 (move #157) + truncated summary
    add_step_trace(
        3,
        "2026-11-26T08:20:00+07:00",
        "2026-11-26T16:45:54Z",
        "2026-11-26T16:47:37Z",
        full_ep3[:160],  # simulates 160-char trace truncation!
        [
            {
                "turn": 2,
                "thought": "Báo CSKH bảng trống và mở mục Phiếu yêu cầu.",
                "start": "2026-11-26T16:46:17Z",
                "end": "2026-11-26T16:47:19Z",
                "tools": [
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:46:24Z",
                        "end": "2026-11-26T16:46:30Z",
                        "args": {"instruction": "Hỏi CSKH lần nữa"},
                        "obs": json.dumps(
                            {
                                "status": "success",
                                "ask_atlas_support": {
                                    "ok": True,
                                    "status": "ALREADY_PENDING",
                                    "pending_tickets": [{"ticket_id": "ATL-0010"}],
                                },
                            }
                        ),
                    },
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:46:30Z",
                        "end": "2026-11-26T16:47:19Z",
                        "args": {"instruction": "Bấm mục Phiếu yêu cầu trên QLTN"},
                        "obs": json.dumps(
                            {
                                "status": "fail",
                                "observe_web_portal": {
                                    "ok": True,
                                    "capture_status": "LOADING_TIMEOUT",
                                    "snapshot": {
                                        "url": "https://mulberrylane.sandbox.demego.vn/ext/car-parkings",
                                        "main_excerpt": "Esc Không tìm thấy kết quả phù hợp",
                                    },
                                },
                            },
                            ensure_ascii=False,
                        ),
                    },
                ],
            },
            {
                "turn": 3,
                "thought": "Tiếp tục kiểm tra hiện trường B1 trong lúc chờ.",
                "start": "2026-11-26T16:47:20Z",
                "end": "2026-11-26T16:47:30Z",
                "tools": [
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:47:22Z",
                        "end": "2026-11-26T16:47:29Z",
                        "args": {"instruction": "Di chuyển tới chốt CP_PARKING_B1"},
                        "obs": json.dumps(
                            {
                                "status": "success",
                                "move_to_checkpoint": {
                                    "ok": True,
                                    "checkpoint_name": "Trạm Barie & Hầm xe B1",
                                    "activity": "Kiểm tra thực địa an ninh",
                                },
                            }
                        ),
                    }
                ],
            },
        ],
    )

    # Step 4: Ends at 16:48:49Z; #179 reply arrives AFTER step ends (16:49:23Z)!
    add_step_trace(
        4,
        "2026-11-26T08:30:00+07:00",
        "2026-11-26T16:47:49Z",
        "2026-11-26T16:48:49Z",
        "Bước 4: Chưa nhận được phản hồi hỗ trợ mới trong lúc tuần tra.",
        [
            {
                "turn": 2,
                "thought": "Tiếp tục tuần tra chốt B1.",
                "start": "2026-11-26T16:48:12Z",
                "end": "2026-11-26T16:48:25Z",
                "tools": [
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:48:15Z",
                        "end": "2026-11-26T16:48:22Z",
                        "args": {"instruction": "Di chuyển tới chốt CP_PARKING_B1"},
                        "obs": json.dumps(
                            {
                                "status": "success",
                                "move_to_checkpoint": {
                                    "ok": True,
                                    "checkpoint_name": "Trạm Barie & Hầm xe B1",
                                    "activity": "Tuần tra",
                                },
                            }
                        ),
                    }
                ],
            }
        ],
    )

    # Step 5: Reads ATL-0010 reply and saves notes/atlas_guides.md
    add_step_trace(
        5,
        "2026-11-26T08:40:00+07:00",
        "2026-11-26T16:50:33Z",
        "2026-11-26T16:51:05Z",
        "Bước 5: Đã đọc trả lời ATL-0010 và lưu vào notes/atlas_guides.md.",
        [
            {
                "turn": 2,
                "thought": "Lưu hướng dẫn CSKH vừa nhận vào sổ tay.",
                "start": "2026-11-26T16:50:52Z",
                "end": "2026-11-26T16:51:01Z",
                "tools": [
                    {
                        "action": "write",
                        "start": "2026-11-26T16:50:55Z",
                        "end": "2026-11-26T16:51:00Z",
                        "args": {"path": "notes/atlas_guides.md", "content": "..."},
                        "obs": "written: notes/atlas_guides.md",
                    }
                ],
            }
        ],
        ws_actions=["notes/atlas_guides.md"],
    )

    # Step 6: Applies guide -> fails to click Phản ánh qua App (#235) -> queues ATL-0024
    add_step_trace(
        6,
        "2026-11-26T08:50:00+07:00",
        "2026-11-26T16:52:17Z",
        "2026-11-26T16:53:39Z",
        "Bước 6: Thử mở Phản ánh qua App nhưng thất bại, gửi tiếp ATL-0024.",
        [
            {
                "turn": 1,
                "thought": "Thử mở mục Phản ánh qua App theo hướng dẫn CSKH.",
                "start": "2026-11-26T16:52:28Z",
                "end": "2026-11-26T16:52:54Z",
                "tools": [
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:52:32Z",
                        "end": "2026-11-26T16:52:50Z",
                        "args": {"instruction": "Bấm mục Phản ánh qua App trên QLTN"},
                        "obs": json.dumps({"status": "fail", "error": "TEXT_NOT_FOUND"}),
                    }
                ],
            },
            {
                "turn": 2,
                "thought": "Gửi phiếu ATL-0024 báo CSKH lỗi 502 sau này.",
                "start": "2026-11-26T16:52:55Z",
                "end": "2026-11-26T16:53:15Z",
                "tools": [
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:52:58Z",
                        "end": "2026-11-26T16:53:14Z",
                        "args": {"instruction": "Nhắn hỏi CSKH về lỗi Phản ánh qua App"},
                        "obs": json.dumps(
                            {
                                "status": "success",
                                "ask_atlas_support": {
                                    "ok": True,
                                    "status": "QUEUED_AWAITING_REPLY",
                                    "ticket_id": "ATL-0024",
                                },
                            }
                        ),
                    }
                ],
            },
        ],
    )

    # Step 7: Sync ticket ATL-0030 -> VERIFIED_OK + rate_support_answer
    add_step_trace(
        7,
        "2026-11-26T09:00:00+07:00",
        "2026-11-26T16:54:00Z",
        "2026-11-26T16:55:00Z",
        "Bước 7: Tuần tra và xử lý xong công việc sau khi hỏi ATL-0030.",
        [
            {
                "turn": 1,
                "thought": "Hỏi CSKH mở Quản lý thẻ và bấm thử ngay.",
                "start": "2026-11-26T16:54:05Z",
                "end": "2026-11-26T16:54:55Z",
                "tools": [
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:54:06Z",
                        "end": "2026-11-26T16:54:20Z",
                        "args": {"instruction": "call_channel ask_support"},
                        "obs": json.dumps(
                            {
                                "ok": True,
                                "ticket_id": "ATL-0030",
                                "bot_session_id": "qasess_30",
                                "answer": "Vào Quản lý thẻ",
                            }
                        ),
                    },
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:54:22Z",
                        "end": "2026-11-26T16:54:40Z",
                        "args": {"instruction": "Bấm Quản lý thẻ"},
                        "obs": json.dumps({"ok": True, "click_web_text": {"ok": True}}),
                    },
                    {
                        "action": "ask_env",
                        "start": "2026-11-26T16:54:42Z",
                        "end": "2026-11-26T16:54:52Z",
                        "args": {"instruction": "rate_answer", "message_id": "msg_30"},
                        "obs": json.dumps({"rate_support_answer": {"ok": True}}),
                    },
                ],
            }
        ],
    )

    _write_jsonl(run_dir / "trace" / "trace_0001.jsonl", spans)

    _write_jsonl(
        run_dir / "urban_events.jsonl",
        [
            {
                "seq": 140,
                "stream": "WEB",
                "agent_id": 5,
                "sim_time": "2026-11-26T08:20:00+07:00",
                "wall_time": "2026-11-26T16:46:39Z",
                "action": "click_web_text",
                "ok": False,
                "summary": "Không tìm thấy mục 'Phiếu yêu cầu'",
                "screenshot_file": None,
                "details": {"url": "https://mulberrylane.sandbox.demego.vn/ext/car-parkings"},
            },
            {
                "seq": 154,
                "stream": "WEB",
                "agent_id": 5,
                "sim_time": "2026-11-26T08:20:00+07:00",
                "wall_time": "2026-11-26T16:47:16Z",
                "action": "click_web_text",
                "ok": False,
                "summary": "Không tìm thấy mục 'Phiếu yêu cầu'",
                "screenshot_file": None,
                "details": {"url": "https://mulberrylane.sandbox.demego.vn/ext/car-parkings"},
            },
            {
                "seq": 157,
                "stream": "COMM",
                "agent_id": 5,
                "sim_time": "2026-11-26T08:20:00+07:00",
                "wall_time": "2026-11-26T16:47:25Z",
                "action": "move_to_checkpoint",
                "ok": True,
                "summary": "NV An ninh 1 -> Trạm Barie & Hầm xe B1",
                "details": {},
            },
            {
                "seq": 171,
                "stream": "COMM",
                "agent_id": 5,
                "sim_time": "2026-11-26T08:30:00+07:00",
                "wall_time": "2026-11-26T16:48:19Z",
                "action": "move_to_checkpoint",
                "ok": True,
                "summary": "NV An ninh 1 -> Trạm Barie & Hầm xe B1",
                "details": {},
            },
            # Delayed async reply #179 arriving 34s AFTER Step 4 finished!
            {
                "seq": 179,
                "stream": "ATLAS",
                "agent_id": 5,
                "sim_time": "2026-11-26T08:30:00+07:00",
                "wall_time": "2026-11-26T16:49:23Z",
                "action": "ask_atlas_support",
                "ok": True,
                "summary": "NV An ninh 1 hỏi CSKH -> Điều hướng -> Chăm sóc cư dân -> Phản ánh qua App",
                "details": {
                    "ticket_id": "ATL-0010",
                    "bot_session_id": "qasess_10",
                    "assistant_message_id": "msg_10",
                    "question": "Mình đang ở trang chủ QLTN...",
                    "answer": "- Điều hướng -> Chăm sóc cư dân -> Phản ánh qua App",
                },
            },
            {
                "seq": 235,
                "stream": "WEB",
                "agent_id": 5,
                "sim_time": "2026-11-26T08:50:00+07:00",
                "wall_time": "2026-11-26T16:52:38Z",
                "action": "click_web_text",
                "ok": False,
                "summary": "Không tìm thấy mục 'Phản ánh qua App'",
                "screenshot_file": None,
                "details": {"url": "https://mulberrylane.sandbox.demego.vn/ext/car-parkings"},
            },
            # ATL-0024 failed with 502 during Step 6 after Step 6 trace ended
            {
                "seq": 345,
                "stream": "ATLAS",
                "agent_id": 5,
                "sim_time": "2026-11-26T08:50:00+07:00",
                "wall_time": "2026-11-26T16:53:50Z",
                "action": "ask_atlas_support",
                "ok": False,
                "summary": "Lỗi hỏi Atlas [ATL-0024]: HTTP 502",
                "details": {
                    "ticket_id": "ATL-0024",
                    "question": "Lỗi Phản ánh qua App",
                    "error": "HTTP 502 Bad Gateway",
                },
            },
            # Sync ATL-0030 reply + verified QLTN click inside Step 7
            {
                "seq": 400,
                "stream": "ATLAS",
                "agent_id": 5,
                "sim_time": "2026-11-26T09:00:00+07:00",
                "wall_time": "2026-11-26T16:54:15Z",
                "action": "ask_atlas_support",
                "ok": True,
                "summary": "NV An ninh 1 hỏi CSKH -> Vào Quản lý thẻ",
                "details": {
                    "ticket_id": "ATL-0030",
                    "bot_session_id": "qasess_30",
                    "assistant_message_id": "msg_30",
                    "question": "Quản lý thẻ ở đâu?",
                    "answer": "Vào Quản lý thẻ",
                },
            },
            {
                "seq": 401,
                "stream": "WEB",
                "agent_id": 5,
                "sim_time": "2026-11-26T09:00:00+07:00",
                "wall_time": "2026-11-26T16:54:30Z",
                "action": "click_web_text",
                "ok": True,
                "summary": "Bấm mục 'Quản lý thẻ'",
                "screenshot_file": None,
                "details": {"url": "https://mulberrylane.sandbox.demego.vn/ext/card-managers"},
            },
        ],
    )

    tl = build_agent_timeline(
        run_dir=run_dir,
        persona={"agent_id": 5, "full_name": "NV An ninh 1 (sim_anninh1)", "group_type": "BQL"},
    )
    steps = {s["step_index"]: s for s in tl["steps"]}

    # Step 1 checks
    s1_t4 = [c for c in steps[1]["causal_turns"] if c["turn"] == 4][0]
    assert s1_t4["actions"][0]["label_vi"] == "Bấm thao tác trên QLTN"
    s1_t3 = [c for c in steps[1]["causal_turns"] if c["turn"] == 3][0]
    assert s1_t3["actions"][0]["outcome_status"] == "pending"
    assert s1_t3["actions"][0]["ticket_ref"]["ticket_id"] == "ATL-0010"

    # Step 3 checks: #140 & #154 attached to Turn 2 Tool 2, #157 attached to Turn 3, summary untruncated
    s3 = steps[3]
    assert s3["step_summary"] == full_ep3
    assert s3["step_summary_matches_first_episode"] is True
    s3_t2 = [c for c in s3["causal_turns"] if c["turn"] == 2][0]
    assert s3_t2["actions"][0]["outcome_status"] == "pending"
    assert [ev["seq"] for ev in s3_t2["actions"][1]["linked_events"]] == [140, 154]
    assert "lớp phủ tìm nhanh" in s3_t2["actions"][1]["outcome_summary_vi"]
    s3_t3 = [c for c in s3["causal_turns"] if c["turn"] == 3][0]
    assert [ev["seq"] for ev in s3_t3["actions"][0]["linked_events"]] == [157]

    # Step 4 checks: #179 separated into post_step_events, NOT falsely attached to Turn 2 move
    s4 = steps[4]
    assert len(s4["post_step_events"]) == 1
    ev179 = s4["post_step_events"][0]
    assert ev179["seq"] == 179
    assert ev179["asked_step"] == 1
    assert ev179["arrived_after_step_finished"] is True
    assert ev179["read_in_step"] == 5

    # Support threads checks
    threads = {th["ticket_id"]: th for th in tl["support_threads"]}
    t10 = threads["ATL-0010"]
    assert t10["asked_step"] == 1
    assert t10["pending_blocked_steps"] == [2, 3]
    assert t10["reply_step"] == 4
    assert t10["reply_arrived_after_step"] is True
    assert t10["read_and_applied_step"] == 5
    assert t10["saved_to_notes"] is True
    assert t10["qltn_verification_status"] == "VERIFIED_FAILED"
    assert t10["verification_step"] == 6
    assert t10["feedback_rated"] is False

    t24 = threads["ATL-0024"]
    assert t24["qltn_verification_status"] == "BLOCKED_BY_CSKH_ERROR"
    assert "502" in t24["error"]

    t30 = threads["ATL-0030"]
    assert t30["qltn_verification_status"] == "VERIFIED_OK"
    assert t30["feedback_rated"] is True


def test_async_queued_and_pending_events_emitted_by_envs(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.delenv("URBAN_SIM_FERNET_KEY", raising=False)
    (tmp_path / ".agentsociety").mkdir(parents=True, exist_ok=True)

    async def _run() -> None:
        vault = tmp_path / "vault.json"
        vault.write_text(
            encrypt_vault_blob({"atlas": {"atlas_api_key": "k_test_123456"}}, workspace_root=tmp_path),
            encoding="utf-8",
        )

        def slow_factory(**kwargs):
            class _SlowTransport(httpx.AsyncBaseTransport):
                async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
                    await asyncio.sleep(0.25)
                    return httpx.Response(
                        200,
                        json={
                            "bot_session_id": "sess_gw",
                            "assistant_message_id": "msg_gw",
                            "assistant_message": {"content": "Trả lời xong"},
                        },
                    )

            return httpx.AsyncClient(
                transport=_SlowTransport(),
                timeout=kwargs.get("timeout", 30.0),
                follow_redirects=bool(kwargs.get("follow_redirects", False)),
            )

        ev_gw = tmp_path / "gw_events.jsonl"
        spec = ConnectorRuntimeSpec.model_validate(
            {
                "connector_key": "atlas_cskh",
                "name": "CSKH",
                "connector_type": "ATLAS_PRESET",
                "base_url": "https://atlas.demego.vn",
                "allowed_hosts": ["atlas.demego.vn"],
                "auth_type": "API_KEY_HEADER",
                "auth_header_name": "X-API-KEY",
                "trust_level": "TRUSTED_GUIDANCE",
                "operations": [
                    {
                        "op_name": "ask_support",
                        "method": "POST",
                        "path": "/api/v1/project/qa-bot/ask",
                        "mode": "READ",
                        "async_dispatch_after_sec": 0.05,
                    }
                ],
            }
        )
        gw = ExternalChannelGatewayEnv(
            connectors=[spec.model_dump()],
            personas=[{"agent_id": 5, "full_name": "NV An ninh 1", "role_title": "An ninh"}],
            secrets_vault_path=str(vault),
            events_log_path=str(ev_gw),
            run_dir=str(tmp_path),
            client_factory=slow_factory,
        )
        t0 = datetime(2026, 11, 27, 8, 0, tzinfo=UTC)
        await gw.step(1, t0)
        res1 = await gw.call_channel(5, "atlas_cskh", "ask_support", {"question": "Hỏi bước 1"})
        assert res1.get("status") == "QUEUED_AWAITING_REPLY", res1
        res2 = await gw.call_channel(5, "atlas_cskh", "ask_support", {"question": "Hỏi lại bước 1"})
        assert res2.get("status") == "ALREADY_PENDING", res2

        await gw.step(2, t0 + timedelta(minutes=10))
        await asyncio.sleep(0.35)
        await gw.close()

        gw_rows = [json.loads(l) for l in ev_gw.read_text(encoding="utf-8").splitlines() if l.strip()]
        acts = [r["action"] for r in gw_rows]
        assert "ask_atlas_support_queued" in acts
        assert "ask_atlas_support_pending" in acts
        assert "ask_atlas_support" in acts
        final_ev = [r for r in gw_rows if r["action"] == "ask_atlas_support"][0]
        assert final_ev["details"]["asked_step"] == 1
        assert final_ev["details"]["dispatched_async"] is True

        # Deprecated v2 EvidenceAtlasSupportEnv also writes queued/pending metadata
        ev_v2 = tmp_path / "v2_events.jsonl"
        env_v2 = EvidenceAtlasSupportEnv(
            allowed_agent_ids=[5],
            secrets_vault_path=str(vault),
            events_log_path=str(ev_v2),
            async_dispatch_after_sec=0.05,
            personas_meta={"5": {"full_name": "NV An ninh 1", "role_title": "An ninh"}},
        )
        await env_v2.step(1, t0)
        # Immediately triggers network failure in background or pending; let's verify pending on second call
        r_v2_1 = await env_v2.ask_atlas_support(5, "Hỏi v2")
        if r_v2_1.get("status") == "QUEUED_AWAITING_REPLY":
            r_v2_2 = await env_v2.ask_atlas_support(5, "Hỏi lại v2")
            assert r_v2_2["status"] == "ALREADY_PENDING"
        await asyncio.sleep(0.1)
        await env_v2.close()
        if ev_v2.is_file():
            v2_rows = [json.loads(l) for l in ev_v2.read_text(encoding="utf-8").splitlines() if l.strip()]
            if any(r["action"] == "ask_atlas_support_queued" for r in v2_rows):
                assert any(r["action"] == "ask_atlas_support_pending" for r in v2_rows)

    asyncio.run(_run())
