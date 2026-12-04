"""One reviewer or two: a keyless six-case comparison, replayed offline from frozen files.

Arm A is one verdict per case. Arm B adds a second reviewer's independent verdict and evidence, and
reconciles the two in code: a proposed change is accepted only when every quote the reviewer gives is
found word for word in the source it names; otherwise the first verdict is held. The verdicts are a
scripted fixture (``verdicts.json``), not model answers, so the counts describe this fixture only.

Every case is bound to its input by SHA-256. A case whose input, sources, ID or order differs between
``cases.json``, ``verdicts.json`` and ``answer_key.json`` stops the run before anything is scored.
Nothing here opens a network connection or calls a provider.

Replay: ``python -m crossvet.two_arm docs/benchmarks/2026-12-04-two-arm``
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_DIR = "docs/benchmarks/2026-12-04-two-arm"
DECISIONS = ("approve", "revise", "hold")


class FixtureMismatch(ValueError):
    """The frozen files disagree: a digest, case ID or case order does not match."""


def digest(value: Any) -> str:
    """Return the SHA-256 of ``value`` as JSON with sorted keys, no spaces, UTF-8."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Outcome:
    """One case in both arms, scored against the key."""

    case: str
    key: str
    arm_a: str
    reviewer: str
    arm_b: str
    change: str  # none | accepted | held
    effect: str  # no value | shared miss | justified | harmful | correct hold | wrong hold
    a_correct: bool
    b_correct: bool
    a_cites_ok: bool
    b_cites_ok: bool
    reason: str


def load(folder: str | Path) -> tuple[list[dict], list[dict], list[dict], dict]:
    """Read the three frozen files and check that IDs, order and digests agree; raise FixtureMismatch if not."""
    root = Path(folder)
    cases_doc = json.loads((root / "cases.json").read_text(encoding="utf-8"))
    verdicts_doc = json.loads((root / "verdicts.json").read_text(encoding="utf-8"))
    key_doc = json.loads((root / "answer_key.json").read_text(encoding="utf-8"))
    cases, verdicts, key = cases_doc["cases"], verdicts_doc["cases"], key_doc["cases"]
    ids = [c["id"] for c in cases]
    if len(set(ids)) != len(ids):
        raise FixtureMismatch(f"case IDs repeat in cases.json: {ids}")
    for name, rows in (("verdicts.json", verdicts), ("answer_key.json", key)):
        if [r["id"] for r in rows] != ids:
            raise FixtureMismatch(f"case IDs in {name} {[r['id'] for r in rows]} do not match cases.json {ids}")
    for case, verdict, answer in zip(cases, verdicts, key, strict=True):
        if "answer_key" in case or "decision" in json.dumps(case["input"]):
            raise FixtureMismatch(f"{case['id']}: the reviewer input carries an answer")
        sources = digest(case["input"]["sources"])
        whole = digest(case["input"])
        if sources != case["source_sha256"]:
            raise FixtureMismatch(f"{case['id']}: sources hash {sources} != recorded source_sha256 {case['source_sha256']}")
        for name, recorded in (("cases.json", case["input_sha256"]), ("verdicts.json", verdict["input_sha256"]),
                               ("answer_key.json", answer["input_sha256"])):
            if recorded != whole:
                raise FixtureMismatch(f"{case['id']}: input hash {whole} != input_sha256 in {name} ({recorded})")
        for who in (verdict["author"], verdict["reviewer"], answer):
            if who["decision"] not in DECISIONS:
                raise FixtureMismatch(f"{case['id']}: unknown decision {who['decision']!r}")
    return cases, verdicts, key, verdicts_doc


def reconcile(case: dict, author: dict, reviewer: dict) -> tuple[dict, str, str]:
    """Return Arm B's final verdict, whether a change was none/accepted/held, and why."""
    if reviewer["decision"] == author["decision"]:
        return author, "none", "the reviewer agreed"
    texts = {s["id"]: s["text"] for s in case["input"]["sources"]}
    quotes = reviewer.get("quotes") or []
    if not quotes:
        return author, "held", "the proposed change gave no quote"
    for quote in quotes:
        if quote["source"] not in texts:
            return author, "held", f"the quote names source {quote['source']!r}, which is not in the input"
        if quote["text"] not in texts[quote["source"]]:
            return author, "held", f"the quote is not in source {quote['source']!r}"
    return reviewer, "accepted", "every quote was found in its source"


