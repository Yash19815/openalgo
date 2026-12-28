"""The PDF reports and the NIFTY Algo pages word every code the same way."""

import re
from pathlib import Path

import pytest

from services.nifty_algo.report_labels import (
    ACRONYMS,
    LABELS,
    RULES,
    code_label,
    reason_label,
)

SOURCE = Path(__file__).parents[1] / "frontend/src/features/nifty-algo/labels.ts"
ENTRY = re.compile(
    r"""^\s+(?:'(?P<quoted>[^']+)'|(?P<bare>\w+)):\s*"""
    r"""(?:'(?P<single>(?:[^'\\]|\\.)*)'|"(?P<double>[^"]*)"),$""",
    re.M,
)


def screen(name):
    text = SOURCE.read_text(encoding="utf-8")
    start = text.index(f"const {name}")
    body = text[start : text.index("\n}", start)]
    found = {}
    for match in ENTRY.finditer(body):
        wording = match["single"] if match["single"] is not None else match["double"]
        found[match["quoted"] or match["bare"]] = wording.replace("\\'", "'")
    # An entry this pattern cannot read must fail here, not go unchecked.
    lines = [line for line in body.splitlines()[1:] if line.rstrip().endswith(",")]
    assert len(lines) == len(found)
    return found


@pytest.mark.parametrize(("name", "reports"), [("LABELS", LABELS), ("RULES", RULES)])
def test_reports_and_screens_use_the_same_wording(name, reports):
    assert reports == screen(name)


def test_reports_and_screens_keep_the_same_words_in_capitals():
    text = SOURCE.read_text(encoding="utf-8")
    words = re.search(r"const ACRONYMS = new Set\(\s*'([^']+)'", text)
    assert frozenset(words[1].split()) == ACRONYMS


def test_no_code_is_ever_printed():
    assert code_label("COOLDOWN_ACTIVE") == "Loss cooldown active for this session"
    assert code_label("SOME_NEW_PCR_CODE") == "Some new PCR code"
    assert code_label("Already a sentence.") == "Already a sentence."
    assert reason_label("R-ADX") == "ADX trend strength"
    assert reason_label("R-ADX: STALE_DATA") == "ADX trend strength: Market data stopped updating"
    for wording in (*LABELS.values(), *RULES.values()):
        assert not re.search(r"[A-Z]{2,}_[A-Z]", wording), wording
