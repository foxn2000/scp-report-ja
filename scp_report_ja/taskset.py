"""SCP 報告書作業ベンチマークの verifiers v1 タスクセット。"""

from __future__ import annotations

import asyncio
import json
import re
from importlib import resources
from pathlib import Path
from unicodedata import normalize

import verifiers.v1 as vf
from pydantic import Field, PrivateAttr, model_validator

from scp_report_ja.grading import (
    GradingResult,
    ItemResult,
    answer_text,
    char_count,
    deterministic_verdict,
    summarize,
    validate_rubric,
)
from scp_report_ja.judging import judge_item


class ScpReportData(vf.TaskData):
    prompt: str
    record: dict


class ScpReportState(vf.State):
    grading_result: GradingResult | None = None
    _grading_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)


class ScpReportTaskConfig(vf.TaskConfig):
    judge_model: str = "z-ai/glm-5.3-flash"
    judge_base_url: str = "https://openrouter.ai/api/v1"
    judge_api_key_var: str = "OPENROUTER_API_KEY"
    judge_concurrency: int = Field(default=16, gt=0)
    judge_retries: int = Field(default=4, ge=0)
    judge_max_tokens: int = Field(default=4096, gt=0)
    judge_timeout: float = Field(default=120.0, gt=0, allow_inf_nan=False)
    judge_enabled: bool = True


class ScpReportConfig(vf.TasksetConfig):
    data_path: str = ""
    max_tasks: int | None = Field(default=None, ge=0)
    task_ids: list[str] | None = None
    designs: list[str] | None = None
    task: ScpReportTaskConfig = Field(default_factory=ScpReportTaskConfig)

    @model_validator(mode="before")
    @classmethod
    def _move_flat_judge_args(cls, data):
        if not isinstance(data, dict):
            return data
        flat = {
            key: data[key] for key in ScpReportTaskConfig.model_fields
            if key.startswith("judge_") and key in data
        }
        if not flat:
            return data
        data = {key: value for key, value in data.items() if key not in flat}
        task = data.get("task", {})
        if isinstance(task, vf.TaskConfig):
            task = task.model_dump()
        if isinstance(task, dict):
            # taskset 直下に渡された judge_* の引数を task の設定へ移す。再採点は task を使う。
            data["task"] = {**task, **flat}
        return data


class ScpReportTask(vf.Task[ScpReportData, ScpReportState, ScpReportTaskConfig]):
    async def _grade(self, trace: vf.Trace[ScpReportData, ScpReportState]) -> GradingResult | None:
        state = trace.state
        async with state._grading_lock:
            if state.grading_result is not None:
                return state.grading_result
            messages = trace.assistant_messages
            reply = messages[-1].content if messages else None
            if reply is None:
                return None

            response = answer_text(reply)
            normalized = normalize("NFKC", response)
            chars = char_count(normalized)
            rubric = self.data.record["rubric"]

            async def grade_item(item: dict) -> ItemResult:
                if item["kind"] != "judge":
                    verdict = deterministic_verdict(item, normalized, chars)
                    return {"verdict": verdict, "reason": None, "usage": []}
                if not self.config.judge_enabled:
                    return {"verdict": "SKIPPED", "reason": None, "usage": []}
                return await judge_item(
                    self.data.prompt, item["criterion"], item["rationale"], response, cfg=self.config
                )

            results = await asyncio.gather(*(grade_item(item) for item in rubric))
            items = {item["id"]: result for item, result in zip(rubric, results, strict=True)}
            result = summarize(items, chars)
            state.grading_result = result
            trace.info["grading"] = result
            return result

    @vf.metric
    async def grading(self, trace: vf.Trace[ScpReportData, ScpReportState]) -> dict[str, float]:
        result = await self._grade(trace)
        return result["metrics"] if result is not None else {}

    @vf.reward(weight=1.0)
    async def report_score(self, trace: vf.Trace[ScpReportData, ScpReportState]) -> dict[str, float]:
        result = await self._grade(trace)
        if result is None:
            raise vf.TaskError("モデルの応答本文を取得できなかったため採点できません")
        if result["score"] is None:
            raise vf.TaskError("有効な項目判定が無いため採点できません")
        return {"score": result["score"]}


class ScpReportTaskset(vf.Taskset[ScpReportTask, ScpReportConfig]):
    def load(self) -> list[ScpReportTask]:
        cfg = self.config
        if cfg.max_tasks == 0:
            return []
        path = (
            Path(cfg.data_path) if cfg.data_path
            else resources.files("scp_report_ja").joinpath("data", "tasks.jsonl")
        )
        records = []
        seen_ids = set()
        seen_indices = set()
        with path.open(encoding="utf-8") as lines:
            for number, line in enumerate(lines, 1):
                if not line.strip():
                    continue
                record = json.loads(line)
                if not isinstance(record, dict):
                    raise ValueError(f"{path}:{number}: タスクは JSON オブジェクトが必要です")
                if record.get("status") != "accepted":
                    continue
                task_id, idx = record.get("task_id"), record.get("idx")
                if not isinstance(task_id, str) or not task_id.strip():
                    raise ValueError(f"{path}:{number}: task_id は空でない文字列が必要です")
                if type(idx) is not int:
                    raise ValueError(f"{task_id}: idx は整数が必要です")
                if task_id in seen_ids:
                    raise ValueError(f"task_id が重複しています: {task_id}")
                if idx in seen_indices:
                    raise ValueError(f"{task_id}: idx が重複しています: {idx}")
                seen_ids.add(task_id)
                seen_indices.add(idx)
                try:
                    validate_rubric(record.get("rubric"))
                except (ValueError, re.error) as exc:
                    raise ValueError(f"{task_id}: {exc}") from exc
                if cfg.task_ids is not None and task_id not in cfg.task_ids:
                    continue
                if cfg.designs is not None and record.get("meta", {}).get("design") not in cfg.designs:
                    continue
                records.append(record)

        records.sort(key=lambda record: record["idx"])
        return [
            ScpReportTask(
                ScpReportData(idx=row["idx"], name=row["task_id"], prompt=row["prompt"], record=row),
                config=cfg.task,
            )
            for row in records[:cfg.max_tasks]
        ]
