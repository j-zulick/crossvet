"""The per-call cap prices the output limit a relayed request carries, and the request carries exactly that limit.

An agent request through the API's relay keeps its own ``max_tokens`` or ``max_completion_tokens``. Before 3.11.1
the cap priced ``[limits] max_output_tokens`` instead, so a request asking for more output could reach a model above
the cap, and a null or zero limit was forwarded with no bound. Every test uses the offline stub models; nothing is
called or billed.
"""

from __future__ import annotations

import pytest

from crossvet import core, relay
from crossvet.core import BudgetExceeded

# Haiku costs about $0.0200 at 40,000 output tokens and $0.0005 at 1,000; the cap is $0.0100.
HAIKU = "anthropic:claude-haiku-5-5"
LUNA = "openai:gpt-6-luna"
PRICES = {HAIKU: {"input": 0.1, "output": 0.5}, LUNA: {"input": 0.1, "output": 0.1}}
CAP = {"max_usd_per_call": 0.01}
FIELDS = ("max_tokens", "max_completion_tokens")
ASK = [{"role": "user", "content": "What is the ZIP code of 707 S Washington Blvd, Sarasota?"}]


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")


def capped(make, *models):
    slots = {k: list(models or (HAIKU,)) for k in ("quick", "balanced", "strong", "long", "vision", "reviewer")}
    return make(slots={**slots, "private": ["ollama:gemma3"]}, prices=PRICES, limits=CAP)


def relayed(cv, name, body, streaming):
    if not streaming:
        return cv.relay(name, body)[1]
    return list(cv.relay_stream(name, body))[-1]


@pytest.mark.parametrize("streaming", [False, True], ids=["plain", "stream"])
@pytest.mark.parametrize("name", [HAIKU, "auto"], ids=["named", "auto"])
@pytest.mark.parametrize("field", FIELDS)
def test_an_over_cap_limit_stops_before_dispatch_and_an_in_budget_one_answers(keys, make, fake, field, name, streaming):
    with pytest.raises(BudgetExceeded, match="could cost up to"):
        relayed(capped(make), name, {"messages": ASK, field: 40_000}, streaming)
    assert fake.relayed == []  # the stub provider recorded no dispatch
    answer = relayed(capped(make), name, {"messages": ASK, field: 1_000}, streaming)
    assert answer.model == HAIKU and answer.text == "ok"
    [(model, sent, _)] = fake.relayed
    assert model == HAIKU and sent[field] == 1_000 and len(set(FIELDS) & set(sent)) == 1  # the priced limit is sent


@pytest.mark.parametrize("streaming", [False, True], ids=["plain", "stream"])
@pytest.mark.parametrize("name", [HAIKU, "auto"], ids=["named", "auto"])
@pytest.mark.parametrize("asked", [None, 0, -1, "lots", "4e4"])
def test_a_limit_with_no_usable_value_is_sent_as_the_priced_default(keys, make, fake, asked, name, streaming):
    for field in FIELDS:
        relayed(capped(make), name, {"messages": ASK, field: asked}, streaming)
        sent = fake.relayed[-1][1]
        assert sent[field] == 1000 and len(set(FIELDS) & set(sent)) == 1  # priced and sent at [limits] 1,000


@pytest.mark.parametrize("streaming", [False, True], ids=["plain", "stream"])
def test_an_empty_field_cannot_hide_the_other_one(keys, make, fake, streaming):
    body = {"messages": ASK, "max_completion_tokens": None, "max_tokens": 40_000}
    with pytest.raises(BudgetExceeded):
        relayed(capped(make), HAIKU, body, streaming)
    assert fake.relayed == []
    answer = relayed(capped(make, LUNA), LUNA, body, streaming)  # Luna is $0.0040 at 40,000: within the cap
    sent = fake.relayed[-1][1]
    assert answer.model == LUNA and sent["max_completion_tokens"] == 40_000 and "max_tokens" not in sent
    assert relay.to_responses_request({**sent, "model": "gpt-6-luna"})[0]["max_output_tokens"] == 40_000


def test_every_provider_receives_the_priced_limit(keys, make, fake, monkeypatch):
    for env in ("OPENROUTER_API_KEY", "XAI_API_KEY"):
        monkeypatch.setenv(env, "x")
    cv = capped(make)
    for body in ({}, {"max_tokens": None}, {"max_completion_tokens": 0, "max_tokens": 300}, {"max_tokens": "900"},
                 {"max_tokens": 300, "max_completion_tokens": 900}, {"max_completion_tokens": 2.5}):
        cv.relay(HAIKU, {"messages": ASK, **body})
        sent = fake.relayed[-1][1]
        priced = core.output_limit(cv.config, body)
        for model in (LUNA, HAIKU, "openrouter:x/y", "xai:grok-4.7"):
            _, _, _, request, _ = relay._target(model, sent, None)
            wire = [request[k] for k in ("max_tokens", "max_completion_tokens", "max_output_tokens") if k in request]
            assert wire == [priced], (model, body)


def test_the_output_limit_counted_is_the_one_sent(make):
    cfg = make().config  # [limits] max_output_tokens = 1000 in the test settings
    output_limit = core.output_limit
    assert output_limit(cfg, {}) == 1000
    assert output_limit(cfg, {"max_tokens": 300}) == 300
    assert output_limit(cfg, {"max_completion_tokens": 40_000}) == 40_000
    assert output_limit(cfg, {"max_tokens": 500, "max_completion_tokens": 40_000}) == 40_000  # the larger counts
    assert output_limit(cfg, {"max_tokens": "40000"}) == 40_000
    for junk in (True, None, 0, -5, "lots", [1], float("inf")):
        assert output_limit(cfg, {"max_tokens": junk}) == 1000


def test_a_request_with_no_limit_is_unchanged(keys, make, fake):
    capped(make).relay(HAIKU, {"messages": ASK})
    assert fake.relayed[-1][1]["max_tokens"] == 1000 and "max_completion_tokens" not in fake.relayed[-1][1]