def compare(folder: str | Path = DEFAULT_DIR) -> tuple[list[Outcome], dict]:
    """Score both arms on the frozen cases; return one Outcome per case and the counts."""
    cases, verdicts, key, _ = load(folder)
    outcomes = []
    for case, verdict, answer in zip(cases, verdicts, key, strict=True):
        author, reviewer = verdict["author"], verdict["reviewer"]
        final, change, reason = reconcile(case, author, reviewer)
        right = answer["decision"]
        a_ok, b_ok = author["decision"] == right, final["decision"] == right
        if change == "none":
            effect = "no value" if a_ok else "shared miss"
        elif change == "accepted":
            effect = "justified" if b_ok and not a_ok else "harmful" if a_ok and not b_ok else "neutral"
        else:
            effect = "correct hold" if a_ok else "wrong hold"
        need = set(answer["required_source_ids"])
        outcomes.append(Outcome(case["id"], right, author["decision"], reviewer["decision"], final["decision"],
                                change, effect, a_ok, b_ok, need <= set(author["cites"]),
                                need <= set(final["cites"]), reason))
    counts = {
        "cases": len(outcomes),
        "verdict_attempts": {"A": len(outcomes), "B": 2 * len(outcomes)},
        "correct": {"A": sum(o.a_correct for o in outcomes), "B": sum(o.b_correct for o in outcomes)},
        "citations_cover_key": {"A": sum(o.a_cites_ok for o in outcomes), "B": sum(o.b_cites_ok for o in outcomes)},
        "unsupported_approvals": {
            "A": sum(o.arm_a == "approve" and o.key != "approve" for o in outcomes),
            "B": sum(o.arm_b == "approve" and o.key != "approve" for o in outcomes),
        },
        "changes_proposed": sum(o.change != "none" for o in outcomes),
        "changes_accepted": sum(o.change == "accepted" for o in outcomes),
        "changes_held": sum(o.change == "held" for o in outcomes),
        "justified_changes": sum(o.effect == "justified" for o in outcomes),
        "harmful_changes": sum(o.effect == "harmful" for o in outcomes),
        "correct_holds": sum(o.effect == "correct hold" for o in outcomes),
        "no_value": sum(o.effect == "no value" for o in outcomes),
        "shared_misses": sum(o.effect == "shared miss" for o in outcomes),
        "tokens": "unknown: scripted verdicts, no model was called",
        "cost_usd_billed": 0,
    }
    return outcomes, counts


def run(folder: str | Path = DEFAULT_DIR, write=print, as_json: bool = False) -> int:
    """Print the decision table and counts; return 0, or 2 when the frozen files disagree."""
    try:
        outcomes, counts = compare(folder)
        label = load(folder)[3]["label"]
    except FixtureMismatch as exc:
        write(f"two-arm: stopped, nothing scored: {exc}")
        return 2
    if as_json:
        write(json.dumps({"outcomes": [o.__dict__ for o in outcomes], "counts": counts}, indent=2))
        return 0
    write(label)
    write("Six frozen cases; case IDs and input SHA-256 checked in both arms and the key. No network, no keys.")
    write("")
    write(f"{'case':<20} {'key':<8} {'A: one':<8} {'reviewer':<9} {'B: two':<8} {'change':<9} effect")
    for o in outcomes:
        write(f"{o.case:<20} {o.key:<8} {o.arm_a:<8} {o.reviewer:<9} {o.arm_b:<8} {o.change:<9} {o.effect}")
    write("")
    c = counts
    write(f"correct: A {c['correct']['A']} of {c['cases']}, B {c['correct']['B']} of {c['cases']}; "
          f"citations covering the key: A {c['citations_cover_key']['A']}, B {c['citations_cover_key']['B']}; "
          f"unsupported approvals: A {c['unsupported_approvals']['A']}, B {c['unsupported_approvals']['B']}")
    write(f"verdict attempts: A {c['verdict_attempts']['A']}, B {c['verdict_attempts']['B']}; "
          f"changes proposed {c['changes_proposed']}: accepted {c['changes_accepted']} "
          f"(justified {c['justified_changes']}, harmful {c['harmful_changes']}), held {c['changes_held']} "
          f"(correct holds {c['correct_holds']}); no value {c['no_value']}, shared misses {c['shared_misses']}")
    write("tokens: unknown (no model was called); billed: $0 (no provider call). Counts describe this fixture only.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the comparison from the command line."""
    parser = argparse.ArgumentParser(prog="python -m crossvet.two_arm", description=__doc__.splitlines()[0])
    parser.add_argument("folder", nargs="?", default=DEFAULT_DIR, help=f"the frozen files (default {DEFAULT_DIR})")
    parser.add_argument("--json", action="store_true", help="print the outcomes and counts as JSON")
    args = parser.parse_args(argv)
    return run(args.folder, as_json=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
