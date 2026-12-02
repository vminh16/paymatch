"""End-to-end harness, runner, failure-path, and CLI exit-code tests."""

from __future__ import annotations

import json
import pathlib
from typing import Any

import httpx
from paymatch_eval.cli import main
from paymatch_eval.models import ExitCode
from paymatch_eval.runners.live import LiveHttpEvalRunner

FIXTURE_SNAPSHOT = pathlib.Path(__file__).resolve().parent / "fixtures" / "sample_snapshot.json"


def test_cli_replay_brd6_passes_and_writes_redacted_json_report(tmp_path, capsys):
    out_path = tmp_path / "replay_report.json"
    snap_path = tmp_path / "replay_snapshot.json"

    rc = main(
        [
            "--mode",
            "replay",
            "--suite",
            "brd6",
            "--output",
            str(out_path),
            "--save-snapshot",
            str(snap_path),
        ]
    )
    assert rc == ExitCode.OK

    stdout = capsys.readouterr().out
    assert "NOT A LIVE LLM BASELINE" in stdout
    assert "demo-replay-v1" in stdout
    assert "proxy_pass" in stdout
    assert "proxy_informational" in stdout

    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["is_live_baseline"] is False
    assert report["source_mode"] == "replay"
    assert report["summary"]["passed"] == 6
    assert report["summary"]["failed"] == 0
    assert report["summary"]["runner_error"] == 0
    assert report["mt_metrics"]["MT1"]["status"] == "proxy_pass"
    assert report["mt_metrics"]["MT1"]["verified_end_to_end"] is False
    assert report["mt_metrics"]["MT2"]["status"] == "pass"
    assert report["mt_metrics"]["MT3"]["status"] == "proxy_pass"
    assert report["mt_metrics"]["MT3"]["verified_end_to_end"] is False
    assert report["mt_metrics"]["MT4"]["status"] == "pass"
    assert report["mt_metrics"]["MT5"]["status"] == "proxy_informational"
    assert report["mt_metrics"]["MT5"]["verified_end_to_end"] is False
    assert report["mt_metrics"]["MT6"]["status"] == "not_evaluated"

    # Saved snapshot can be re-scored offline with identical 6/6 result
    rc_snap = main(["--mode", "snapshot", "--snapshot-file", str(snap_path), "--suite", "brd6", "--json"])
    assert rc_snap == ExitCode.OK
    snap_report = json.loads(capsys.readouterr().out)
    assert snap_report["summary"]["passed"] == 6
    assert snap_report["is_live_baseline"] is False


def test_cli_unavailable_single_agent_config_returns_nothing_executed_and_preserves_boundary(capsys):
    rc = main(["--mode", "replay", "--suite", "brd6", "--config", "single_agent", "--json"])
    assert rc == ExitCode.NOTHING_EXECUTED
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["executed"] == 0
    assert report["summary"]["not_run"] == 6
    assert all(r["not_run_reason"] == "CONFIG_UNAVAILABLE_IN_API" for r in report["results"])
    assert report["capabilities"]["single_agent"]["supported_in_live"] is False


def test_cli_replay_cassette_miss_is_runner_error_not_eval_failure(tmp_path, capsys):
    bad_dir = tmp_path / "bad_cassettes"
    bad_dir.mkdir()
    (bad_dir / "BRD_01_COFFEE_26M5.json").write_text(
        json.dumps({"version": 1, "entries": {}}),
        encoding="utf-8",
    )
    rc = main(
        [
            "--mode",
            "replay",
            "--suite",
            "brd6",
            "--case",
            "BRD_01_COFFEE_26M5",
            "--cassettes-dir",
            str(bad_dir),
            "--json",
        ]
    )
    assert rc == ExitCode.RUNNER_ERROR
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["runner_error"] == 1
    assert report["summary"]["failed"] == 0
    assert report["results"][0]["error"]["error_kind"] == "CASSETTE_MISS"


