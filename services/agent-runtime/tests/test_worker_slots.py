from paymatch_contracts.internal import TaskType

from agent_runtime.__main__ import build_config_from_env, build_workers


def _slots(mode: str, env: dict[str, str]):
    config = build_config_from_env()
    return config, build_workers(api=None, llm=None, config=config, llm_mode=mode, env=env)  # type: ignore[arg-type]


def test_default_slots_add_a_question_only_slot_with_distinct_lease_ids() -> None:
    config, workers = _slots("live", {})
    ids = [w._config.worker_id for w in workers]
    assert len(workers) == 11
    assert len(set(ids)) == 11 and all(i.startswith(f"{config.worker_id}-") for i in ids)
    assert [w._task_types for w in workers[:10]] == [[TaskType.question, TaskType.investigate_invoice, TaskType.report]] * 10
    assert workers[10]._task_types == [TaskType.question]


def test_slot_counts_come_from_env_and_never_drop_to_zero_general_slots() -> None:
    _, workers = _slots("replay", {"AGENT_WORKER_SLOTS": "0", "AGENT_QUESTION_SLOTS": "2"})
    assert [w._task_types for w in workers] == [
        [TaskType.question, TaskType.investigate_invoice, TaskType.report], [TaskType.question], [TaskType.question],
    ]


def test_record_mode_runs_one_slot_because_it_writes_one_cassette() -> None:
    config, workers = _slots("record", {"AGENT_WORKER_SLOTS": "5"})
    assert len(workers) == 1 and workers[0]._config.worker_id == config.worker_id
