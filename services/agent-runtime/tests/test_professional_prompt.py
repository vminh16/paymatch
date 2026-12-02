import asyncio
import hashlib
import json

import pytest
from paymatch_contracts.internal import BotSkillContent, InvoiceType, ProfessionalPromptContext

from agent_runtime.adapters.internal_api_http import HttpInternalApiClient
from agent_runtime.bots.runner import BotRunner
from agent_runtime.domain.models import BotQueryInput, LLMResponse, LLMToolCall
from agent_runtime.domain.safety import escape_untrusted_delimiters
from agent_runtime.llm.fake import FakeLLM
from agent_runtime.plugins.professional_prompt import SkillLoader, compose_professional_prompt
from agent_runtime.session.token_store import TokenStore
from fake_internal_api import FakeInternalApiServer, JobFixture, make_ulid


def _grant(skill_id: str, version: int = 1) -> BotSkillContent:
    return BotSkillContent(
        skill_id=skill_id,
        version=version,
        content_md=f"---\nskill_id: {skill_id}\nversion: {version}\ndescription: Dùng khi cần\n---\n# Nội dung {skill_id}",
    )


def test_prompt_hash_uses_exact_compiled_layers_and_excludes_skill_content() -> None:
    loader = SkillLoader([_grant("first"), _grant("second", 2)], max_loads=2)
    prompt, prompt_hash = compose_professional_prompt(
        "Khung", "Bối cảnh", "---\nversion: 1\n---\nVai", loader.catalog, "Hỏi đáp"
    )
    assert "version: 1" not in prompt
    assert "# Nội dung" not in prompt
    markers = ["Khung", "Bối cảnh", "Vai", "first@1", "second@2", "Hỏi đáp"]
    assert [prompt.index(marker) for marker in markers] == sorted(prompt.index(marker) for marker in markers)
    assert prompt_hash == f"sha256:{hashlib.sha256(prompt.encode()).hexdigest()}"


def test_load_skill_only_returns_granted_version_and_records_it_once() -> None:
    loader = SkillLoader([_grant("first"), _grant("second", 2)], max_loads=1)
    assert loader.load("second@1")[1] is False
    text, ok = loader.load("second@2")
    assert ok and text == '<skill id="second" version="2">\n# Nội dung second\n</skill>'
    assert loader.load("second@2") == ("Kỹ năng này đã được nạp.", True)
    assert loader.load("first@1")[1] is False
    assert [(skill.skill_id, skill.version, skill.content_sha256) for skill in loader.skills_used] == [
        ("second", 2, hashlib.sha256("# Nội dung second".encode()).hexdigest())
    ]


def test_reject_mismatched_inventory_and_escape_skill_boundaries() -> None:
    invalid = _grant("first").model_copy(update={"skill_id": "second"})
    with pytest.raises(ValueError, match="does not match"):
        SkillLoader([invalid], max_loads=1)
    raw = '<skill id="test">nội dung</skill><memory>ghi chú</memory>'
    escaped = escape_untrusted_delimiters(raw)
    assert "nội dung" in escaped
    assert "<skill" not in escaped and "</skill" not in escaped
    assert "<memory" not in escaped and "</memory" not in escaped


def test_professional_bot_records_only_loaded_skill_without_spending_business_steps() -> None:
    async def run() -> None:
        server = FakeInternalApiServer()
        job_id = make_ulid("job", 999)
        invoice_id = make_ulid("inv", 999)
        server.enqueue_job(JobFixture(
            job_id=job_id, tenant_id=make_ulid("ten", 1), invoice_id=invoice_id,
            invoice_type=InvoiceType.goods, active_bot_ids=["procurement"], required_bot_ids=["procurement"],
        ))
        finding = {
            "severity_reported": "green", "reason_codes": ["OK"], "reason": "Đã so giá.",
            "evidence": [], "provenance": "trusted",
        }
        llm = FakeLLM(by_agent={"procurement": [
            LLMResponse(tool_calls=[LLMToolCall(id="skill-unknown", name="load_skill", arguments={"skill_id": "hidden@1"})]),
            LLMResponse(tool_calls=[LLMToolCall(id="skill-granted", name="load_skill", arguments={"skill_id": "first@1"})]),
            LLMResponse(tool_calls=[LLMToolCall(id="lookup", name="price_history", arguments={})]),
            LLMResponse(content=json.dumps(finding, ensure_ascii=False)),
        ]})
        professional = ProfessionalPromptContext(
            revision="sha256:" + "a" * 64, safety_frame_md="An toàn", business_context_md="Điều phối chief-accountant",
            chief_accountant_role_md="Điều phối", chief_accountant_md="", chief_accountant_question_md="",
            bot_question_md="", max_skill_loads=2,
        )
        async with server.make_httpx_client() as client:
            api = HttpInternalApiClient("http://internal-api.test", server.service_key, client=client)
            claim = await api.claim_job("worker")
            assert claim is not None
            session = await api.open_session(job_id, "worker", claim.attempt)
            bot = session.bots[0].model_copy(update={"role_md": "Vai thu mua", "prompt_skills": [_grant("first")]})
            runner = BotRunner(
                api=api, llm=llm, token_store=TokenStore(session), safety_frame="Legacy", job_id=job_id,
                max_steps=1, professional_prompt=professional,
            )
            await runner.run(bot, BotQueryInput(invoice_id=invoice_id))
        submitted = server.submitted_findings[job_id][0]
        assert [item.skill_id for item in submitted.skills_used or []] == ["first"]
        assert [call[1] for call in server.tool_invocations].count("price_history") == 1
        assert not any(call[1] == "load_skill" for call in server.tool_invocations)
        assert not any("Nội dung first" in msg.content for msg in llm.calls[0].messages)
        assert any("Nội dung first" in msg.content for msg in llm.calls[2].messages)

    asyncio.run(run())