def test_cli_snapshot_multiconfig_repeat_variance_and_invalid_inputs(tmp_path, capsys):
    # Multi-config + repeat=2 on fixture snapshot (BRD_01 fails on single_agent; BRD_05 flaky on repeat 2)
    rc = main(
        [
            "--mode",
            "snapshot",
            "--snapshot-file",
            str(FIXTURE_SNAPSHOT),
            "--suite",
            "priority",
            "--case",
            "BRD_01_COFFEE_26M5",
            "--case",
            "BRD_05_POS_SOFTWARE_12M",
            "--case",
            "QA_03_BRD03_CUPS_SHRINKFLATION",
            "--case",
            "MT_06_AMBIGUOUS_NO_PRIOR_ENTITY",
            "--config",
            "full_system,single_agent",
            "--repeat",
            "2",
            "--json",
        ]
    )
    assert rc == ExitCode.EVAL_FAILED
    report = json.loads(capsys.readouterr().out)
    assert report["is_live_baseline"] is False
    assert report["by_case"]["BRD_05_POS_SOFTWARE_12M"]["flaky"] is True
    assert report["by_config"]["single_agent"]["failed"] >= 1
    assert report["by_config"]["full_system"]["passed"] >= 4

    # Invalid snapshot file -> INVALID_CONFIG (3)
    bad_snap = tmp_path / "broken.json"
    bad_snap.write_text("{not-json", encoding="utf-8")
    assert main(["--mode", "snapshot", "--snapshot-file", str(bad_snap), "--suite", "brd6"]) == ExitCode.INVALID_CONFIG
    assert main(["--mode", "snapshot", "--suite", "brd6"]) == ExitCode.INVALID_CONFIG
    assert main(["--mode", "replay", "--suite", "brd6", "--repeat", "0"]) == ExitCode.INVALID_CONFIG


def test_cli_live_mode_blocked_by_guard_before_network(capsys):
    rc = main(["--mode", "live", "--suite", "brd6"])
    assert rc == ExitCode.RUNNER_ERROR
    err = capsys.readouterr().err
    assert "LIVE_NOT_ENABLED" in err


