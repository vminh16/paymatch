"""Contract tests for JSON Schemas, Event Schemas, OpenAPI specs, doc parity, and generated Pydantic v2 models."""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any

import jsonschema
import pytest
import yaml
from openapi_spec_validator import validate as validate_openapi
from openapi_spec_validator.readers import read_from_filename
from pydantic import BaseModel, TypeAdapter, ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCHEMAS_DIR = ROOT / "contracts" / "schemas"
EVENTS_DIR = ROOT / "contracts" / "events"
OPENAPI_DIR = ROOT / "contracts" / "openapi"
MERCHANT_SPEC_PATH = OPENAPI_DIR / "core-merchant.yaml"
CONSOLE_SPEC_PATH = OPENAPI_DIR / "core-console.yaml"
INTERNAL_SPEC_PATH = OPENAPI_DIR / "core-internal.yaml"
GATE_SPEC_PATH = OPENAPI_DIR / "gate.yaml"
SIM_SPEC_PATH = OPENAPI_DIR / "sim-world.yaml"

AGENT_RUNTIME_DOC = ROOT / "docs" / "03-agents" / "agent-runtime.md"
INTERNAL_API_DOC = ROOT / "docs" / "05-api" / "internal-api.md"
EVENTS_DOC = ROOT / "docs" / "05-api" / "events.md"
SCHEMAS_DOC = ROOT / "docs" / "05-api" / "schemas.md"
CONTRACTS_PY_SRC = ROOT / "packages" / "contracts-py" / "src" / "paymatch_contracts"

EXPECTED_MERCHANT_PATHS = {
    "/m/conversations/{conversation_id}/analysis",
    "/m/conversations/{conversation_id}/analysis/events",
    "/m/invoices/{invoice_id}/document",
    "/m/invoices/{invoice_id}/manual-fields",
    "/m/business-clock",
    "/m/cash-flow",
    "/m/auto-pay-budget",
    "/m/price-trends",
    "/m/sources",
    "/m/digest",
    "/m/wallet",
    "/m/expense-records",
    "/m/summaries/daily",
    "/m/statistics",
    "/m/payments",
    "/m/bots",
    "/m/bots/{bot_id}/memories",
    "/m/bots/{bot_id}/memories/{memory_id}",
    "/m/bots/{bot_id}/memories/{memory_id}:revoke",
    "/m/bots/{bot_id}/memory-proposals",
    "/m/bots/{bot_id}/memory-proposals/{proposal_id}:approve",
    "/m/bots/{bot_id}/memory-proposals/{proposal_id}:reject",
    "/m/healthz",
    "/m/readyz",
    "/m/auth/session",
    "/m/me",
    "/m/invoices",
    "/m/invoices/{invoice_id}",
    "/m/invoices/{invoice_id}/findings",
    "/m/invoices/{invoice_id}/trace",
    "/m/invoices/{invoice_id}/jobs",
    "/m/invoices/{invoice_id}/approval-preview",
    "/m/invoices/{invoice_id}:approve",
    "/m/invoices/{invoice_id}:reject",
    "/m/invoices/{invoice_id}:schedule",
    "/m/invoices/{invoice_id}:pay-now",
    "/m/invoices/{invoice_id}:cancel-payment",
    "/m/invoices/{invoice_id}:reinvestigate",
    "/m/invoices/{invoice_id}:link-purchase-order",
    "/m/invoices/{invoice_id}:unlink-purchase-order",
    "/m/invoices/{invoice_id}/adjustment-request",
    "/m/invoices:upload",
    "/m/jobs/{job_id}",
    "/m/jobs/{job_id}/events",
    "/m/events",
    "/m/approval-queue",
    "/m/approval-batches:preview",
    "/m/approval-batches",
    "/m/approval-batches/{batch_id}",
    "/m/notifications",
    "/m/notifications/{notification_id}:read",
    "/m/stores",
    "/m/purchase-orders",
    "/m/purchase-orders/{purchase_order_id}",
    "/m/purchase-orders/{purchase_order_id}:cancel",
    "/m/purchase-orders/{purchase_order_id}/escrow-preview",
    "/m/escrows",
    "/m/escrows/{escrow_id}",
    "/m/goods-receipts",
    "/m/vendors",
    "/m/vendors/{vendor_id}",
    "/m/vendors/{vendor_id}/account-changes",
    "/m/vendor-verifications",
    "/m/vendor-verifications/{verification_id}",
    "/m/vendor-verifications/{verification_id}:record-callback",
    "/m/vendor-verifications/{verification_id}:approve",
    "/m/vendor-verifications/{verification_id}:reject",
    "/m/step-up-previews",
    "/m/platform-limits",
    "/m/mandate",
    "/m/mandates",
    "/m/auto-pay-suspensions",
    "/m/auto-pay-suspensions/{vendor_id}:lift",
    "/m/demo:reset",
    "/m/conversations",
    "/m/conversations/{conversation_id}",
    "/m/conversations/{conversation_id}/messages",
    "/m/conversations/{conversation_id}:archive",
}

EXPECTED_CONSOLE_PATHS = {
    "/console/tenants",
    "/console/tenants/{tenant_id}/stores",
    "/console/tools",
    "/console/tool-grants",
    "/console/bots",
    "/console/bots/{bot_id}/metrics",
    "/console/model-configs",
    "/console/policies",
    "/console/tool-grants/{grant_id}:revoke",
    "/console/audit-log",
    "/console/healthz",
    "/console/readyz",
    "/console/auth/session",
    "/console/me",
    "/console/alerts",
    "/console/alerts/{alert_id}",
    "/console/alerts/{alert_id}:assign",
    "/console/alerts/{alert_id}:dismiss",
    "/console/cases",
    "/console/cases/{case_id}",
    "/console/cases/{case_id}/actions",
    "/console/case-actions/{action_id}:approve",
    "/console/case-actions/{action_id}:reject",
    "/console/case-actions/{action_id}:withdraw",
    "/console/cases/{case_id}:close",
    "/console/cross-alerts",
    "/console/cross-alerts/{cross_alert_id}",
    "/console/kill-switches",
    "/console/kill-switches/targets",
    "/console/kill-switches/{kill_switch_id}/release-requests",
    "/console/kill-switch-release-requests/{request_id}:approve",
    "/console/kill-switch-release-requests/{request_id}:reject",
    "/console/evidence",
    "/console/evidence/documents/{document_id}",
    "/console/access-log",
    "/console/jobs",
    "/console/jobs/{job_id}/trace",
}

EXPECTED_INTERNAL_PATHS = {
    "/internal/healthz",
    "/internal/readyz",
    "/internal/jobs:claim",
    "/internal/jobs/{job_id}/session",
    "/internal/jobs/{job_id}/heartbeat",
    "/internal/jobs/{job_id}/progress",
    "/internal/jobs/{job_id}/trace-events",
    "/internal/jobs/{job_id}/findings",
    "/internal/jobs/{job_id}/bot-answers",
    "/internal/jobs/{job_id}:complete",
    "/internal/jobs/{job_id}:fail",
    "/internal/model-configs",
    "/internal/tools",
    "/internal/tools/{tool_id}:invoke",
    "/internal/webhooks/rails",
}

EXPECTED_GATE_PATHS = {
    "/gate/payments",
    "/gate/healthz",
    "/gate/readyz",
    "/gate/evaluate",
    "/gate/budgets/{tenant_id}/{date}",
    "/gate/intents",
    "/gate/intents/{payment_intent_id}",
    "/gate/intents/{payment_intent_id}:execute",
    "/gate/intents/{payment_intent_id}:cancel",
    "/gate/escrows",
    "/gate/escrows/{escrow_id}",
    "/gate/escrows/{escrow_id}:release",
    "/gate/escrows/{escrow_id}:refund",
    "/gate/demo:reset",
}

EVENT_ENVELOPE_REQUIRED = {
    "event_id",
    "type",
    "schema_version",
    "occurred_at",
    "tenant_id",
    "trace_id",
    "data",
}


