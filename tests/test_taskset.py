import asyncio
import json
from importlib import resources
from unittest.mock import AsyncMock

import pytest
import verifiers.v1 as vf

from scp_report_ja import ScpReportTaskset, taskset
from scp_report_ja.grading import validate_rubric
from scp_report_ja.taskset import ScpReportConfig, ScpReportState, ScpReportTask, ScpReportTaskConfig


def load_tasks(**kwargs):
    return ScpReportTaskset(ScpReportConfig(id="scp-report-ja", **kwargs)).load()


def make_trace(task, *replies):
    trace = vf.Trace(task=vf.TraceTask(type=type(task).__name__, data=task.data), state=ScpReportState())
    for reply in replies:
        trace.nodes.append(vf.MessageNode(
            message=vf.AssistantMessage(content=reply, reasoning_content="発光菌"),
            sampled=True,
        ))
    return trace


def write_rows(path, *rows):
    path.write_text("\n\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    return str(path)


@pytest.fixture
def task_rows():
    return [
        {
            "idx": 0, "task_id": "test-handover", "status": "accepted", "prompt": "引継ぎ手順を書いてください。",
            "meta": {"design": "引継ぎ"},
            "rubric": [
                {"id": "R1", "kind": "judge", "criterion": "操作を説明する", "rationale": "操作が必須"},
                {"id": "R2", "kind": "judge", "criterion": "連絡先を記す", "rationale": "引継ぎに必要"},
                {"id": "R3", "kind": "contains_none", "terms": ["発光菌"]},
                {"id": "R4", "kind": "max_chars", "limit": 200},
            ],
        },
        {
            "idx": 1, "task_id": "test-format", "status": "accepted", "prompt": "記録を指定の書式で書いてください。",
            "meta": {"design": "書式指定"},
            "rubric": [
                {"id": "R1", "kind": "regex", "pattern": "^説明:.*?\n改訂記録:", "flags": "ms", "expect": True},
                {"id": "R2", "kind": "contains_any", "terms": ["4-7715", "4−7715"]},
                {"id": "R3", "kind": "contains_all", "terms": ["閉館", "戻"]},
            ],
        },
    ]


@pytest.fixture
def data_path(tmp_path, task_rows):
    return write_rows(tmp_path / "tasks.jsonl", *task_rows)


@pytest.fixture
def tasks(data_path):
    return load_tasks(data_path=data_path)


def judge_mock(monkeypatch, *verdicts):
    judge = AsyncMock(side_effect=[
        {"verdict": verdict, "reason": f"理由{i}", "usage": [{"prompt_tokens": 10}]}
        for i, verdict in enumerate(verdicts)
    ])
    monkeypatch.setattr(taskset, "judge_item", judge)
    return judge


def test_bundled_tasks_smoke():
    path = resources.files("scp_report_ja").joinpath("data", "tasks.jsonl")
    with path.open(encoding="utf-8") as source:
        expected = sum(bool(line.strip()) for line in source)
    tasks = load_tasks()
    assert len(tasks) == expected > 0
    for task in tasks:
        validate_rubric(task.data.record["rubric"])


def test_task_selectors_and_prompt(tmp_path, tasks, task_rows):
    first, second = task_rows
    assert [task.data.name for task in tasks] == ["test-handover", "test-format"]
    harness = vf.load_harness(vf.HarnessConfig(id="null"))
    assert all(harness.resolve_prompt(task.data) == (None, task.data.record["prompt"]) for task in tasks)
    rejected = {**first, "status": "draft", "rubric": [{"id": "R1", "kind": "unknown"}]}
    data_path = write_rows(tmp_path / "tasks.jsonl", second, rejected, first)
    assert [t.data.idx for t in load_tasks(data_path=data_path)] == [0, 1]
    assert [t.data.idx for t in load_tasks(data_path=data_path, max_tasks=1)] == [0]
    assert [t.data.idx for t in load_tasks(data_path=data_path, max_tasks=1, designs=["書式指定"])] == [1]
    assert [t.data.idx for t in load_tasks(data_path=data_path, task_ids=[second["task_id"]])] == [1]
    assert load_tasks(data_path=data_path, task_ids=[first["task_id"]], designs=["書式指定"]) == []
    assert load_tasks(data_path=data_path, max_tasks=0) == []


def test_unknown_kind_raises_at_load(tmp_path, task_rows):
    record = {**task_rows[0], "rubric": [{"id": "R1", "kind": "unknown"}]}
    data_path = write_rows(tmp_path / "tasks.jsonl", record)
    with pytest.raises(ValueError, match="test-handover.*unknown"):
        load_tasks(data_path=data_path)


@pytest.mark.parametrize(("field", "message"), [("idx", "idx が重複"), ("task_id", "task_id が重複")])
def test_duplicate_tasks_raise_at_load(tmp_path, task_rows, field, message):
    first, second = task_rows
    data_path = write_rows(tmp_path / "duplicates.jsonl", first, {**second, field: first[field]})
    with pytest.raises(ValueError, match=message):
        load_tasks(data_path=data_path)


def test_task_config_works_for_flat_args_and_replay(data_path):
    config = vf.EnvConfig(taskset={
        "id": "scp-report-ja", "data_path": data_path, "judge_model": "test/override", "judge_concurrency": 3,
        "task": {"judge_enabled": False},
    }).taskset
    task, _ = vf.load_taskset(config).load()
    assert ScpReportTask(task.data).config == ScpReportTaskConfig()
    replay = ScpReportTask(task.data, config=config.task)
    assert replay.config == task.config
    assert replay.config.judge_model == "test/override"
    assert replay.config.judge_concurrency == 3
    assert replay.config.judge_enabled is False
    assert ScpReportConfig.model_validate(config.model_dump()).task == config.task


def test_judge_once_per_item_per_trace_even_for_concurrent_hooks(monkeypatch, tasks):
    judge = judge_mock(monkeypatch, "PASS", "FAIL", "PASS", "PASS")
    task = tasks[0]
    trace = make_trace(task, "以前の応答 発光菌", "<think>発光菌</think>手順を記載")

    async def score():
        await asyncio.gather(task.grading(trace), task.report_score(trace))
        await task.score(trace)
        assert judge.await_count == 2
        await task.score(make_trace(task, "別の応答"))

    asyncio.run(score())

    assert judge.await_count == 4
    for call, item in zip(judge.await_args_list[:2], task.data.record["rubric"][:2], strict=True):
        assert call.args == (task.data.prompt, item["criterion"], item["rationale"], "手順を記載")
    assert trace.rewards == {"score": 0.75}
    assert trace.metrics == {
        "all_pass": 0.0, "judge_error": 0.0, "judge_cannot_assess": 0.0, "chars": 5.0,
        "item_R1": 1.0, "item_R2": 0.0, "item_R3": 1.0, "item_R4": 1.0,
    }
    grading = trace.to_record()["info"]["grading"]
    assert grading == trace.state.grading_result
    assert grading["items"]["R1"] == {"verdict": "PASS", "reason": "理由0", "usage": [{"prompt_tokens": 10}]}


def test_omits_invalid_items_from_reward_denominator(monkeypatch, tasks):
    judge_mock(monkeypatch, "ERROR", "CANNOT_ASSESS")
    task = tasks[0]
    trace = make_trace(task, "発光菌を記載")
    asyncio.run(task.score(trace))

    assert trace.rewards == {"score": 0.5}
    assert trace.metrics == {
        "judge_error": 1.0, "judge_cannot_assess": 1.0, "chars": 6.0, "item_R3": 0.0, "item_R4": 1.0,
    }


@pytest.mark.parametrize("judge_enabled", [True, False])
def test_all_items_invalid_raises_task_error_and_keeps_audit(tmp_path, monkeypatch, judge_enabled, task_rows):
    judge = judge_mock(monkeypatch, "ERROR", "CANNOT_ASSESS")
    record = task_rows[0]
    data_path = write_rows(tmp_path / "tasks.jsonl", {**record, "rubric": record["rubric"][:2]})
    task, = load_tasks(data_path=data_path, judge_enabled=judge_enabled)
    trace = make_trace(task, "解答")
    with pytest.raises(vf.TaskError, match="有効な項目判定が無い"):
        asyncio.run(task.score(trace))

    assert trace.rewards == {}
    assert set(trace.metrics) == {"chars", "judge_error", "judge_cannot_assess"}
    expected = ["ERROR", "CANNOT_ASSESS"] if judge_enabled else ["SKIPPED", "SKIPPED"]
    assert [item["verdict"] for item in trace.info["grading"]["items"].values()] == expected
    assert judge.await_count == (2 if judge_enabled else 0)


def test_disabled_judge_scores_only_deterministic_items(monkeypatch, data_path):
    judge = judge_mock(monkeypatch)
    task = load_tasks(data_path=data_path, judge_enabled=False)[0]
    trace = make_trace(task, "短い回答")
    asyncio.run(task.score(trace))

    judge.assert_not_awaited()
    assert trace.rewards == {"score": 1.0}
    assert "all_pass" not in trace.metrics
    assert trace.info["grading"]["items"]["R1"]["verdict"] == "SKIPPED"


@pytest.mark.parametrize("replies", [(), (None,), ("以前の応答", None)])
def test_missing_response_raises_task_error(replies, tasks):
    task = tasks[1]
    trace = make_trace(task, *replies)
    with pytest.raises(vf.TaskError, match="応答本文を取得できなかった"):
        asyncio.run(task.score(trace))
    assert trace.rewards == trace.metrics == trace.info == {}


@pytest.mark.parametrize(
    ("reply", "score"),
    [("説明：閉館時に時計の針が戻る。\n改訂記録：内線４-７７１５", 1.0), ("", 0.0)],
)
def test_formatting_sample_records_all_pass(reply, score, tasks):
    task = tasks[1]
    trace = make_trace(task, reply)
    asyncio.run(task.score(trace))
    assert trace.rewards == {"score": score}
    assert trace.metrics["all_pass"] == score