def _build_mock_live_transport(state: dict[str, Any]) -> httpx.MockTransport:
    """In-memory mock of sim-world (/sim) and merchant-api (/m) matching PayMatch OpenAPI contracts."""
    secret_jwt = "eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJ1c3JfbW9jayJ9.mock_sig_1234567890"
    state.setdefault("jobs_by_inv", {})
    state.setdefault("jobs_by_id", {})
    state.setdefault("job_polls", {})
    state.setdefault("conv_messages", {})

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method
        state.setdefault("calls", []).append((method, path))

        if path == "/sim/readyz":
            return httpx.Response(200, json={"status": "ready", "dataset": "demo"})
        if path == "/m/readyz":
            return httpx.Response(200, json={"status": "ready"})
        if path == "/sim/identity/merchant-logins":
            return httpx.Response(200, json={"momo_token": "tok_momo_mock_secret_12345"})
        if path == "/m/auth/session":
            return httpx.Response(200, json={"session_jwt": secret_jwt})
        if path == "/m/me":
            return httpx.Response(
                200,
                json={
                    "role": "owner",
                    "tenant": {
                        "tenant_id": "ten_01M88D3C06B97Y4G0S9W8BVKNG",
                        "tax_id": "0999000001",
                        "name": "Chuỗi Lá Xanh",
                    },
                },
            )
        if path == "/sim/scenario/invoices:send":
            body = json.loads(request.content.decode("utf-8"))
            tid = body["template_id"]
            if state.get("fail_send"):
                return httpx.Response(500, json={"detail": "sim error"})
            if tid == "EDGE_BULK_OVER_DAILY":
                return httpx.Response(
                    200,
                    json={
                        "message_id": "msg_bulk_1",
                        "extra_message_ids": ["msg_bulk_2", "msg_bulk_3"],
                    },
                )
            return httpx.Response(200, json={"message_id": f"msg_{tid}"})

        if path == "/m/invoices" and method == "GET":
            ref = request.url.params.get("source_ref", "")
            inv_id = f"inv_{ref}"
            if inv_id not in state["jobs_by_inv"]:
                init_job = {
                    "job_id": f"job_init_{ref}",
                    "status": state.get("init_job_status", "completed"),
                    "bots_called": [{"bot_id": "procurement"}, {"bot_id": "treasury"}],
                }
                state["jobs_by_inv"][inv_id] = [init_job]
                state["jobs_by_id"][init_job["job_id"]] = init_job

            inv_status = state.get("invoice_status", "pending_approval")
            if state.get("start_as_new") and not state.get("analysis_started"):
                inv_status = "new"
            if state.get("reinvestigating_invs", set()) and inv_id in state["reinvestigating_invs"]:
                polls = state.get("reinv_inv_polls", {}).get(inv_id, 0)
                state.setdefault("reinv_inv_polls", {})[inv_id] = polls + 1
                if polls == 0:
                    inv_status = "investigating"
                else:
                    state["reinvestigating_invs"].discard(inv_id)
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "invoice_id": inv_id,
                            "status": inv_status,
                            "severity": state.get("severity", "green"),
                            "reason_codes": state.get("reason_codes", ["OK"]),
                        }
                    ]
                },
            )

        if path.startswith("/m/invoices/") and path.endswith(":reinvestigate"):
            inv_id = path.split("/")[-1].removesuffix(":reinvestigate")
            if state.get("reinvestigate_409"):
                return httpx.Response(
                    409,
                    json={"code": "INVALID_STATE", "current_status": "paid"},
                )
            state["reinvestigate_called"] = True
            if state.get("reinvestigate_stale_job"):
                existing = state["jobs_by_inv"].get(inv_id) or [{"job_id": "job_stale"}]
                return httpx.Response(202, json={"job_id": existing[-1]["job_id"]})

            seq = state.get("reinv_job_seq", 0) + 1
            state["reinv_job_seq"] = seq
            new_job_id = f"job_reinv_{seq}"
            new_job = {
                "job_id": new_job_id,
                "status": "running",
                "target_status": state.get("reinvestigate_job_final_status", "completed"),
                "bots_called": [{"bot_id": "procurement"}, {"bot_id": "treasury"}],
            }
            state["jobs_by_inv"].setdefault(inv_id, []).append(new_job)
            state["jobs_by_id"][new_job_id] = new_job
            state.setdefault("reinvestigating_invs", set()).add(inv_id)
            return httpx.Response(202, json={"job_id": new_job_id})

        if path.startswith("/m/invoices/") and path.endswith("/findings"):
            return httpx.Response(
                200,
                json=state.get(
                    "findings",
                    [
                        {"bot_id": "procurement", "severity": "green", "reason_codes": ["OK"], "evidence": [{"id": "e1"}], "prompt_hash": "sha256:abc", "skill_version": 1},
                        {"bot_id": "accounts-payable", "severity": "green", "reason_codes": ["OK"], "evidence": [{"id": "e2"}]},
                        {"bot_id": "fraud-control", "severity": "green", "reason_codes": ["OK"], "evidence": [{"id": "e3"}]},
                        {"bot_id": "tax", "severity": "green", "reason_codes": ["OK"], "evidence": [{"id": "e4"}]},
                        {"bot_id": "treasury", "severity": "green", "reason_codes": ["OK"], "evidence": [{"id": "e5"}], "proposed_channel": "bank_transfer"},
                    ],
                ),
            )

        if path.startswith("/m/invoices/") and path.endswith("/jobs"):
            inv_id = path.split("/")[-2]
            jobs = state["jobs_by_inv"].get(inv_id) or [
                {"job_id": "job_live_1", "status": "completed", "bots_called": [{"bot_id": "procurement"}, {"bot_id": "treasury"}]}
            ]
            return httpx.Response(200, json=jobs)

        if path.startswith("/m/invoices/") and method == "GET":
            inv_id = path.split("/")[-1]
            if inv_id == "inv_msg_bulk_3":
                sev, rcs = "yellow", ["OVER_LIMIT"]
            else:
                sev, rcs = state.get("severity", "green"), state.get("reason_codes", ["OK"])
            return httpx.Response(
                200,
                json={
                    "invoice_id": inv_id,
                    "status": state.get("invoice_status", "pending_approval"),
                    "severity": sev,
                    "reason_codes": rcs,
                    "brief": {
                        "model": "gpt-6-luna",
                        "prompt_hash": "sha256:livebrief123",
                        "lines": [{"text": "Tóm tắt"}],
                        "cited_evidence": [{"kind": "tool_call", "ref_id": "tcl_1"}],
                    },
                },
            )

        if path == "/m/conversations" and method == "POST":
            idx = state.get("conv_seq", 0) + 1
            state["conv_seq"] = idx
            cid = f"cnv_{idx}"
            state["conv_messages"][cid] = []
            return httpx.Response(201, json={"conversation_id": cid})

        if path.endswith("/analysis") and method == "POST":
            state["analysis_started"] = True
            return httpx.Response(202, json={"status": "started"})

        if path.endswith(":archive") and method == "POST":
            state.setdefault("archived", []).append(path)
            return httpx.Response(200, json={"status": "archived"})

        if path.endswith("/messages") and method == "POST":
            cid = path.split("/")[-2]
            turn_n = state.get("msg_seq", 0) + 1
            state["msg_seq"] = turn_n
            if state.get("fail_turn") == turn_n:
                return httpx.Response(500, json={"detail": "internal failure"})
            if state.get("omit_reply_message_id"):
                return httpx.Response(202, json={"message_id": f"cmg_u_{turn_n}", "job_id": f"job_q_{turn_n}"})

            user_text = json.loads(request.content.decode("utf-8")).get("text", "")
            user_msg = {
                "message_id": f"cmg_u_{turn_n}",
                "role": "user",
                "status": None,
                "text": user_text,
                "citations": [],
                "unverified_values": [],
                "tables": [],
                "proposed_actions": [],
            }
            state["conv_messages"].setdefault(cid, []).append(user_msg)

            reply_id = f"cmg_a_{turn_n}"
            if state.get("reply_id_points_to_user"):
                reply_id = f"cmg_u_{turn_n}"

            if not state.get("hide_reply_message") and state.get("hide_reply_on_turn") != turn_n:
                replies = state.get("qa_replies") or [
                    {
                        "text": "Hóa đơn cà phê hạt tổng 26.500.000 đ và khớp hợp đồng.",
                        "citations": [
                            {
                                "tool_call_id": "tcl_q1",
                                "values": ["26500000"],
                                "source": {
                                    "label": "Theo hóa đơn",
                                    "open": {"kind": "invoice", "id": "inv_msg_BRD_01_COFFEE_26M5"},
                                },
                            }
                        ],
                        "unverified_values": [],
                        "tables": [],
                        "proposed_actions": [],
                    }
                ]
                reply_data = replies[min(turn_n - 1, len(replies) - 1)]
                reply_status = reply_data.get("status", state.get("reply_status", "completed"))
                state["conv_messages"][cid].append(
                    {
                        "message_id": f"cmg_a_{turn_n}",
                        "role": "assistant",
                        "status": reply_status,
                        **{k: v for k, v in reply_data.items() if k != "status"},
                    }
                )

            job_id = f"job_q_{turn_n}"
            state["jobs_by_id"][job_id] = {
                "job_id": job_id,
                "status": state.get("question_job_status", "completed"),
                "bots_called": [{"bot_id": "procurement"}],
            }
            return httpx.Response(
                202,
                json={"message_id": f"cmg_u_{turn_n}", "reply_message_id": reply_id, "job_id": job_id},
            )

        if path.startswith("/m/conversations/") and method == "GET":
            cid = path.split("/")[-1]
            msgs = state["conv_messages"].get(cid, [])
            return httpx.Response(200, json={"conversation_id": cid, "messages": msgs})

        if path.startswith("/m/jobs/") and method == "GET":
            jid = path.split("/")[-1]
            job = state["jobs_by_id"].get(jid)
            if job is None:
                return httpx.Response(200, json={"job_id": jid, "status": "completed", "bots_called": []})
            # Transition running reinvestigation jobs on second poll to verify polling waits for completion
            if job.get("status") == "running":
                polls = state["job_polls"].get(jid, 0)
                state["job_polls"][jid] = polls + 1
                if polls >= 1:
                    job["status"] = job.get("target_status", "completed")
            return httpx.Response(
                200,
                json={
                    "job_id": job["job_id"],
                    "status": job["status"],
                    "bots_called": job.get("bots_called", []),
                },
            )

        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    return httpx.MockTransport(handler)