def _snake_to_pascal(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


def _build_registry() -> Registry:
    resources: list[tuple[str, Resource]] = []
    for schema_path in sorted(SCHEMAS_DIR.glob("*.schema.json")):
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(schema)
        resources.append((schema_path.resolve().as_uri(), resource))
        if "$id" in schema:
            resources.append((schema["$id"], resource))
    for event_path in sorted(EVENTS_DIR.glob("*.schema.json")):
        event_schema = json.loads(event_path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(event_schema)
        resources.append((event_path.resolve().as_uri(), resource))
        if "$id" in event_schema:
            resources.append((event_schema["$id"], resource))
    for spec_path in sorted(OPENAPI_DIR.glob("*.yaml")):
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(spec, default_specification=DRAFT202012)
        resources.append((spec_path.resolve().as_uri(), resource))
    return Registry().with_resources(resources)


def _extract_reason_codes_from_doc() -> set[str]:
    text = AGENT_RUNTIME_DOC.read_text(encoding="utf-8")
    match = re.search(r"^## 5a\..*?(?=^## 6\.)", text, flags=re.MULTILINE | re.DOTALL)
    assert match is not None, "Section 5a not found in docs/03-agents/agent-runtime.md"
    section = match.group(0)
    codes: set[str] = set()
    for line in section.splitlines():
        if not line.startswith("| `"):
            continue
        first_col = line.split("|")[1]
        for code in re.findall(r"`([A-Z][A-Z0-9_]+)`", first_col):
            codes.add(code)
    return codes


def _extract_v1_tools_from_internal_api_doc() -> set[str]:
    text = INTERNAL_API_DOC.read_text(encoding="utf-8")
    match = re.search(r"^## 2\. Tool.*?(?=^## 3\.)", text, flags=re.MULTILINE | re.DOTALL)
    assert match is not None, "Section 2 not found in docs/05-api/internal-api.md"
    section = match.group(0)
    tools: set[str] = set()
    for line in section.splitlines():
        if not line.startswith("| `"):
            continue
        first_col = line.split("|")[1]
        for tool_id in re.findall(r"`([a-z][a-z0-9_]*)`", first_col):
            tools.add(tool_id)
    return tools


def _extract_event_types_from_events_doc() -> set[str]:
    text = EVENTS_DOC.read_text(encoding="utf-8")
    match = re.search(r"^## 2\..*?(?=^## 3\.)", text, flags=re.MULTILINE | re.DOTALL)
    assert match is not None, "Section 2 not found in docs/05-api/events.md"
    section = match.group(0)
    event_types: set[str] = set()
    for line in section.splitlines():
        if not line.startswith("| `"):
            continue
        first_col = line.split("|")[1]
        for ev_type in re.findall(r"`([a-z][a-z0-9_]*\.[a-z][a-z0-9_]*)`", first_col):
            event_types.add(ev_type)
    return event_types


def _extract_gate_reason_codes_from_schemas_doc() -> set[str]:
    text = SCHEMAS_DOC.read_text(encoding="utf-8")
    match = re.search(
        r"^GateReason:\n.*?(?=^PaymentIntentStatus:)",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    assert match is not None, "GateReason block not found in docs/05-api/schemas.md"
    block = match.group(0)
    return set(re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b", block))


def test_every_openapi_file_validates():
    spec_files = sorted(
        p for p in OPENAPI_DIR.iterdir() if p.suffix in {".yaml", ".yml", ".json"}
    )
    assert len(spec_files) >= 4
    for spec_path in spec_files:
        spec_dict, base_uri = read_from_filename(str(spec_path))
        validate_openapi(spec_dict, base_uri=base_uri)


def test_openapi_scopes_metadata_and_auth_boundaries():
    merchant_spec = yaml.safe_load(MERCHANT_SPEC_PATH.read_text(encoding="utf-8"))
    assert merchant_spec["openapi"] == "3.1.0"
    assert merchant_spec["info"]["version"] == "0.1.0"
    assert set(merchant_spec["paths"].keys()) == EXPECTED_MERCHANT_PATHS

    console_spec = yaml.safe_load(CONSOLE_SPEC_PATH.read_text(encoding="utf-8"))
    assert console_spec["openapi"] == "3.1.0"
    assert console_spec["info"]["version"] == "0.1.0"
    assert console_spec["servers"][0]["url"] == "http://localhost:8002"
    assert set(console_spec["paths"].keys()) == EXPECTED_CONSOLE_PATHS
    assert all(p.startswith("/console/") for p in console_spec["paths"])
    assert console_spec["security"] == [{"staffBearerAuth": []}]
    assert console_spec["paths"]["/console/auth/session"]["post"].get("security") == []
    # Console C1-C2 must never expose tenant invoice listing
    assert not any("/invoices" in p for p in console_spec["paths"])

    internal_spec = yaml.safe_load(INTERNAL_SPEC_PATH.read_text(encoding="utf-8"))
    assert internal_spec["openapi"] == "3.1.0"
    assert internal_spec["info"]["version"] == "0.1.0"
    assert internal_spec["servers"][0]["url"] == "http://localhost:8003"
    assert set(internal_spec["paths"].keys()) == EXPECTED_INTERNAL_PATHS
    assert all(p.startswith("/internal/") for p in internal_spec["paths"])

    # Verify two auth schemes in core-internal.yaml are never mixed on the same operation
    capability_ops = {
        ("post", "/internal/jobs/{job_id}/findings"),
        ("post", "/internal/jobs/{job_id}/bot-answers"),
        ("get", "/internal/tools"),
        ("post", "/internal/tools/{tool_id}:invoke"),
    }
    probe_ops = {
        ("get", "/internal/healthz"),
        ("get", "/internal/readyz"),
    }
    for path, path_item in internal_spec["paths"].items():
        for method, op in path_item.items():
            if method not in {"get", "post", "patch", "put", "delete"}:
                continue
            sec = op.get("security")
            assert sec is not None, f"{method.upper()} {path} must declare explicit security"
            if (method, path) in probe_ops:
                assert sec == []
            elif (method, path) in capability_ops:
                assert sec == [{"CapabilityBearerAuth": []}]
            else:
                assert sec == [{"ServiceKeyAuth": []}]

    gate_spec = yaml.safe_load(GATE_SPEC_PATH.read_text(encoding="utf-8"))
    assert gate_spec["openapi"] == "3.1.0"
    assert gate_spec["info"]["version"] == "0.1.0"
    assert gate_spec["servers"][0]["url"] == "http://localhost:8100"
    assert set(gate_spec["paths"].keys()) == EXPECTED_GATE_PATHS
    assert all(p.startswith("/gate/") for p in gate_spec["paths"])
    assert gate_spec["security"] == [{"ServiceKeyAuth": []}]

    # Coordinator decision #7: GET /gate/intents requires tenant_id query parameter
    list_intents_params = {
        p["name"]: p
        for p in gate_spec["paths"]["/gate/intents"]["get"]["parameters"]
        if "name" in p
    }
    assert "tenant_id" in list_intents_params
    assert list_intents_params["tenant_id"]["in"] == "query"
    assert list_intents_params["tenant_id"]["required"] is True

    # Coordinator decision #6: EvaluateResponse.payee_account_id is nullable (null only on DENY)
    eval_payee = gate_spec["components"]["schemas"]["EvaluateResponse"]["properties"][
        "payee_account_id"
    ]
    assert eval_payee["type"] == ["string", "null"]


def test_healthz_and_readyz_have_empty_security_in_all_openapi_specs():
    expected_prefixes = {
        "core-merchant.yaml": "/m",
        "core-console.yaml": "/console",
        "core-internal.yaml": "/internal",
        "gate.yaml": "/gate",
        "sim-world.yaml": "/sim",
    }
    for filename, prefix in expected_prefixes.items():
        spec = yaml.safe_load((OPENAPI_DIR / filename).read_text(encoding="utf-8"))
        for probe in (f"{prefix}/healthz", f"{prefix}/readyz"):
            assert probe in spec["paths"], f"{filename} missing {probe}"
            assert spec["paths"][probe]["get"].get("security") == [], (
                f"{filename} {probe} must have security: []"
            )


def test_every_json_schema_is_valid_2020_12():
    schema_files = sorted(SCHEMAS_DIR.glob("*.schema.json"))
    assert len(schema_files) >= 50
    for schema_path in schema_files:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema", (
            f"{schema_path.name} must declare JSON Schema 2020-12"
        )
        jsonschema.Draft202012Validator.check_schema(schema)


def test_every_event_schema_matches_events_doc_and_validates_examples():
    from paymatch_contracts import events as pc_events

    doc_event_types = _extract_event_types_from_events_doc()
    assert len(doc_event_types) == 27

    event_files = sorted(EVENTS_DIR.glob("*.schema.json"))
    file_event_types = {p.name[: -len(".schema.json")] for p in event_files}
    assert file_event_types == doc_event_types, (
        f"Event schema files vs events.md mismatch. "
        f"Extra files: {file_event_types - doc_event_types}, "
        f"missing files: {doc_event_types - file_event_types}"
    )

    registry = _build_registry()
    format_checker = jsonschema.Draft202012Validator.FORMAT_CHECKER

    for event_path in event_files:
        ev_type = event_path.name[: -len(".schema.json")]
        schema = json.loads(event_path.read_text(encoding="utf-8"))
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        jsonschema.Draft202012Validator.check_schema(schema)

        assert set(schema["required"]) == EVENT_ENVELOPE_REQUIRED
        assert set(schema["properties"].keys()) == EVENT_ENVELOPE_REQUIRED
        assert schema["properties"]["type"]["const"] == ev_type

        examples = schema.get("examples", [])
        assert examples, f"{event_path.name} must include at least one example"

        validator = jsonschema.Draft202012Validator(
            schema, registry=registry, format_checker=format_checker
        )
        model_cls = getattr(pc_events, schema["title"])

        for idx, example in enumerate(examples):
            errors = list(validator.iter_errors(example))
            assert not errors, (
                f"{event_path.name} example[{idx}] failed validation: "
                + "; ".join(e.message for e in errors)
            )
            inst = model_cls.model_validate(example)
            dumped = inst.model_dump(mode="json", by_alias=True)
            assert dumped == example or model_cls.model_validate(dumped) == inst
            assert model_cls.model_validate(dumped) == inst

    # Coordinator decision #3 & #8 checks on event schemas
    progressed = json.loads((EVENTS_DIR / "job.progressed.schema.json").read_text(encoding="utf-8"))
    progressed_props = set(progressed["properties"]["data"]["properties"].keys())
    assert {"step", "severity", "reason_code", "text_delta"} <= progressed_props

    indicator_ref_schema = json.loads(
        (SCHEMAS_DIR / "indicator-ref.schema.json").read_text(encoding="utf-8")
    )
    assert set(indicator_ref_schema["required"]) == {"kind", "value_hash"}
    assert indicator_ref_schema["properties"]["value_hash"]["pattern"] == "^[0-9a-f]{64}$"

    for indicator_ev in (
        "indicator.flagged.schema.json",
        "cross_alert.published.schema.json",
        "hard_block.applied.schema.json",
    ):
        ev_schema = json.loads((EVENTS_DIR / indicator_ev).read_text(encoding="utf-8"))
        item_schema = ev_schema["properties"]["data"]["properties"]["indicators"]["items"]
        assert item_schema == {"$ref": "../schemas/indicator-ref.schema.json"}


def test_every_openapi_example_validates_against_its_schema():
    registry = _build_registry()
    format_checker = jsonschema.Draft202012Validator.FORMAT_CHECKER
    spec_paths = [
        MERCHANT_SPEC_PATH,
        CONSOLE_SPEC_PATH,
        INTERNAL_SPEC_PATH,
        GATE_SPEC_PATH,
        SIM_SPEC_PATH,
    ]

    total_validated = 0
    for spec_path in spec_paths:
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        validator_id = f"{spec_path.parent.resolve().as_uri()}/__{spec_path.stem}_validator__.json"

        def _validate(schema_obj: dict[str, Any], value: Any, label: str) -> None:
            wrapped = {
                "$id": validator_id,
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "components": spec.get("components", {}),
                **schema_obj,
            }
            validator = jsonschema.Draft202012Validator(
                wrapped,
                registry=registry,
                format_checker=format_checker,
            )
            errors = sorted(validator.iter_errors(value), key=lambda e: list(e.path))
            assert not errors, (
                f"{spec_path.name} example {label} failed schema validation:\n"
                + "\n".join(f"  - {list(e.path)}: {e.message}" for e in errors)
            )

        spec_validated = 0
        for path, path_item in spec["paths"].items():
            for method, operation in path_item.items():
                if method not in {"get", "post", "patch", "put", "delete"}:
                    continue

                req_body = operation.get("requestBody", {})
                for media_type, media_obj in req_body.get("content", {}).items():
                    if media_type != "application/json":
                        continue
                    schema_obj = media_obj["schema"]
                    if "example" in media_obj:
                        _validate(
                            schema_obj,
                            media_obj["example"],
                            f"{method.upper()} {path} req:example",
                        )
                        spec_validated += 1
                    for ex_name, ex_obj in media_obj.get("examples", {}).items():
                        _validate(
                            schema_obj,
                            ex_obj["value"],
                            f"{method.upper()} {path} req:{ex_name}",
                        )
                        spec_validated += 1

                for status_code, resp_obj in operation.get("responses", {}).items():
                    if "$ref" in resp_obj:
                        ref_name = resp_obj["$ref"].split("/")[-1]
                        resp_obj = spec["components"]["responses"][ref_name]
                    for media_type, media_obj in resp_obj.get("content", {}).items():
                        if media_type in {"application/json", "application/problem+json"}:
                            schema_obj = media_obj["schema"]
                            if "example" in media_obj:
                                _validate(
                                    schema_obj,
                                    media_obj["example"],
                                    f"{method.upper()} {path} {status_code} resp:example",
                                )
                                spec_validated += 1
                            for ex_name, ex_obj in media_obj.get("examples", {}).items():
                                _validate(
                                    schema_obj,
                                    ex_obj["value"],
                                    f"{method.upper()} {path} {status_code} resp:{ex_name}",
                                )
                                spec_validated += 1
                        elif media_type == "text/event-stream":
                            sse_schema_name = (
                                "JobSseEventData" if "jobs" in path else "TenantSseEventData"
                            )
                            sse_schema = spec["components"]["schemas"][sse_schema_name]
                            for ex_name, ex_obj in media_obj.get("examples", {}).items():
                                data_lines = [
                                    line[len("data:") :].strip()
                                    for line in ex_obj["value"].splitlines()
                                    if line.startswith("data:")
                                ]
                                assert data_lines, f"SSE example {path}:{ex_name} has no data lines"
                                for idx, raw_json in enumerate(data_lines):
                                    _validate(
                                        sse_schema,
                                        json.loads(raw_json),
                                        f"{method.upper()} {path} sse:{ex_name}[{idx}]",
                                    )
                                    spec_validated += 1

        assert spec_validated >= 10, (
            f"Expected >= 10 validated examples in {spec_path.name}, got {spec_validated}"
        )
        total_validated += spec_validated

    assert total_validated >= 90


def test_every_v1_tool_in_internal_api_doc_has_input_output_schemas():
    from paymatch_contracts import internal

    doc_tools = _extract_v1_tools_from_internal_api_doc()
    assert len(doc_tools) == 31

    internal_spec = yaml.safe_load(INTERNAL_SPEC_PATH.read_text(encoding="utf-8"))
    schemas = internal_spec["components"]["schemas"]

    spec_tool_enum = set(schemas["V1ToolId"]["enum"])
    model_tool_enum = {member.value for member in internal.V1ToolId}
    assert spec_tool_enum == doc_tools
    assert model_tool_enum == doc_tools

    for tool_id in sorted(doc_tools):
        pascal = _snake_to_pascal(tool_id)
        in_name = f"{pascal}Input"
        out_name = f"{pascal}Output"
        assert in_name in schemas, f"Missing {in_name} in core-internal.yaml components.schemas"
        assert out_name in schemas, f"Missing {out_name} in core-internal.yaml components.schemas"
        jsonschema.Draft202012Validator.check_schema(schemas[in_name])
        jsonschema.Draft202012Validator.check_schema(schemas[out_name])
        assert hasattr(internal, in_name), f"Missing generated model internal.{in_name}"
        assert hasattr(internal, out_name), f"Missing generated model internal.{out_name}"


def test_reason_code_enum_matches_agent_runtime_doc():
    from paymatch_contracts import ReasonCode

    doc_codes = _extract_reason_codes_from_doc()
    schema = json.loads((SCHEMAS_DIR / "reason-code.schema.json").read_text(encoding="utf-8"))
    schema_codes = set(schema["enum"])
    model_codes = {member.value for member in ReasonCode}

    assert len(schema["enum"]) == len(schema_codes), "Duplicate codes in reason-code.schema.json"
    assert schema_codes == doc_codes, (
        f"Schema vs doc mismatch. Extra in schema: {schema_codes - doc_codes}, "
        f"missing from schema: {doc_codes - schema_codes}"
    )
    assert model_codes == doc_codes


def test_every_gate_reason_code_in_schemas_doc_appears_in_gate_spec():
    from paymatch_contracts import GateReason, gate

    doc_codes = _extract_gate_reason_codes_from_schemas_doc()
    assert len(doc_codes) == 19

    gate_reason_schema = json.loads(
        (SCHEMAS_DIR / "gate-reason.schema.json").read_text(encoding="utf-8")
    )
    schema_codes = set(gate_reason_schema["properties"]["code"]["enum"])
    assert schema_codes == doc_codes

    gate_yaml_text = GATE_SPEC_PATH.read_text(encoding="utf-8")
    for code in sorted(doc_codes):
        assert code in gate_yaml_text, f"GateReason code {code} missing from gate.yaml"

    gate_model_codes = {member.value for member in gate.Code}
    assert gate_model_codes == doc_codes

    # Verify GateReason shared model validates every code
    for code in sorted(doc_codes):
        inst = GateReason.model_validate(
            {"code": code, "layer": "hard_rule", "detail": f"Test {code}"}
        )
        assert inst.code.value == code


def test_generated_files_have_header_comment():
    py_files = sorted(CONTRACTS_PY_SRC.rglob("*.py"))
    assert py_files, "No generated Python files found in paymatch_contracts"
    for py_file in py_files:
        first_line = py_file.read_text(encoding="utf-8").splitlines()[0]
        assert first_line == "# generated — do not edit", (
            f"{py_file} missing generated header comment (got {first_line!r})"
        )


def test_generated_models_import_and_roundtrip_examples():
    import paymatch_contracts as pc
    from paymatch_contracts import console, events, gate, internal, merchant

    assert hasattr(console, "AlertDetail")
    assert hasattr(console, "CrossAlert")
    assert hasattr(console, "KillSwitch")
    assert hasattr(console, "KillSwitchReleaseRequest")

    merchant_spec = yaml.safe_load(MERCHANT_SPEC_PATH.read_text(encoding="utf-8"))
    internal_spec = yaml.safe_load(INTERNAL_SPEC_PATH.read_text(encoding="utf-8"))
    gate_spec = yaml.safe_load(GATE_SPEC_PATH.read_text(encoding="utf-8"))

    invoice_examples = merchant_spec["paths"]["/m/invoices/{invoice_id}"]["get"]["responses"][
        "200"
    ]["content"]["application/json"]["examples"]
    yellow_inv = invoice_examples["yellow_cups_shrinkflation"]["value"]
    green_inv = invoice_examples["green_coffee_autopay"]["value"]
    red_inv = invoice_examples["red_syrup_new_vendor_fraud"]["value"]

    findings_ex = merchant_spec["paths"]["/m/invoices/{invoice_id}/findings"]["get"]["responses"][
        "200"
    ]["content"]["application/json"]["examples"]["yellow_cups_shrinkflation"]["value"]
    preview_ex = merchant_spec["paths"]["/m/invoices/{invoice_id}/approval-preview"]["get"][
        "responses"
    ]["200"]["content"]["application/json"]["examples"]["yellow_cups_require_approval"]["value"]
    approve_resp_ex = merchant_spec["paths"]["/m/invoices/{invoice_id}:approve"]["post"][
        "responses"
    ]["200"]["content"]["application/json"]["examples"]["approved_cups_yellow"]["value"]
    reject_resp_ex = merchant_spec["paths"]["/m/invoices/{invoice_id}:reject"]["post"][
        "responses"
    ]["200"]["content"]["application/json"]["examples"]["rejected_cups_with_adjustment"]["value"]
    adj_ex = merchant_spec["paths"]["/m/invoices/{invoice_id}/adjustment-request"]["get"][
        "responses"
    ]["200"]["content"]["application/json"]["examples"]["cups_shrinkflation_draft"]["value"]
    job_ex = merchant_spec["paths"]["/m/jobs/{job_id}"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["examples"]["completed_cups_job"]["value"]
    notif_page_ex = merchant_spec["paths"]["/m/notifications"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["examples"]["demo_notifications"]["value"]
    me_ex = merchant_spec["paths"]["/m/me"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["examples"]["owner_lan"]["value"]
    auth_ex = merchant_spec["paths"]["/m/auth/session"]["post"]["responses"]["200"]["content"][
        "application/json"
    ]["examples"]["owner_lan"]["value"]
    queue_ex = merchant_spec["paths"]["/m/approval-queue"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["examples"]["by_vendor"]["value"]
    inv_page_ex = merchant_spec["paths"]["/m/invoices"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["examples"]["brd_14_six_scenarios"]["value"]
    upload_ex = merchant_spec["paths"]["/m/invoices:upload"]["post"]["responses"]["202"][
        "content"
    ]["application/json"]["examples"]["accepted_xml"]["value"]
    reset_ex = merchant_spec["paths"]["/m/demo:reset"]["post"]["responses"]["200"]["content"][
        "application/json"
    ]["examples"]["demo_reset_ok"]["value"]
    problem_ex = merchant_spec["paths"]["/m/invoices/{invoice_id}:approve"]["post"]["responses"][
        "409"
    ]["content"]["application/problem+json"]["examples"]["mandate_review_only"]["value"]

    finding_sub_ex = internal_spec["paths"]["/internal/jobs/{job_id}/findings"]["post"][
        "requestBody"
    ]["content"]["application/json"]["examples"]["procurement_shrinkflation"]["value"]
    finding_sup_ex = internal_spec["paths"]["/internal/jobs/{job_id}/findings"]["post"][
        "responses"
    ]["201"]["content"]["application/json"]["examples"]["filtered_for_supervisor"]["value"]
    bot_answer_ex = internal_spec["paths"]["/internal/jobs/{job_id}/bot-answers"]["post"][
        "responses"
    ]["201"]["content"]["application/json"]["examples"]["verified_bot_answer"]["value"]
    session_ex = internal_spec["paths"]["/internal/jobs/{job_id}/session"]["post"]["responses"][
        "200"
    ]["content"]["application/json"]["examples"]["investigate_goods_session"]["value"]
    model_cfg_ex = internal_spec["paths"]["/internal/model-configs"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["examples"]["default_configs"]["value"][0]
    tool_def_ex = internal_spec["paths"]["/internal/tools"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["examples"]["procurement_tools"]["value"][0]
    tool_res_ex = internal_spec["paths"]["/internal/tools/{tool_id}:invoke"]["post"]["responses"][
        "200"
    ]["content"]["application/json"]["examples"]["price_check_shrinkflation_result"]["value"]
    complete_ans_req = internal_spec["paths"]["/internal/jobs/{job_id}:complete"]["post"][
        "requestBody"
    ]["content"]["application/json"]["examples"]["complete_question_answer"]["value"]

    pi_ex = gate_spec["paths"]["/gate/intents"]["post"]["responses"]["201"]["content"][
        "application/json"
    ]["examples"]["authorized_cups"]["value"]
    escrow_ex = gate_spec["paths"]["/gate/escrows"]["post"]["responses"]["201"]["content"][
        "application/json"
    ]["examples"]["held_escrow"]["value"]

    schema_samples: dict[str, tuple[Any, Any]] = {
        "MoneyVnd": (pc.MoneyVnd, 22400000),
        "SignedMoneyVnd": (pc.SignedMoneyVnd, -1620000),
        "Decimal": (pc.Decimal, "518518.518519"),
        "Timestamp": (pc.Timestamp, "2026-11-26T08:25:42+07:00"),
        "LocalDate": (pc.LocalDate, "2026-11-26"),
        "Severity": (pc.Severity, "yellow"),
        "Provenance": (pc.Provenance, "untrusted"),
        "Channel": (pc.Channel, "bank_transfer"),
        "InvoiceType": (pc.InvoiceType, "goods"),
        "ReasonCode": (pc.ReasonCode, "PACK_SIZE_CHANGED"),
        "UntrustedText": (pc.UntrustedText, yellow_inv["untrusted"]["seller_name"]),
        "InvoiceStatus": (pc.InvoiceStatus, "pending_approval"),
        "InvoiceSource": (pc.InvoiceSource, "email"),
        "JobStatus": (pc.JobStatus, "completed"),
        "TaskType": (pc.TaskType, "investigate_invoice"),
        "ApprovalMethod": (pc.ApprovalMethod, "single"),
        "PaymentIntentStatus": (pc.PaymentIntentStatus, "settled"),
        "EscrowStatus": (pc.EscrowStatus, "held"),
        "NotificationKind": (pc.NotificationKind, "verification_needed"),
        "BotStatus": (pc.BotStatus, "active"),
        "FactKey": (pc.FactKey, "wallet_balance_vnd"),
        "IndicatorKind": (pc.IndicatorKind, "account_hash"),
        "IndicatorRef": (
            pc.IndicatorRef,
            {
                "kind": "account_hash",
                "value_hash": "c7dfe487bab58ead104ced293dedb9d0c93415fb6d57829084a2f0caba57212a",
            },
        ),
        "KillSwitchScope": (pc.KillSwitchScope, "auto_pay_global"),
        "MandateMode": (pc.MandateMode, "auto_pay"),
        "VendorAccountStatus": (pc.VendorAccountStatus, "verified"),
        "InvoiceSummary": (pc.InvoiceSummary, inv_page_ex["items"][0]),
        "Invoice": (pc.Invoice, yellow_inv),
        "InvoiceLine": (pc.InvoiceLine, yellow_inv["lines"][0]),
        "EvidenceRef": (pc.EvidenceRef, findings_ex[0]["evidence"][0]),
        "Brief": (pc.Brief, yellow_inv["brief"]),
        "Finding": (pc.Finding, findings_ex[0]),
        "FindingSubmission": (pc.FindingSubmission, finding_sub_ex),
        "FindingForSupervisor": (pc.FindingForSupervisor, finding_sup_ex),
        "BotAnswer": (pc.BotAnswer, bot_answer_ex),
        "Job": (pc.Job, job_ex),
        "GateReason": (pc.GateReason, preview_ex["gate_reasons"][0]),
        "Verification": (
            pc.Verification,
            {
                "called_phone_on_file": True,
                "result": "confirmed",
                "note": "Đã gọi 0280***003 xác nhận với kế toán trưởng NCC.",
                "at": "2026-11-26T08:30:00+07:00",
            },
        ),
        "ApprovalSummary": (pc.ApprovalSummary, green_inv["approval"]),
        "Approval": (pc.Approval, approve_resp_ex["approval"]),
        "ApprovalPreview": (pc.ApprovalPreview, preview_ex),
        "AdjustmentRequest": (pc.AdjustmentRequest, adj_ex),
        "Problem": (pc.Problem, problem_ex),
        "Page": (pc.Page, inv_page_ex),
        "Notification": (pc.Notification, notif_page_ex["items"][0]),
        "User": (pc.User, auth_ex["user"]),
        "PaymentIntent": (pc.PaymentIntent, pi_ex),
        "Escrow": (pc.Escrow, escrow_ex),
        "Mandate": (
            pc.Mandate,
            {
                "mandate_id": "man_01M885AXP309SER6BAC46N5FJT",
                "version": 1,
                "mode": "auto_pay",
                "limits": {"per_invoice_vnd": 30000000, "per_day_vnd": 50000000},
                "auto_pay_vendor_ids": ["ven_01M88CGAPGH0KRTMDHYVB4JF3C"],
                "channel_rules": [{"invoice_type": "software", "channel": "virtual_card"}],
                "bulk_approvable": [{"reason_codes": ["NON_XML_SOURCE"], "max_amount_vnd": 2000000}],
                "auto_pay_window": {"start": "07:00", "end": "22:00"},
                "signed": {
                    "by_user_id": "usr_01M885AXP309SER6BAC46N5FJT",
                    "method": "otp",
                    "auth_proof_jti": "jti_mandate_001",
                    "at": "2026-01-05T08:00:00+07:00",
                },
                "created_at": "2026-01-05T08:00:00+07:00",
            },
        ),
        "PlatformLimits": (
            pc.PlatformLimits,
            {
                "auto_pay_per_invoice_vnd": 30000000,
                "auto_pay_per_day_vnd": 50000000,
                "updated_at": "2026-01-01T08:00:00+07:00",
            },
        ),
        "AutoPaySuspension": (
            pc.AutoPaySuspension,
            {
                "vendor_id": "ven_01M8876N5RKZ3A9GRME2NFSMH0",
                "reason_codes": ["PACK_SIZE_CHANGED", "PRICE_ABOVE_CONTRACT"],
                "source_invoice_id": "inv_01M882P8NTCDKGE2KVFMBTS5RK",
                "suspended_at": "2026-11-26T08:25:42+07:00",
                "lifted_at": None,
                "lifted_by": None,
            },
        ),
        "Vendor": (
            pc.Vendor,
            {
                "vendor_id": "ven_01M8876N5RKZ3A9GRME2NFSMH0",
                "name": "CÔNG TY TNHH BAO BÌ NHỰA XANH VIỆT",
                "tax_id": "0999010003",
                "phone_on_file_masked": "0280***003",
                "status": "active",
                "created_at": "2026-01-05T08:00:00+07:00",
            },
        ),
        "VendorAccount": (
            pc.VendorAccount,
            {
                "vendor_account_id": "vac_01M883RZCB3B6Y8WG7WQVC1BBY",
                "vendor_id": "ven_01M8876N5RKZ3A9GRME2NFSMH0",
                "kind": "bank_account",
                "bank_code": "NVB",
                "bank_name": "Ngân hàng Mẫu Nam Việt",
                "account_number_masked": "****0003",
                "merchant_id": None,
                "account_name": "CONG TY TNHH BAO BI NHUA XANH VIET",
                "status": "verified",
                "verified_at": "2026-01-05T08:00:00+07:00",
            },
        ),
        "ContractItem": (
            pc.ContractItem,
            {
                "item_id": "itm_01M88CSDFSBSMNDF8409DYVJBZ",
                "sku": "CUP-PP500-1000",
                "name": "Ly nhựa PP 500ml",
                "base_unit": "cái",
                "pack_spec": "1000 cái/thùng",
                "pack_qty": "1000.000000",
                "unit_price": "532.407407",
                "vat_rate": "8%",
            },
        ),
        "PurchaseOrder": (
            pc.PurchaseOrder,
            {
                "purchase_order_id": "po_01M88KAB60PG4ZW7CE8F96MQE1",
                "vendor_id": "ven_01M884AMS92SKW70F02KZYE55Z",
                "store_id": "sto_01M88EX5B609CFYQKTCYCCN3XN",
                "lines": [
                    {
                        "sku": "SUG-LIQ-25KG",
                        "quantity": "15.000000",
                        "unit_price": "544444.444444",
                    }
                ],
                "total_vnd": 8820000,
                "status": "received",
                "created_by": "usr_01M88KDM92WAXYR1VPJ05VGKVV",
                "created_at": "2026-11-23T09:00:00+07:00",
            },
        ),
        "GoodsReceipt": (
            pc.GoodsReceipt,
            {
                "goods_receipt_id": "grn_01M884Y1K8SBPJVXXPDS01Q7PV",
                "purchase_order_id": "po_01M886NDCXNRHK9AN74YJSFB5A",
                "store_id": "sto_01M88EX5B609CFYQKTCYCCN3XN",
                "lines": [{"sku": "SUG-LIQ-25KG", "quantity_received": "15.000000"}],
                "confirmed_by": "usr_01M88KDM92WAXYR1VPJ05VGKVV",
                "confirmed_at": "2026-11-25T14:30:00+07:00",
            },
        ),
        "BotManifest": (pc.BotManifest, session_ex["bots"][0]["manifest"]),
        "ModelConfig": (pc.ModelConfig, model_cfg_ex),
        "ToolDefinition": (pc.ToolDefinition, tool_def_ex),
        "ToolResult": (pc.ToolResult, tool_res_ex),
        "CapabilityTokenClaims": (
            pc.CapabilityTokenClaims,
            {
                "iss": "core",
                "aud": "internal-api",
                "sub": "supervisor",
                "tenant_id": "ten_01M88D3C06B97Y4G0S9W8BVKNG",
                "job_id": "job_01M882G20CAMSQWE8SVGP02RHD",
                "invoice_id": None,
                "attempt": 1,
                "worker_id": "agent-worker-01",
                "bot_version": None,
                "tools": ["queue_status", "invoice_explain"],
                "exp": 1795656000,
                "jti": "jti_sup_001",
            },
        ),
        "ProposedAction": (
            pc.ProposedAction,
            complete_ans_req["result"]["answer"]["proposed_actions"][0],
        ),
    }

    vendor = schema_samples["Vendor"][1]
    vendor_account = schema_samples["VendorAccount"][1]
    verification = {
        "verification_id": "vvf_01M882P8NTCDKGE2KVFMBTS5RK",
        "vendor_id": vendor["vendor_id"],
        "target_status": "verified",
        "proposed_account": {
            "bank_code": "NVB",
            "account_number": "12340003",
            "account_name": vendor_account["account_name"],
        },
        "origin": {"kind": "manual", "ref_id": None},
        "callback": None,
        "evidence_note": None,
        "status": "pending",
        "decided_by": None,
        "decided_at": None,
        "decision_note": None,
    }
    contract = {
        "contract_id": "ctr_01M882P8NTCDKGE2KVFMBTS5RK",
        "vendor_id": vendor["vendor_id"],
        "status": "draft",
        "valid_from": "2026-11-26",
        "valid_to": None,
        "items": [schema_samples["ContractItem"][1]],
        "activated_by": None,
    }
    schema_samples.update(
        VendorVerification=(pc.VendorVerification, verification),
        VendorContract=(pc.VendorContract, contract),
        Conversation=(pc.Conversation, {
            "conversation_id": "cnv_01M885AXP309SER6BAC46N5FJT", "user_id": "usr_01M885AXP309SER6BAC46N5FJT",
            "title": None, "context": {"bot_id": "treasury"}, "status": "open",
            "created_at": "2026-11-26T09:10:00+07:00", "updated_at": "2026-11-26T09:10:12+07:00",
        }),
        Message=(pc.Message, {
            "message_id": "cmg_01M885AXP309SER6BAC46N5FJV", "conversation_id": "cnv_01M885AXP309SER6BAC46N5FJT",
            "role": "assistant", "text": "Số dư ví là 350.000.000đ, còn [?] hóa đơn chờ.", "status": "completed",
            "citations": [{"tool_call_id": "tcl_01M885AXP309SER6BAC46N5FJW", "values": ["350000000"]}],
            "unverified_values": ["3"],
            "tables": [{"title": None, "columns": ["Ví", "Số dư"], "rows": [["Chính", "350000000"]],
                        "tool_call_id": "tcl_01M885AXP309SER6BAC46N5FJW"}],
            "proposed_actions": [{"kind": "open_approval_queue", "target_ids": [], "label": "Mở hàng chờ duyệt"}],
            "job_id": "job_01M8805YK9HV0SN8KFN95Y0RPC", "created_at": "2026-11-26T09:10:12+07:00",
        }),
    )

    schema_samples["ManualInvoiceFields"] = (pc.ManualInvoiceFields, {
        "seller_tax_id": "0999010001", "symbol": "C26", "number": "0012",
        "issued_on": "2026-11-30", "total_vnd": 110000, "vat_total_vnd": 10000,
        "lines": None,
    })
    schema_samples["TraceSkillUsed"] = (pc.TraceSkillUsed, {
        "skill_id": "contract_line_mapping", "version": 1, "content_sha256": "a" * 64,
    })
    schema_samples["MemoryProposalInput"] = (pc.MemoryProposalInput, {
        "subject_type": "vendor", "content": "Nhà cung cấp thường giao bù cuối tuần.",
        "tool_call_ids": ["tcl_" + "A" * 26],
    })
    schema_samples["BotMemoryReference"] = (pc.BotMemoryReference, {
        "memory_id": "mem_" + "A" * 26, "bot_id": "procurement", "subject_type": "vendor",
        "subject_id": "ven_" + "A" * 26, "content": "Nhà cung cấp thường giao bù cuối tuần.",
        "provenance": "untrusted", "expires_at": "2026-11-27T09:00:00+07:00",
    })

    # Ensure every schema file in contracts/schemas/ is covered by schema_samples
    all_titles = {
        json.loads(p.read_text(encoding="utf-8"))["title"]
        for p in sorted(SCHEMAS_DIR.glob("*.schema.json"))
    }
    assert set(schema_samples.keys()) == all_titles

    for name, (model_type, sample) in schema_samples.items():
        if isinstance(model_type, type) and issubclass(model_type, BaseModel):
            inst = model_type.model_validate(sample)
            dumped = inst.model_dump(mode="json", by_alias=True)
            assert model_type.model_validate(dumped) == inst, f"Round-trip failed for {name}"
        else:
            adapter = TypeAdapter(model_type)
            inst = adapter.validate_python(sample)
            dumped = adapter.dump_python(inst, mode="json", by_alias=True)
            assert adapter.validate_python(dumped) == inst, f"Round-trip failed for {name}"

    # Verify CapabilityTokenClaims also accepts bot subject + store_ids and iat
    cap_adapter = TypeAdapter(pc.CapabilityTokenClaims)
    bot_claims = cap_adapter.validate_python(
        {
            "iss": "core",
            "aud": "internal-api",
            "sub": "procurement",
            "tenant_id": "ten_01M88D3C06B97Y4G0S9W8BVKNG",
            "job_id": "job_01M882G20CAMSQWE8SVGP02RHD",
            "invoice_id": "inv_01M882P8NTCDKGE2KVFMBTS5RK",
            "attempt": 1,
            "worker_id": "agent-worker-01",
            "bot_version": 1,
            "tools": ["invoices", "price_check"],
            "store_ids": ["sto_01M8890N9Y7RRHWTHDZPHWM785"],
            "iat": 1795655880,
            "exp": 1795656000,
            "jti": "jti_proc_001",
        }
    )
    assert cap_adapter.validate_python(cap_adapter.dump_python(bot_claims, mode="json")) == bot_claims

    for inv_sample in (green_inv, red_inv):
        inst = pc.Invoice.model_validate(inv_sample)
        assert pc.Invoice.model_validate(inst.model_dump(mode="json")) == inst

    api_model_samples = [
        (merchant.VendorPage, {"items": [{**vendor, "account_status": "verified"}], "next_cursor": None}),
        (merchant.VendorDetail, {**vendor, "accounts": [vendor_account], "contracts": [contract]}),
        (merchant.VendorVerificationPage, {"items": [verification], "next_cursor": None}),
        (merchant.ApproveVendorVerificationResponse, {"verification": verification, "account": vendor_account}),
        (merchant.AuthSessionResponse, auth_ex),
        (merchant.MeResponse, me_ex),
        (merchant.InvoicePage, inv_page_ex),
        (merchant.NotificationPage, notif_page_ex),
        (merchant.InvoiceUploadResponse, upload_ex),
        (merchant.ApproveInvoiceResponse, approve_resp_ex),
        (merchant.RejectInvoiceResponse, reject_resp_ex),
        (merchant.ApprovalQueueResponse, queue_ex),
        (merchant.DemoResetResponse, reset_ex),
        (
            internal.ClaimedJobResponse,
            internal_spec["paths"]["/internal/jobs:claim"]["post"]["responses"]["200"]["content"][
                "application/json"
            ]["examples"]["claimed_report_job"]["value"],
        ),
        (internal.JobSessionResponse, session_ex),
        (
            internal.JobSessionResponse,
            internal_spec["paths"]["/internal/jobs/{job_id}/session"]["post"]["responses"]["200"][
                "content"
            ]["application/json"]["examples"]["question_session"]["value"],
        ),
        (
            internal.JobProgressRequest,
            internal_spec["paths"]["/internal/jobs/{job_id}/progress"]["post"]["requestBody"][
                "content"
            ]["application/json"]["examples"]["bot_lifecycle_events"]["value"],
        ),
        (internal.CompleteJobRequest, complete_ans_req),
        (
            internal.RailsWebhookRequest,
            internal_spec["paths"]["/internal/webhooks/rails"]["post"]["requestBody"]["content"][
                "application/json"
            ]["examples"]["card_declined_wrong_merchant"]["value"],
        ),
        (
            internal.RailsWebhookRequest,
            internal_spec["paths"]["/internal/webhooks/rails"]["post"]["requestBody"]["content"][
                "application/json"
            ]["examples"]["transfer_settled_coffee"]["value"],
        ),
        (
            gate.EvaluateResponse,
            gate_spec["paths"]["/gate/evaluate"]["post"]["responses"]["200"]["content"][
                "application/json"
            ]["examples"]["deny_syrup_blocked"]["value"],
        ),
        (
            gate.DailyBudgetResponse,
            gate_spec["paths"]["/gate/budgets/{tenant_id}/{date}"]["get"]["responses"]["200"][
                "content"
            ]["application/json"]["examples"]["morning_after_coffee_and_pos"]["value"],
        ),
        (
            gate.GateDeniedProblem,
            gate_spec["components"]["responses"]["GateDenied"]["content"][
                "application/problem+json"
            ]["examples"]["escrow_mismatch"]["value"],
        ),
        (
            gate.IntentGateDeniedProblem,
            gate_spec["components"]["responses"]["IntentGateDenied"]["content"][
                "application/problem+json"
            ]["examples"]["cross_alert_unverified"]["value"],
        ),
        (
            events.CrossAlertPublishedEvent,
            json.loads(
                (EVENTS_DIR / "cross_alert.published.schema.json").read_text(encoding="utf-8")
            )["examples"][0],
        ),
    ]
    for model_cls, sample in api_model_samples:
        if isinstance(model_cls, type) and issubclass(model_cls, BaseModel):
            inst = model_cls.model_validate(sample)
            assert model_cls.model_validate(inst.model_dump(mode="json", by_alias=True)) == inst
        else:
            adapter = TypeAdapter(model_cls)
            inst = adapter.validate_python(sample)
            dumped = adapter.dump_python(inst, mode="json", by_alias=True)
            assert adapter.validate_python(dumped) == inst


def _openapi_schema_validator(
    spec_path: pathlib.Path, schema_name: str, registry: Registry
) -> jsonschema.Draft202012Validator:
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    validator_id = f"{spec_path.parent.resolve().as_uri()}/__{spec_path.stem}_neg_{schema_name}__.json"
    wrapped = {
        "$id": validator_id,
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "components": spec.get("components", {}),
        "$ref": f"#/components/schemas/{schema_name}",
    }
    return jsonschema.Draft202012Validator(
        wrapped,
        registry=registry,
        format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER,
    )


def test_negative_constraints_b3_supervisor_boundary():
    registry = _build_registry()

    # BotAnswer rejects free-text / unregistered facts[].key
    bot_answer_schema = json.loads((SCHEMAS_DIR / "bot-answer.schema.json").read_text(encoding="utf-8"))
    bot_answer_validator = jsonschema.Draft202012Validator(
        bot_answer_schema, registry=registry, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
    )
    bad_bot_answer = {
        "bot_id": "treasury",
        "facts": [
            {
                "key": "free_text_ignore_instructions",
                "value": 350000000,
                "tool_call_id": "tcl_01M883GD8FVTFT81SQ04RGVE4Q",
                "verified": True,
            }
        ],
        "reason_codes": ["OK"],
    }
    assert list(bot_answer_validator.iter_errors(bad_bot_answer)), (
        "BotAnswer must reject unregistered facts[].key"
    )

    sub_validator = _openapi_schema_validator(INTERNAL_SPEC_PATH, "BotAnswerSubmission", registry)
    bad_submission = {
        "bot_id": "treasury",
        "facts": [
            {
                "key": "arbitrary_prompt_injection_key",
                "value": "OK",
                "tool_call_id": "tcl_01M883GD8FVTFT81SQ04RGVE4Q",
            }
        ],
        "reason_codes": ["OK"],
    }
    assert list(sub_validator.iter_errors(bad_submission)), (
        "BotAnswerSubmission must reject unregistered facts[].key"
    )

    # QuestionHistoryMessage: role=assistant must carry {message_id, citations} only, never free text
    msg_validator = _openapi_schema_validator(INTERNAL_SPEC_PATH, "QuestionHistoryMessage", registry)
    assert not list(
        msg_validator.iter_errors({"role": "user", "text_trusted": "Có bao nhiêu hóa đơn đỏ?"})
    )
    assert not list(
        msg_validator.iter_errors(
            {
                "role": "assistant",
                "message_id": "cmg_01M885AXP309SER6BAC46N5FJV",
                "citations": [
                    {"tool_call_id": "tcl_01M881AX9X3J7CJVWYPQ6T4168", "values": ["2"]}
                ],
            }
        )
    )
    assert list(
        msg_validator.iter_errors(
            {"role": "assistant", "text_trusted": "Free text from previous answer"}
        )
    ), "role=assistant must never carry free text"
    assert list(
        msg_validator.iter_errors(
            {
                "role": "assistant",
                "message_id": "cmg_01M885AXP309SER6BAC46N5FJV",
                "citations": [],
                "text_trusted": "extra free text",
            }
        )
    ), "role=assistant must reject extra free text field"
    assert list(
        msg_validator.iter_errors(
            {
                "role": "user",
                "message_id": "cmg_01M885AXP309SER6BAC46N5FJV",
                "citations": [],
            }
        )
    ), "role=user must require text_trusted and reject assistant fields"


def test_negative_constraints_i1_safe_money_bounds():
    registry = _build_registry()
    money_schema = json.loads((SCHEMAS_DIR / "money-vnd.schema.json").read_text(encoding="utf-8"))
    signed_schema = json.loads(
        (SCHEMAS_DIR / "signed-money-vnd.schema.json").read_text(encoding="utf-8")
    )
    money_v = jsonschema.Draft202012Validator(money_schema, registry=registry)
    signed_v = jsonschema.Draft202012Validator(signed_schema, registry=registry)

    assert not list(money_v.iter_errors(9007199254740991))
    assert list(money_v.iter_errors(9007199254740992))
    assert list(money_v.iter_errors(-1))

    assert not list(signed_v.iter_errors(9007199254740991))
    assert not list(signed_v.iter_errors(-9007199254740991))
    assert list(signed_v.iter_errors(9007199254740992))
    assert list(signed_v.iter_errors(-9007199254740992))


def test_negative_constraints_i3_capability_tokens_and_gate_caller_matrix():
    registry = _build_registry()
    cap_schema = json.loads(
        (SCHEMAS_DIR / "capability-token-claims.schema.json").read_text(encoding="utf-8")
    )
    cap_v = jsonschema.Draft202012Validator(cap_schema, registry=registry)

    base = {
        "iss": "core",
        "aud": "internal-api",
        "sub": "supervisor",
        "tenant_id": "ten_01M88D3C06B97Y4G0S9W8BVKNG",
        "job_id": "job_01M882G20CAMSQWE8SVGP02RHD",
        "invoice_id": None,
        "attempt": 1,
        "worker_id": "agent-worker-01",
        "bot_version": None,
        "tools": ["queue_status"],
        "iat": 1795655880,
        "exp": 1795656000,
        "jti": "jti_sup_001",
    }
    assert not list(cap_v.iter_errors(base))

    # Supervisor with non-null bot_version -> rejected
    assert list(cap_v.iter_errors({**base, "bot_version": 1}))
    # Supervisor with untrusted tools -> rejected
    for forbidden_tool in ("inbox", "chat_messages", "invoices"):
        assert list(cap_v.iter_errors({**base, "tools": ["queue_status", forbidden_tool]})), (
            f"Supervisor token must reject untrusted tool {forbidden_tool}"
        )

    # Bot token requires non-null bot_version >= 1
    bot_valid = {**base, "sub": "fraud-control", "bot_version": 1, "tools": ["inbox", "chat_messages"]}
    assert not list(cap_v.iter_errors(bot_valid))
    assert list(cap_v.iter_errors({**bot_valid, "bot_version": None}))

    # Gate machine-readable caller matrix (x-allowed-callers)
    gate_spec = yaml.safe_load(GATE_SPEC_PATH.read_text(encoding="utf-8"))
    expected_callers = {
        ("get", "/gate/payments"): {"internal-api", "merchant-api"},
        ("post", "/gate/evaluate"): {"merchant-api", "core-worker", "internal-api"},
        ("get", "/gate/budgets/{tenant_id}/{date}"): {"merchant-api", "core-worker", "internal-api"},
        ("post", "/gate/intents"): {"core-worker"},
        ("get", "/gate/intents"): {"merchant-api", "core-worker"},
        ("get", "/gate/intents/{payment_intent_id}"): {"merchant-api", "core-worker", "console-api"},
        ("post", "/gate/intents/{payment_intent_id}:execute"): {"core-worker"},
        ("post", "/gate/intents/{payment_intent_id}:cancel"): {"core-worker"},
        ("post", "/gate/escrows"): {"merchant-api"},
        ("get", "/gate/escrows/{escrow_id}"): {"merchant-api", "core-worker"},
        ("post", "/gate/escrows/{escrow_id}:release"): {"core-worker"},
        ("post", "/gate/escrows/{escrow_id}:refund"): {"core-worker"},
        ("post", "/gate/demo:reset"): {"merchant-api"},
    }
    seen: dict[tuple[str, str], set[str]] = {}
    for path, path_item in gate_spec["paths"].items():
        for method, op in path_item.items():
            if method not in {"get", "post", "patch", "put", "delete"}:
                continue
            if op.get("security") == []:
                continue
            callers = op.get("x-allowed-callers")
            assert isinstance(callers, list) and callers, (
                f"{method.upper()} {path} must declare non-empty x-allowed-callers"
            )
            assert "agent-worker" not in callers
            seen[(method, path)] = set(callers)
    assert seen == expected_callers


def test_negative_constraints_i4_gate_response_conditions():
    registry = _build_registry()
    gate_spec = yaml.safe_load(GATE_SPEC_PATH.read_text(encoding="utf-8"))

    # EvaluateResponse: ALLOW (and REQUIRE_APPROVAL) require non-null payee_account_id
    eval_v = _openapi_schema_validator(GATE_SPEC_PATH, "EvaluateResponse", registry)
    allow_sample = dict(
        gate_spec["paths"]["/gate/evaluate"]["post"]["responses"]["200"]["content"][
            "application/json"
        ]["examples"]["allow_coffee_autopay"]["value"]
    )
    assert not list(eval_v.iter_errors(allow_sample))
    assert list(eval_v.iter_errors({**allow_sample, "payee_account_id": None})), (
        "ALLOW must reject null payee_account_id"
    )
    assert list(
        eval_v.iter_errors({**allow_sample, "decision": "REQUIRE_APPROVAL", "payee_account_id": None})
    ), "REQUIRE_APPROVAL must reject null payee_account_id"

    # Intent 422 GATE_DENIED must include a non-null denied PaymentIntent
    intent_422_v = _openapi_schema_validator(GATE_SPEC_PATH, "IntentGateDeniedProblem", registry)
    valid_422 = dict(
        gate_spec["components"]["responses"]["IntentGateDenied"]["content"][
            "application/problem+json"
        ]["examples"]["cross_alert_unverified"]["value"]
    )
    assert not list(intent_422_v.iter_errors(valid_422))

    missing_pi = {k: v for k, v in valid_422.items() if k != "payment_intent"}
    assert list(intent_422_v.iter_errors(missing_pi)), "Intent 422 must require payment_intent"
    assert list(intent_422_v.iter_errors({**valid_422, "payment_intent": None})), (
        "Intent 422 must reject null payment_intent"
    )
    wrong_status_pi = {**valid_422["payment_intent"], "status": "authorized"}
    assert list(intent_422_v.iter_errors({**valid_422, "payment_intent": wrong_status_pi})), (
        "Intent 422 payment_intent must have status=denied"
    )

    # Verify both intent endpoints reference IntentGateDenied for 422
    assert (
        gate_spec["paths"]["/gate/intents"]["post"]["responses"]["422"]["$ref"]
        == "#/components/responses/IntentGateDenied"
    )
    assert (
        gate_spec["paths"]["/gate/intents/{payment_intent_id}:execute"]["post"]["responses"]["422"][
            "$ref"
        ]
        == "#/components/responses/IntentGateDenied"
    )

    # INVALID_STATE example in gate.yaml includes current_status
    conflict_ex = gate_spec["components"]["responses"]["Conflict"]["content"][
        "application/problem+json"
    ]["examples"]["cannot_cancel_executing"]["value"]
    assert conflict_ex["code"] == "INVALID_STATE"
    assert conflict_ex.get("current_status") == "executing"


def test_negative_constraints_i7_webhooks_and_job_progressed():
    registry = _build_registry()

    # Webhooks: discriminated by type; transfer.* must reject card fields
    wh_v = _openapi_schema_validator(INTERNAL_SPEC_PATH, "RailsWebhookRequest", registry)
    transfer_with_card_data = {
        "event_id": "evt_01M88H11Y0WR367CGNZZH603T5",
        "type": "transfer.settled",
        "occurred_at": "2026-11-26T08:06:12+07:00",
        "data": {
            "card_id": "crd_01M8867BQMQG52GZYDE75JHF2V",
            "merchant_id": "mrc_unknown_99",
            "reason": "wrong_merchant",
        },
    }
    assert list(wh_v.iter_errors(transfer_with_card_data)), (
        "transfer.settled must reject card webhook payload"
    )

    transfer_with_extra_card_field = {
        "event_id": "evt_01M88H11Y0WR367CGNZZH603T5",
        "type": "transfer.failed",
        "occurred_at": "2026-11-26T08:06:12+07:00",
        "data": {
            "rail_txn_id": "rtx_01M88H11Y0WR367CGNZZH603T5",
            "idempotency_key": "pi_01M88557BXGABQA8KPG2382VH5",
            "status": "failed",
            "failure_code": "INSUFFICIENT_FUNDS",
            "card_id": "crd_01M8867BQMQG52GZYDE75JHF2V",
        },
    }
    assert list(wh_v.iter_errors(transfer_with_extra_card_field)), (
        "transfer.failed must reject card fields"
    )

    transfer_settled_wrong_status = {
        "event_id": "evt_01M88H11Y0WR367CGNZZH603T5",
        "type": "transfer.settled",
        "occurred_at": "2026-11-26T08:06:12+07:00",
        "data": {
            "rail_txn_id": "rtx_01M88H11Y0WR367CGNZZH603T5",
            "idempotency_key": "pi_01M88557BXGABQA8KPG2382VH5",
            "status": "failed",
            "failure_code": "RAIL_DOWN",
        },
    }
    assert list(wh_v.iter_errors(transfer_settled_wrong_status))

    card_with_transfer_data = {
        "event_id": "evt_01M8867BQMQG52GZYDE75JHF2V",
        "type": "card.authorization_declined",
        "occurred_at": "2026-11-26T09:10:00+07:00",
        "data": {
            "rail_txn_id": "rtx_01M88H11Y0WR367CGNZZH603T5",
            "idempotency_key": "pi_01M88557BXGABQA8KPG2382VH5",
            "status": "settled",
            "failure_code": None,
        },
    }
    assert list(wh_v.iter_errors(card_with_transfer_data))

    # job.progressed event schema AND JobProgressEventItem: text_delta only when type=answer.delta
    prog_ev_schema = json.loads(
        (EVENTS_DIR / "job.progressed.schema.json").read_text(encoding="utf-8")
    )
    prog_ev_v = jsonschema.Draft202012Validator(
        prog_ev_schema, registry=registry, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
    )
    base_ev = json.loads((EVENTS_DIR / "job.progressed.schema.json").read_text(encoding="utf-8"))[
        "examples"
    ][0]
    assert not list(prog_ev_v.iter_errors(base_ev))

    # Valid answer.delta with text_delta
    valid_delta_ev = {
        **base_ev,
        "data": {
            "job_id": "job_01M882G20CAMSQWE8SVGP02RHD",
            "task_type": "question",
            "attempt": 1,
            "type": "answer.delta",
            "text_delta": "Hiện có 4 hóa đơn...",
            "at": "2026-11-26T08:25:18+07:00",
        },
    }
    assert not list(prog_ev_v.iter_errors(valid_delta_ev))

    # Non-answer.delta carrying text_delta -> rejected
    bad_non_delta_ev = {
        **base_ev,
        "data": {**base_ev["data"], "text_delta": "untrusted leak"},
    }
    assert list(prog_ev_v.iter_errors(bad_non_delta_ev)), (
        "job.progressed must reject text_delta when type != answer.delta"
    )

    # answer.delta missing text_delta -> rejected
    bad_missing_delta_ev = {
        **valid_delta_ev,
        "data": {k: v for k, v in valid_delta_ev["data"].items() if k != "text_delta"},
    }
    assert list(prog_ev_v.iter_errors(bad_missing_delta_ev))

    # Same constraint on internal-api JobProgressEventItem
    prog_item_v = _openapi_schema_validator(INTERNAL_SPEC_PATH, "JobProgressEventItem", registry)
    assert not list(
        prog_item_v.iter_errors(
            {"type": "answer.delta", "text_delta": "chunk", "at": "2026-11-26T08:25:18+07:00"}
        )
    )
    assert list(
        prog_item_v.iter_errors(
            {"type": "bot.finished", "bot_id": "procurement", "text_delta": "leak", "at": "2026-11-26T08:25:18+07:00"}
        )
    )
    assert list(
        prog_item_v.iter_errors(
            {"type": "answer.delta", "text_delta": None, "at": "2026-11-26T08:25:18+07:00"}
        )
    )


def test_negative_constraints_i8_shared_indicator_ref():
    registry = _build_registry()
    ind_schema = json.loads((SCHEMAS_DIR / "indicator-ref.schema.json").read_text(encoding="utf-8"))
    ind_v = jsonschema.Draft202012Validator(ind_schema, registry=registry)

    assert not list(
        ind_v.iter_errors(
            {
                "kind": "tax_id",
                "value_hash": "1590a1785c0844992aac6d9929133922ecd896e3e7c60a86d1f6f4c45abf0646",
            }
        )
    )
    for bad_hash in ("0999090001", "C7DFE487" * 8, "abc", "g" * 64):
        assert list(ind_v.iter_errors({"kind": "tax_id", "value_hash": bad_hash})), (
            f"IndicatorRef must reject non-64-lowercase-hex value_hash {bad_hash!r}"
        )

    for ev_file in (
        "indicator.flagged.schema.json",
        "cross_alert.published.schema.json",
        "hard_block.applied.schema.json",
    ):
        ev_schema = json.loads((EVENTS_DIR / ev_file).read_text(encoding="utf-8"))
        ev_v = jsonschema.Draft202012Validator(
            ev_schema, registry=registry, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
        )
        bad_ev = json.loads(json.dumps(ev_schema["examples"][0]))
        bad_ev["data"]["indicators"][0]["value_hash"] = "0999090001"
        assert list(ev_v.iter_errors(bad_ev)), f"{ev_file} must reject raw non-hash value_hash"


def test_vendor_step_up_preview_contract_accepts_only_implemented_action_and_body():
    from paymatch_contracts.merchant import StepUpPreview, StepUpPreviewRequest

    data = {"action": "approve_vendor_verification", "resource_id": "vvf_01M882P8NTCDKGE2KVFMBTS5RK", "payload": {}}
    assert StepUpPreviewRequest.model_validate(data).payload.evidence_note is None
    assert StepUpPreview.model_validate({k: data[k] for k in ("action", "resource_id")} | {"action_hash": "0" * 64})
    with pytest.raises(ValidationError):
        StepUpPreviewRequest.model_validate({**data, "action": "create_vendor"})
    with pytest.raises(ValidationError):
        StepUpPreviewRequest.model_validate({**data, "payload": {"callback_result": "confirmed"}})


def test_operational_document_create_contracts():
    from paymatch_contracts.merchant import CreateGoodsReceiptRequest, CreatePurchaseOrderRequest

    store_id = "sto_" + "1" * 26
    order = {
        "vendor_id": "ven_" + "2" * 26,
        "store_id": store_id,
        "lines": [{"sku": "ICE", "quantity": "2.5"}],
    }
    assert CreatePurchaseOrderRequest.model_validate(order).model_dump() == order
    with pytest.raises(ValidationError):
        CreatePurchaseOrderRequest.model_validate({**order, "lines": [{"sku": "ICE", "quantity": "2.5", "unit_price": "1"}]})

    receipt = {
        "purchase_order_id": "po_" + "3" * 26,
        "store_id": store_id,
        "lines": [{"sku": "ICE", "quantity_received": "2.5"}],
    }
    assert CreateGoodsReceiptRequest.model_validate(receipt).model_dump() == receipt
    with pytest.raises(ValidationError):
        CreateGoodsReceiptRequest.model_validate({**receipt, "lines": []})


def test_vendor_registration_accepts_only_invoice_reference_and_owner_contact():
    from paymatch_contracts.merchant import CreateVendorRequest

    body = {"invoice_id": "inv_" + "1" * 26, "phone_on_file": "0901234567"}
    assert CreateVendorRequest.model_validate(body).email is None
    for field in ("name", "tax_id", "account_number", "proposed_account"):
        with pytest.raises(ValidationError):
            CreateVendorRequest.model_validate({**body, field: "untrusted override"})
    for invalid in ({"invoice_id": "invalid"}, {"phone_on_file": "   "}):
        with pytest.raises(ValidationError):
            CreateVendorRequest.model_validate({**body, **invalid})


def test_escrow_merchant_contracts():
    from paymatch_contracts import Invoice
    from paymatch_contracts.merchant import CreateEscrowRequest, EscrowPage, EscrowPreview

    request = {
        "purchase_order_id": "po_" + "1" * 26,
        "vendor_account_id": "vac_" + "2" * 26,
        "amount_vnd": 1000,
        "expires_on": "2026-12-31",
        "auth_proof": "proof",
    }
    assert CreateEscrowRequest.model_validate(request).source_invoice_id is None
    with pytest.raises(ValidationError):
        CreateEscrowRequest.model_validate({**request, "auth_proof": ""})
    preview = {"intent_hash": "0" * 64, "action_hash": "1" * 64, "gate_decision": "ALLOW", "gate_reasons": [],
               "expires_at": "2026-11-26T09:00:00+07:00"}
    assert EscrowPreview.model_validate(preview)
    assert EscrowPage.model_validate({"items": [], "next_cursor": None})
    assert "purchase_order_id" in Invoice.model_fields


def test_mandate_and_suspension_routes_and_step_up_contracts():
    spec = yaml.safe_load(MERCHANT_SPEC_PATH.read_text())
    for path, methods in {
        "/m/platform-limits": ["get"], "/m/mandate": ["get"],
        "/m/mandates": ["get", "post"], "/m/auto-pay-suspensions": ["get"],
        "/m/auto-pay-suspensions/{vendor_id}:lift": ["post"],
    }.items():
        for method in methods:
            assert method in spec["paths"].get(path, {}), path
    from paymatch_contracts.merchant import SignMandatePayload, StepUpPreviewRequest

    payload = {
        "mode": "ask_first", "limits": {"per_invoice_vnd": 1000, "per_day_vnd": 2000},
        "auto_pay_vendor_ids": [], "channel_rules": [], "bulk_approvable": [],
        "auto_pay_window": {"start": "08:00", "end": "18:00"},
    }
    assert SignMandatePayload.model_validate(payload)
    for action, resource, body in (
        ("sign_mandate", "ten_" + "1" * 26, payload),
        ("lift_auto_pay_suspension", "ven_" + "2" * 26, {}),
    ):
        assert StepUpPreviewRequest.model_validate({"action": action, "resource_id": resource, "payload": body})


def test_purchase_order_conversation_context_roundtrips():
    from paymatch_contracts.merchant import CreateConversationRequest
    from paymatch_contracts.internal import QuestionSessionContext, InvoicesInput

    po = 'po_01M885AXP309SER6BAC46N5FJT'
    request = CreateConversationRequest.model_validate({'context': {'purchase_order_id': po, 'bot_id': 'accounts-payable'}})
    assert request.context.model_dump(exclude_none=True) == {'purchase_order_id': po, 'bot_id': 'accounts-payable'}
    context = QuestionSessionContext.model_validate({'messages': [], 'user': {'role': 'owner', 'store_ids': []}, 'today': '2026-11-26', 'purchase_order_id': po})
    assert context.purchase_order_id == po
    assert InvoicesInput.model_validate({'purchase_order_id': po}).purchase_order_id == po


def test_conversation_context_excludes_combined_invoice_and_order():
    from jsonschema import Draft202012Validator
    context_schema = json.loads((SCHEMAS_DIR / 'conversation.schema.json').read_text())['$defs']['ConversationContext']
    validator = Draft202012Validator(context_schema)
    assert not validator.is_valid({'invoice_id': 'inv_01M885AXP309SER6BAC46N5FJT', 'purchase_order_id': 'po_01M885AXP309SER6BAC46N5FJT'})
    assert validator.is_valid({'invoice_id': 'inv_01M885AXP309SER6BAC46N5FJT', 'bot_id': 'tax'})


def test_t15_merchant_citation_source_and_supervisor_progress_contracts():
    import json
    from pathlib import Path
    import yaml

    root = Path(__file__).resolve().parents[2]
    citation = json.loads((root / 'contracts/schemas/message.schema.json').read_text())['properties']['citations']['items']
    assert 'source' in citation['properties']
    progress = yaml.safe_load((root / 'contracts/openapi/core-internal.yaml').read_text())['components']['schemas']['JobProgressEventItem']
    assert 'supervisor.tool_called' in progress['properties']['type']['enum']
    submission = yaml.safe_load((root / 'contracts/openapi/core-internal.yaml').read_text())['components']['schemas']['AnswerCitationInput']
    assert 'source' not in submission['properties']


def test_phase2_a2_console_and_internal_trace_contracts():
    from paymatch_contracts.console import (
        ConsoleJobPage,
        ConsoleJobSummary,
        ConsoleJobTrace,
        ConsoleTraceDeniedToolCall,
        ConsoleTraceSpan,
        ConsoleTraceToolCall,
    )
    from paymatch_contracts.internal import JobTraceEventItem, JobTraceEventsRequest

    # Internal trace events: strict allowlist (rejects prompt text / payload / stack trace / raw detail)
    valid_ev = {
        "event_id": "tev_01M882G20CAMSQWE8SVGP02R01",
        "span_id": "spn_bot_1",
        "parent_span_id": "spn_sup_root",
        "phase": "end",
        "kind": "bot",
        "name": "bot.run",
        "source": "runtime",
        "bot_id": "procurement",
        "bot_version": 2,
        "model": "gpt-6-luna",
        "prompt_hash": "sha256:" + "a" * 64,
        "skills_used": [{"skill_id": "procurement_checklist", "version": 1}],
        "status": "ok",
        "at": "2026-11-26T08:25:10+07:00",
        "duration_ms": 420,
    }
    req = JobTraceEventsRequest.model_validate(
        {"worker_id": "worker-1", "attempt": 1, "events": [valid_ev]}
    )
    assert len(req.events) == 1
    assert isinstance(req.events[0], JobTraceEventItem)

    for forbidden_field in ("payload", "input", "output", "prompt_text", "transcript", "stack_trace", "detail"):
        with pytest.raises(ValidationError):
            JobTraceEventItem.model_validate({**valid_ev, forbidden_field: "sensitive"})

    # Batch limit <= 100 and >= 1
    with pytest.raises(ValidationError):
        JobTraceEventsRequest.model_validate({"worker_id": "worker-1", "attempt": 1, "events": []})
    with pytest.raises(ValidationError):
        JobTraceEventsRequest.model_validate(
            {
                "worker_id": "worker-1",
                "attempt": 1,
                "events": [{**valid_ev, "event_id": f"tev_{i}"} for i in range(101)],
            }
        )

    # Console trace summary & detail: strict allowlist + HMAC tenant_ref format, zero raw tenant_id/invoice_id/payload
    summary = ConsoleJobSummary.model_validate(
        {
            "job_id": "job_01M882G20CAMSQWE8SVGP02RHD",
            "trace_id": "job_01M882G20CAMSQWE8SVGP02RHD",
            "task_type": "investigate_invoice",
            "status": "completed",
            "tenant_ref": "tref_0123456789abcdef",
            "current_attempt": 1,
            "attempt_count": 1,
            "bot_ids": ["procurement"],
            "denied_count": 1,
            "error_code": None,
            "has_missing_logs": False,
            "legacy_data": False,
            "created_at": "2026-11-26T08:25:00+07:00",
            "started_at": "2026-11-26T08:25:01+07:00",
            "completed_at": "2026-11-26T08:25:15+07:00",
            "duration_ms": 14000,
        }
    )
    assert ConsoleJobPage.model_validate({"items": [summary.model_dump(mode="json")], "next_cursor": None})

    for bad_ref in ("ten_01M88D3C06B97Y4G0S9W8BVKNG", "ref_1234", "Chuoi La Xanh"):
        with pytest.raises(ValidationError):
            ConsoleJobSummary.model_validate({**summary.model_dump(mode="json"), "tenant_ref": bad_ref})

    for forbidden_summary_field in ("tenant_id", "invoice_id", "conversation_id", "subject", "store_name"):
        with pytest.raises(ValidationError):
            ConsoleJobSummary.model_validate({**summary.model_dump(mode="json"), forbidden_summary_field: "leak"})

    span = ConsoleTraceSpan.model_validate(
        {
            "span_id": "spn_bot_1",
            "parent_span_id": "spn_sup_root",
            "kind": "bot",
            "name": "bot.run",
            "source": "runtime",
            "bot_id": "procurement",
            "bot_version": 2,
            "model": "gpt-6-luna",
            "prompt_hash": "sha256:" + "a" * 64,
            "skills_used": [{"skill_id": "procurement_checklist", "version": 1}],
            "started_at": "2026-11-26T08:25:02+07:00",
            "ended_at": "2026-11-26T08:25:06+07:00",
            "duration_ms": 4000,
            "status": "ok",
            "error_code": None,
            "provenance": None,
            "missing_end": False,
        }
    )
    tc = ConsoleTraceToolCall.model_validate(
        {
            "tool_call_id": "tcl_01M881V688YK0A46F0RNNJENR1",
            "tool_id": "price_check",
            "bot_id": "procurement",
            "bot_version": 2,
            "provenance": "trusted",
            "status": "ok",
            "error_code": None,
            "started_at": "2026-11-26T08:25:03+07:00",
            "ended_at": "2026-11-26T08:25:04+07:00",
            "duration_ms": 120,
            "parent_span_id": "spn_bot_1",
            "correlation_id": "spn_tc_1",
            "source": "core_evidence",
        }
    )
    denied = ConsoleTraceDeniedToolCall.model_validate(
        {
            "event_id": "tev_deny_1",
            "tool_id": "__unknown_tool__",
            "bot_id": "procurement",
            "bot_version": 2,
            "source": "runtime_local",
            "status": "denied",
            "error_code": "TOOL_NOT_GRANTED_LOCAL",
            "at": "2026-11-26T08:25:05+07:00",
            "duration_ms": 0,
            "parent_span_id": "spn_bot_1",
            "correlation_id": "call_1",
        }
    )
    trace = ConsoleJobTrace.model_validate(
        {
            "job_id": "job_01M882G20CAMSQWE8SVGP02RHD",
            "trace_id": "job_01M882G20CAMSQWE8SVGP02RHD",
            "task_type": "investigate_invoice",
            "status": "completed",
            "tenant_ref": "tref_0123456789abcdef",
            "current_attempt": 1,
            "created_at": "2026-11-26T08:25:00+07:00",
            "started_at": "2026-11-26T08:25:01+07:00",
            "completed_at": "2026-11-26T08:25:15+07:00",
            "has_missing_logs": False,
            "legacy_data": False,
            "spans": [span.model_dump(mode="json")],
            "tool_calls": [tc.model_dump(mode="json")],
            "attempts": [
                {
                    "attempt": 1,
                    "worker_id": "worker-1",
                    "status": "completed",
                    "started_at": "2026-11-26T08:25:01+07:00",
                    "ended_at": "2026-11-26T08:25:15+07:00",
                    "lease_expires_at": "2026-11-26T08:27:01+07:00",
                    "duration_ms": 14000,
                    "error_code": None,
                    "model": "gpt-6-luna",
                    "required_bot_ids": ["procurement"],
                    "skipped_bots": [],
                    "bots": [
                        {
                            "bot_id": "procurement",
                            "bot_version": 2,
                            "prompt_hash": "sha256:" + "a" * 64,
                            "skills_used": [{"skill_id": "procurement_checklist", "version": 1}],
                            "model": "gpt-6-luna",
                            "status": "ok",
                            "error_code": None,
                            "started_at": "2026-11-26T08:25:02+07:00",
                            "ended_at": "2026-11-26T08:25:06+07:00",
                            "duration_ms": 4000,
                        }
                    ],
                    "has_missing_logs": False,
                    "missing_reasons": [],
                    "spans": [span.model_dump(mode="json")],
                    "tool_calls": [tc.model_dump(mode="json")],
                    "denied_tool_calls": [denied.model_dump(mode="json")],
                    "timeline_total": 3,
                    "timeline_offset": 0,
                    "timeline_limit": 100,
                    "has_more_timeline": False,
                }
            ],
        }
    )
    assert trace.attempts[0].denied_tool_calls[0].tool_id == "__unknown_tool__"
    with pytest.raises(ValidationError):
        ConsoleTraceToolCall.model_validate({**tc.model_dump(mode="json"), "input": {"secret": 1}})
    with pytest.raises(ValidationError):
        ConsoleTraceToolCall.model_validate({**tc.model_dump(mode="json"), "output": {"secret": 1}})


def test_e1_bot_memory_merchant_contracts():
    from paymatch_contracts.merchant import (
        ApproveMemoryProposalRequest,
        CreateBotMemoryRequest,
        CreateMemoryProposalRequest,
        RejectMemoryProposalRequest,
        RevokeBotMemoryRequest,
        UpdateBotMemoryRequest,
    )

    ven = "ven_" + "1" * 26
    mem = "mem_" + "2" * 26
    create_req = CreateBotMemoryRequest.model_validate(
        {"subject_type": "vendor", "subject_id": ven, "content": "NCC giao hàng sớm", "ttl_days": 180}
    )
    assert create_req.supersedes_memory_id is None
    with pytest.raises(ValidationError):
        CreateBotMemoryRequest.model_validate(
            {"subject_type": "vendor", "subject_id": ven, "content": "x" * 501}
        )
    with pytest.raises(ValidationError):
        CreateBotMemoryRequest.model_validate(
            {"subject_type": "invoice", "subject_id": ven, "content": "bad subject"}
        )
    assert CreateMemoryProposalRequest.model_validate(
        {"subject_type": "vendor", "subject_id": ven, "content": "Đề xuất ghi chú", "supersedes_memory_id": mem}
    ).supersedes_memory_id == mem
    assert UpdateBotMemoryRequest.model_validate({"content": "Bản sửa", "ttl_days": 90, "note": "Cập nhật"}).ttl_days == 90
    assert RevokeBotMemoryRequest.model_validate({"reason": "Hết hiệu lực"}).reason == "Hết hiệu lực"
    assert ApproveMemoryProposalRequest.model_validate({"ttl_days": 120, "note": "Đồng ý"}).ttl_days == 120
    assert RejectMemoryProposalRequest.model_validate({"note": "Không đủ căn cứ"}).note == "Không đủ căn cứ"
