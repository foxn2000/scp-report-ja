from unicodedata import normalize

import pytest

from scp_report_ja.grading import answer_text, char_count, deterministic_verdict, validate_rubric


@pytest.mark.parametrize(
    ("item", "passing", "failing"),
    [
        ({"kind": "contains_all", "terms": ["Ａ", "３４.６"]}, "Ａと34.6", "34.6"),
        ({"kind": "contains_none", "terms": ["33.8", "サイト-8120"]}, "34.6", "サイト-８１２０"),
        ({"kind": "contains_any", "terms": ["４−７７１５", "4-7715"]}, "内線４-７７１５", "内線4-7716"),
        ({"kind": "max_chars", "limit": 4}, "　㍍ \n\t", "Ａ㍍"),
        ({"kind": "regex", "pattern": r"^説明:.*abc", "flags": "msi", "expect": True},
         "前置き\n説明：\nＡＢＣ", "前置き\n見出し:ABC"),
        ({"kind": "regex", "pattern": r"^禁止", "flags": "m", "expect": False}, "前置きで禁止を説明", "前置き\n禁止"),
    ],
)
def test_deterministic_verdicts(item, passing, failing):
    for response, expected in [(passing, "PASS"), (failing, "FAIL")]:
        normalized = normalize("NFKC", response)
        assert deterministic_verdict(item, normalized, char_count(normalized)) == expected


def test_chars_count_after_normalization_and_without_whitespace():
    assert char_count(normalize("NFKC", "Ａ　 ㍍\r\n\t\u00a0")) == 5


@pytest.mark.parametrize(
    ("reply", "answer"),
    [
        ("回答", "回答"),
        ("前置き<think>思考1</think><think>思考2</think>\n本文", "\n本文"),
        ("<think>思考</think>", ""),
        ("思考だけが先に出た </think>本文", "本文"),
        ("<think>思考途中", ""),
        ("本文<think>思考途中", "本文"),
        ("<think>思考1</think>本文<think>思考2", "本文"),
        ("</think><think>思考途中", ""),
        ("タグなしの回答", "タグなしの回答"),
    ],
)
def test_removes_thinking_before_last_closing_tag(reply, answer):
    assert answer_text(reply) == answer


@pytest.mark.parametrize(("item", "field"), [
    ({"kind": "judge", "rationale": "根拠"}, "criterion"),
    ({"kind": "judge", "criterion": "判定の基準", "rationale": None}, "rationale"),
    ({"kind": "contains_all", "terms": "語句"}, "terms"),
    ({"kind": "contains_any", "terms": ["語句", 1]}, "terms"),
    ({"kind": "contains_none"}, "terms"),
    ({"kind": "max_chars", "limit": True}, "limit"),
    ({"kind": "regex", "expect": True}, "pattern"),
    ({"kind": "regex", "pattern": "語句", "expect": 1}, "expect"),
])
def test_rejects_missing_or_invalid_kind_fields(item, field):
    with pytest.raises(ValueError, match=field):
        validate_rubric([{"id": "R1", **item}])
