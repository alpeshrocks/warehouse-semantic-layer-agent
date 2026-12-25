import sys
from pathlib import Path

import pytest

from semlayer.cli import BUILT, main
from semlayer.layers import load_layer


def run(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["semlayer", *args])
    with pytest.raises(SystemExit) as ended:
        main()
    return int(ended.value.code or 0)


def test_build_review_and_refuse_a_rule(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    assert run(monkeypatch, "build", "profile", "--warehouse", "practice", "--out", "out") == 0
    assert (tmp_path / "out" / "findings.json").exists()
    assert "findings" not in BUILT  # it must not overwrite a layer's own file
    page = (tmp_path / "out" / "profile.review.md").read_text()
    assert "| [ ] | R01 | accounts: leave out rows where internal = true" in page
    assert run(monkeypatch, "review", "profile", "--out", "out", "--reject", "R01") == 0
    approved = load_layer(tmp_path / "out" / "profile-approved.json")
    assert approved.proposal.rules_for("raw_accounts").exclusions == []
    assert approved.unresolved == []
    assert "keeps 4 rows where the flag internal is set" in (
        tmp_path / "out" / "profile-approved.review.md"
    ).read_text().replace("raw_accounts ", "")
    assert run(monkeypatch, "review", "profile", "--out", "out", "--reject", "R99") == 1


def test_the_demo_needs_no_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:1")
    assert run(monkeypatch, "demo") == 0
    shown = capsys.readouterr().out
    assert "KEY_NOT_UNIQUE" in shown
    assert "The full rule set: 0 problems" in shown
