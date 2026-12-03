"""文字で照合できる項目の採点と、項目別判定の集計。"""

import re
from typing import Literal
from unicodedata import normalize

from typing_extensions import TypedDict

ValidVerdict = Literal["PASS", "FAIL"]
JudgeVerdict = Literal["PASS", "FAIL", "CANNOT_ASSESS"]
_VALID_VERDICTS = ("PASS", "FAIL")
_REGEX_FLAGS = {"m": re.MULTILINE, "s": re.DOTALL, "i": re.IGNORECASE}
_KINDS = {"judge", "contains_all", "contains_none", "contains_any", "max_chars", "regex"}


class ItemResult(TypedDict):
    verdict: Literal["PASS", "FAIL", "CANNOT_ASSESS", "ERROR", "SKIPPED"]
    reason: str | None
    usage: list[dict]


class GradingResult(TypedDict):
    items: dict[str, ItemResult]
    score: float | None
    metrics: dict[str, float]


def answer_text(reply: str) -> str:
    # 開きタグを出さずに閉じタグだけを出すモデルもあるため、最後の閉じタグより後を採る。
    tail = reply.rsplit("</think>", 1)[-1]
    return tail.partition("<think>")[0]


def char_count(normalized: str) -> int:
    return sum(not char.isspace() for char in normalized)


def _compile_regex(item: dict) -> re.Pattern:
    flags = re.NOFLAG
    for flag in item.get("flags", ""):
        if flag not in _REGEX_FLAGS:
            raise ValueError(f"未対応の regex フラグ: {flag!r}")
        flags |= _REGEX_FLAGS[flag]
    return re.compile(item["pattern"], flags)


def validate_rubric(rubric: list[dict]) -> None:
    if not isinstance(rubric, list) or not rubric:
        raise ValueError("rubric は空でない配列が必要です")
    seen = set()
    for item in rubric:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
            raise ValueError("採点項目には空でない文字列の id が必要です")
        item_id, kind = item["id"], item.get("kind")
        if not isinstance(kind, str) or kind not in _KINDS:
            raise ValueError(f"{item_id}: 未対応の kind {kind!r}")
        if item_id in seen:
            raise ValueError(f"項目 ID が重複しています: {item_id}")
        seen.add(item_id)
        if kind == "judge":
            for key in ("criterion", "rationale"):
                if not isinstance(item.get(key), str) or not item[key].strip():
                    raise ValueError(f"{item_id}.{key}: 空でない文字列が必要です")
        elif kind.startswith("contains_"):
            terms = item.get("terms")
            if not isinstance(terms, list) or not terms or not all(isinstance(t, str) and t.strip() for t in terms):
                raise ValueError(f"{item_id}.terms: 空でない文字列の配列が必要です")
        elif kind == "max_chars":
            if type(item.get("limit")) is not int or item["limit"] < 0:
                raise ValueError(f"{item_id}.limit: 0 以上の整数が必要です")
        elif kind == "regex":
            if not isinstance(item.get("pattern"), str) or not isinstance(item.get("flags", ""), str):
                raise ValueError(f"{item_id}: pattern と flags は文字列が必要です")
            if type(item.get("expect", True)) is not bool:
                raise ValueError(f"{item_id}.expect: 真偽値が必要です")
            _compile_regex(item)


def deterministic_verdict(item: dict, normalized: str, chars: int) -> ValidVerdict:
    kind = item["kind"]
    if kind == "max_chars":
        passed = chars <= item["limit"]
    elif kind == "regex":
        matched = _compile_regex(item).search(normalized) is not None
        passed = matched == item.get("expect", True)
    else:
        matches = (normalize("NFKC", term) in normalized for term in item["terms"])
        if kind == "contains_all":
            passed = all(matches)
        elif kind == "contains_none":
            passed = not any(matches)
        elif kind == "contains_any":
            passed = any(matches)
        else:
            raise ValueError(f"文字で照合できない kind: {kind!r}")
    return "PASS" if passed else "FAIL"


def summarize(items: dict[str, ItemResult], chars: int) -> GradingResult:
    verdicts = [item["verdict"] for item in items.values()]
    metrics = {
        "chars": float(chars),
        "judge_error": float(verdicts.count("ERROR")),
        "judge_cannot_assess": float(verdicts.count("CANNOT_ASSESS")),
    }
    valid = 0
    for item_id, item in items.items():
        if item["verdict"] in _VALID_VERDICTS:
            metrics[f"item_{item_id}"] = float(item["verdict"] == "PASS")
            valid += 1
    passes = verdicts.count("PASS")
    if valid and valid == len(items):
        metrics["all_pass"] = float(passes == valid)
    return {"items": items, "score": passes / valid if valid else None, "metrics": metrics}
