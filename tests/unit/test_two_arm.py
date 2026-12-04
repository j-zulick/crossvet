"""One reviewer or two: the keyless six-case comparison, its frozen digests, and what it counts."""

from __future__ import annotations

import json
import shutil
import socket
from pathlib import Path

import pytest

from crossvet import two_arm

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / two_arm.DEFAULT_DIR


@pytest.fixture
def copy(tmp_path):
    target = tmp_path / "two-arm"
    shutil.copytree(FOLDER, target)
    return target


def edit(folder: Path, name: str, change) -> None:
    path = folder / name
    doc = json.loads(path.read_text())
    change(doc)
    path.write_text(json.dumps(doc))


def test_counts_on_the_published_fixture():
    outcomes, counts = two_arm.compare(FOLDER)
    assert [o.case for o in outcomes] == ["eligible-part", "omitted-condition", "invited-vs-attended",
                                          "conflicting-price", "superseded-copy", "draft-ready"]
    assert {o.case: o.effect for o in outcomes} == {
        "eligible-part": "no value", "omitted-condition": "justified", "invited-vs-attended": "correct hold",
        "conflicting-price": "justified", "superseded-copy": "shared miss", "draft-ready": "harmful"}
    assert counts["correct"] == {"A": 3, "B": 4}
    assert counts["verdict_attempts"] == {"A": 6, "B": 12}
    assert counts["citations_cover_key"] == {"A": 3, "B": 5}
    assert counts["unsupported_approvals"] == {"A": 3, "B": 1}
    assert (counts["changes_proposed"], counts["changes_accepted"], counts["changes_held"]) == (4, 3, 1)
    assert (counts["justified_changes"], counts["harmful_changes"], counts["correct_holds"]) == (2, 1, 1)
    assert counts["tokens"].startswith("unknown") and counts["cost_usd_billed"] == 0


def test_an_unquoted_change_is_held(copy):
    outcomes, _ = two_arm.compare(copy)
    held = next(o for o in outcomes if o.case == "invited-vs-attended")
    assert (held.reviewer, held.arm_b, held.change) == ("approve", "hold", "held")
    assert "not in source 'invites'" in held.reason


def test_source_text_changed_after_freezing_stops_the_run(copy, capsys):
    edit(copy, "cases.json", lambda d: d["cases"][3]["input"]["sources"][1].update(text="The fee is 15 credits."))
    with pytest.raises(two_arm.FixtureMismatch, match="conflicting-price: sources hash"):
        two_arm.compare(copy)
    assert two_arm.run(copy) == 2
    assert "stopped, nothing scored" in capsys.readouterr().out


def test_question_changed_after_freezing_stops_the_run(copy):
    edit(copy, "cases.json", lambda d: d["cases"][0]["input"].update(question="Something else."))
    with pytest.raises(two_arm.FixtureMismatch, match="eligible-part: input hash"):
        two_arm.compare(copy)


@pytest.mark.parametrize("name", ["verdicts.json", "answer_key.json"])
def test_a_digest_that_differs_in_one_arm_or_the_key_stops_the_run(copy, name):
    edit(copy, name, lambda d: d["cases"][2].update(input_sha256="0" * 64))
    with pytest.raises(two_arm.FixtureMismatch, match=f"input_sha256 in {name}"):
        two_arm.compare(copy)


def test_case_ids_must_align_in_every_file(copy):
    edit(copy, "verdicts.json", lambda d: d["cases"].reverse())
    with pytest.raises(two_arm.FixtureMismatch, match="case IDs in verdicts.json"):
        two_arm.compare(copy)


def test_the_answer_key_is_not_in_the_reviewer_input():
    cases = json.loads((FOLDER / "cases.json").read_text())["cases"]
    for case in cases:
        assert set(case) == {"id", "input", "source_sha256", "input_sha256"}
        assert set(case["input"]) == {"question", "sources"}


def test_the_replay_needs_no_network(monkeypatch, capsys):
    def refuse(*_a, **_k):
        raise AssertionError("network call")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert two_arm.main([str(FOLDER)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("SCRIPTED FIXTURE")
    assert "correct: A 3 of 6, B 4 of 6" in out and "tokens: unknown" in out


def test_json_output(capsys):
    assert two_arm.main([str(FOLDER), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["counts"]["justified_changes"] == 2 and len(data["outcomes"]) == 6
