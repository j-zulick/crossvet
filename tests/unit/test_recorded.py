"""The keyless replay: recorded answers through Crossvet's own code, offline, every claim checked."""

from __future__ import annotations

from crossvet import cli, recorded


def test_replay_passes_every_check_without_keys(capsys):
    assert cli.main(["demo"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("RECORDED REPLAY")
    assert "openai:gpt-6.1-sol> 2021 Toyota Tacoma SR5 | 34,210 mi | $31,995 | Sarasota Ford" in out
    assert "[openai:gpt-6.1-sol · 89 in / 139 out · $0.0016 · 3.3 s]" in out
    assert "stopped before the call: anthropic:claude-opus-5-5 could cost up to $0.0064" in out
    assert "FAIL" not in out and "7 of 7 checks passed" in out


def test_replay_fails_when_the_thread_is_not_passed_on(monkeypatch, capsys):
    real = recorded.Crossvet.ask

    def forgetful(self, model, messages, **kw):  # a bug that sends only the latest question
        return real(self, model, messages[-1:], **kw)

    monkeypatch.setattr(recorded.Crossvet, "ask", forgetful)
    assert recorded.run() == 1
    assert "FAIL  openai:gpt-6.1-sol was sent the earlier answer" in capsys.readouterr().out


def test_replay_fails_when_the_cap_does_not_stop_the_call(monkeypatch, capsys):
    monkeypatch.setattr(recorded, "CAP_USD", 1.0)
    assert recorded.run() == 1
    assert "FAIL  the per-call cap stopped the Opus request" in capsys.readouterr().out


def test_replay_writes_nothing_to_the_real_history(tmp_path, monkeypatch):
    db = tmp_path / "chat.db"
    monkeypatch.setenv("CROSSVET_DB", str(db))
    assert recorded.run(write=lambda *_: None) == 0
    assert not db.exists()


def test_doctor_names_the_history_file_and_the_keyless_replay(capsys):
    cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "chat history: " in out and "kept there, on this computer" in out
    assert "crossvet demo" in out