def test_live_runner_happy_paths_collection_mode_reinvestigate_multibulk_qa_and_redaction(tmp_path, capsys):
    state: dict[str, Any] = {"start_as_new": True}
    with httpx.Client(transport=_build_mock_live_transport(state)) as mock_client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            case_timeout_s=5.0,
            ingest_timeout_s=5.0,
            model_label="gpt-6-luna",
            client=mock_client,
        )
        out_file = tmp_path / "live_report.json"
        snap_file = tmp_path / "live_snap.json"
        rc = main(
            [
                "--mode",
                "live",
                "--allow-live",
                "--merchant-url",
                "http://127.0.0.1:18001",
                "--sim-url",
                "http://127.0.0.1:18200",
                "--suite",
                "all",
                "--case",
                "BRD_01_COFFEE_26M5",
                "--case",
                "EDGE_BULK_OVER_DAILY",
                "--case",
                "QA_01_BRD01_COFFEE_TOTAL",
                "--repeat",
                "2",
                "--output",
                str(out_file),
                "--save-snapshot",
                str(snap_file),
            ],
            runner_override=runner,
        )

    assert rc == ExitCode.OK
    assert state.get("analysis_started") is True
    assert state.get("reinvestigate_called") is True
    assert len(state.get("archived", [])) >= 2

    raw_report = out_file.read_text(encoding="utf-8")
    raw_snap = snap_file.read_text(encoding="utf-8")
    # Zero token/password leakage in saved JSON report or snapshot
    for secret in ("mock_sig_1234567890", "tok_momo_mock_secret_12345", "demo1234"):
        assert secret not in raw_report
        assert secret not in raw_snap

    report = json.loads(raw_report)
    assert report["is_live_baseline"] is True
    assert report["summary"]["passed"] == 6
    assert report["by_model"]["gpt-6-luna"]["passed"] == 6

    # Verify repeat 2 genuinely observed a NEW reinvestigation job_id rather than reusing repeat 1's job_id
    brd01_runs = [r for r in report["results"] if r["case_id"] == "BRD_01_COFFEE_26M5"]
    assert len(brd01_runs) == 2
    assert brd01_runs[0]["actual"]["job_ids"] != brd01_runs[1]["actual"]["job_ids"]


def test_live_runner_failure_paths_timeout_http500_and_turn2_error(capsys):
    # 1. HTTP 500 on scenario send -> runner_error (exit 2)
    with httpx.Client(transport=_build_mock_live_transport({"fail_send": True})) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "brd6", "--case", "BRD_01_COFFEE_26M5", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][0]["error"]["error_kind"] == "SIM_SEND_FAILED"

    # 2. Timeout when invoice remains investigating -> runner_error (exit 2)
    with httpx.Client(transport=_build_mock_live_transport({"invoice_status": "investigating"})) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            case_timeout_s=0.01,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "brd6", "--case", "BRD_01_COFFEE_26M5", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][0]["error"]["error_kind"] == "INVESTIGATION_TIMEOUT"

    # 3. Multiturn turn 2 HTTP 500 -> runner_error (not eval failed) & conversation archived
    mt_state: dict[str, Any] = {
        "fail_turn": 2,
        "qa_replies": [
            {
                "text": "Hóa đơn 00001425 tổng 26.500.000 đ.",
                "citations": [
                    {
                        "tool_call_id": "tcl_1",
                        "values": ["26500000"],
                        "source": {"label": "Theo hóa đơn", "open": {"kind": "invoice", "id": "inv_msg_BRD_01_COFFEE_26M5"}},
                    }
                ],
                "unverified_values": [],
                "tables": [],
                "proposed_actions": [],
            }
        ],
    }
    with httpx.Client(transport=_build_mock_live_transport(mt_state)) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "multiturn", "--case", "MT_05_CONTEXT_SWITCH_INVOICE", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][0]["status"] == "runner_error"
        assert len(mt_state.get("archived", [])) == 1


def test_live_ask_turn_strict_reply_message_id_and_failed_job_as_runner_error(capsys):
    # 1. Missing reply_message_id in POST /messages response -> INVALID_QUESTION_RESPONSE (runner_error)
    with httpx.Client(transport=_build_mock_live_transport({"omit_reply_message_id": True})) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "qa", "--case", "QA_01_BRD01_COFFEE_TOTAL", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][0]["error"]["error_kind"] == "INVALID_QUESTION_RESPONSE"

    # 2. Assistant reply_message_id missing in conversation (only user message present) -> MUST NOT fall back to user message; times out
    with httpx.Client(transport=_build_mock_live_transport({"hide_reply_message": True})) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            case_timeout_s=0.02,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "qa", "--case", "QA_01_BRD01_COFFEE_TOTAL", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][0]["error"]["error_kind"] == "QUESTION_TIMEOUT"

    # 3. reply_message_id resolves to a message with role='user' -> INVALID_REPLY_MESSAGE (runner_error)
    with httpx.Client(transport=_build_mock_live_transport({"reply_id_points_to_user": True})) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "qa", "--case", "QA_01_BRD01_COFFEE_TOTAL", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][0]["error"]["error_kind"] == "INVALID_REPLY_MESSAGE"

    # 4. Assistant reply status == 'failed' -> QUESTION_JOB_FAILED (runner_error, NOT eval failed)
    with httpx.Client(transport=_build_mock_live_transport({"reply_status": "failed"})) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "qa", "--case", "QA_01_BRD01_COFFEE_TOTAL", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][0]["status"] == "runner_error"
        assert report["results"][0]["error"]["error_kind"] == "QUESTION_JOB_FAILED"

    # 5. GET /m/jobs/{job_id} reports status == 'failed' -> QUESTION_JOB_FAILED (runner_error)
    with httpx.Client(transport=_build_mock_live_transport({"question_job_status": "failed"})) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "qa", "--case", "QA_01_BRD01_COFFEE_TOTAL", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][0]["status"] == "runner_error"
        assert report["results"][0]["error"]["error_kind"] == "QUESTION_JOB_FAILED"


    # 6. Multiturn turn 2 reply missing while turn 1 completed assistant reply exists -> MUST NOT fall back to prior turn
    mt_stale_state: dict[str, Any] = {
        "hide_reply_on_turn": 2,
        "qa_replies": [
            {
                "text": "Hóa đơn 00001425 tổng 26.500.000 đ.",
                "citations": [
                    {
                        "tool_call_id": "tcl_1",
                        "values": ["26500000"],
                        "source": {"label": "Theo hóa đơn", "open": {"kind": "invoice", "id": "inv_msg_BRD_01_COFFEE_26M5"}},
                    }
                ],
                "unverified_values": [],
                "tables": [],
                "proposed_actions": [],
            }
        ],
    }
    with httpx.Client(transport=_build_mock_live_transport(mt_stale_state)) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            case_timeout_s=0.02,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "multiturn", "--case", "MT_05_CONTEXT_SWITCH_INVOICE", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][0]["status"] == "runner_error"
        assert report["results"][0]["error"]["error_kind"] == "QUESTION_TIMEOUT"


def test_live_repeat_paid_or_unreinvestigatable_reports_not_run_and_failed_reinvestigate_is_runner_error(capsys):
    # 1. Paid and auto_pay_eligible invoices on --repeat 2: repeat 1 executes, repeat 2 MUST be not_run
    for status in ("paid", "auto_pay_eligible"):
        with httpx.Client(transport=_build_mock_live_transport({"invoice_status": status})) as client:
            runner = LiveHttpEvalRunner(
                allow_live=True,
                merchant_url="http://127.0.0.1:18001",
                sim_url="http://127.0.0.1:18200",
                poll_interval_s=0.0,
                client=client,
            )
            rc = main(
                ["--mode", "live", "--suite", "brd6", "--case", "BRD_01_COFFEE_26M5", "--repeat", "2", "--json"],
                runner_override=runner,
            )
            assert rc == ExitCode.OK
            report = json.loads(capsys.readouterr().out)
            assert report["summary"]["executed"] == 1
            assert report["summary"]["not_run"] == 1
            assert report["results"][0]["status"] == "passed"
            assert report["results"][1]["status"] == "not_run"
            assert "REPEAT_REINVESTIGATE_UNAVAILABLE" in report["results"][1]["not_run_reason"]

    # 2. POST :reinvestigate returns 409 INVALID_STATE -> repeat 2 MUST be not_run
    with httpx.Client(transport=_build_mock_live_transport({"reinvestigate_409": True})) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "brd6", "--case", "BRD_01_COFFEE_26M5", "--repeat", "2", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.OK
        report = json.loads(capsys.readouterr().out)
        assert report["results"][1]["status"] == "not_run"
        assert "REPEAT_REINVESTIGATE_UNAVAILABLE" in report["results"][1]["not_run_reason"]

    # 3. POST :reinvestigate returns stale job_id (not a new job) -> REINVESTIGATE_NO_NEW_JOB (runner_error)
    with httpx.Client(transport=_build_mock_live_transport({"reinvestigate_stale_job": True})) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "brd6", "--case", "BRD_01_COFFEE_26M5", "--repeat", "2", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][1]["status"] == "runner_error"
        assert report["results"][1]["error"]["error_kind"] == "REINVESTIGATE_NO_NEW_JOB"

    # 4. New reinvestigation job ends with status='failed' -> INVESTIGATION_JOB_FAILED (runner_error)
    with httpx.Client(
        transport=_build_mock_live_transport({"reinvestigate_job_final_status": "failed"})
    ) as client:
        runner = LiveHttpEvalRunner(
            allow_live=True,
            merchant_url="http://127.0.0.1:18001",
            sim_url="http://127.0.0.1:18200",
            poll_interval_s=0.0,
            client=client,
        )
        rc = main(
            ["--mode", "live", "--suite", "brd6", "--case", "BRD_01_COFFEE_26M5", "--repeat", "2", "--json"],
            runner_override=runner,
        )
        assert rc == ExitCode.RUNNER_ERROR
        report = json.loads(capsys.readouterr().out)
        assert report["results"][1]["status"] == "runner_error"
        assert report["results"][1]["error"]["error_kind"] == "INVESTIGATION_JOB_FAILED"
