"""Tests for the judge-eval command."""

import re
from pathlib import Path

import pytest

from rolda.entrypoints.cli import main
from rolda.evals import EvalCase, EvalSpan, to_line
from rolda.judge import Finding, Judgement, Verdict


class _AlwaysFailure:
    async def evaluate(self, finding: Finding) -> Judgement:
        return Judgement(Verdict.FAILURE, "r")


def _case(index: int) -> EvalCase:
    label = "failure" if index % 2 == 0 else "false_alarm"
    return EvalCase(
        trace_id=f"t{index}",
        rule="span_error",
        signature="a|span_error|tool|boom",
        label=label,
        expected="incident" if label == "failure" else "no_incident",
        spans=(
            EvalSpan(
                span_id="s",
                parent_span_id=None,
                name="root",
                operation="agent",
                tool=None,
                status="error",
                input_tokens=None,
                output_tokens=None,
                duration_ns=1,
            ),
        ),
    )


def _write(path: Path, count: int) -> Path:
    path.write_text(
        "".join(to_line(_case(i)) + "\n" for i in range(count)),
        encoding="utf-8",
    )
    return path


def test_prints_kappa_and_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evals = _write(tmp_path / "e.jsonl", 6)

    code = main(
        ["judge-eval", "--evals", str(evals), "--min-cases", "4"],
        judge=_AlwaysFailure(),
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "kappa" in out
    assert "scored: 6" in out
    assert "uncertain: 0" in out


def test_refuses_with_too_few_cases(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evals = _write(tmp_path / "e.jsonl", 6)

    code = main(["judge-eval", "--evals", str(evals)], judge=_AlwaysFailure())

    assert code == 1
    assert "30" in capsys.readouterr().err


def test_invalid_line_is_reported_with_its_number(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evals = tmp_path / "e.jsonl"
    evals.write_text(to_line(_case(0)) + "\nnot json\n", encoding="utf-8")

    code = main(
        ["judge-eval", "--evals", str(evals), "--min-cases", "1"],
        judge=_AlwaysFailure(),
    )

    assert code == 1
    assert "line 2" in capsys.readouterr().err


def test_missing_api_key_is_a_clear_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    evals = _write(tmp_path / "e.jsonl", 6)

    code = main(["judge-eval", "--evals", str(evals), "--min-cases", "1"])

    assert code == 1
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_cases_without_an_incident_are_not_sent_to_the_judge(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    review_case = EvalCase(
        trace_id="t-clean",
        rule="",
        signature="",
        label="clean",
        expected="no_incident",
        spans=_case(0).spans,
    )
    evals = _write(tmp_path / "e.jsonl", 6)
    with evals.open("a", encoding="utf-8") as handle:
        handle.write(to_line(review_case) + "\n")

    code = main(
        ["judge-eval", "--evals", str(evals), "--min-cases", "4"],
        judge=_AlwaysFailure(),
    )

    assert code == 0
    assert "scored: 6" in capsys.readouterr().out


def test_prints_the_uncertain_rate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evals = _write(tmp_path / "e.jsonl", 6)

    code = main(
        ["judge-eval", "--evals", str(evals), "--min-cases", "4"],
        judge=_AlwaysFailure(),
    )

    assert code == 0
    assert "uncertain rate: 0.0%" in capsys.readouterr().out


def test_prints_a_bootstrap_interval_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evals = _write(tmp_path / "e.jsonl", 8)

    code = main(
        ["judge-eval", "--evals", str(evals), "--min-cases", "4"],
        judge=_AlwaysFailure(),
    )

    assert code == 0
    assert re.search(
        r"kappa 95% interval: \[-?\d\.\d{3}, -?\d\.\d{3}\]",
        capsys.readouterr().out,
    )


def test_bootstrap_zero_leaves_the_interval_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evals = _write(tmp_path / "e.jsonl", 8)

    code = main(
        [
            "judge-eval",
            "--evals",
            str(evals),
            "--min-cases",
            "4",
            "--bootstrap",
            "0",
        ],
        judge=_AlwaysFailure(),
    )

    assert code == 0
    assert "interval" not in capsys.readouterr().out


def test_a_negative_bootstrap_is_a_usage_error(tmp_path: Path) -> None:
    evals = _write(tmp_path / "e.jsonl", 8)

    with pytest.raises(SystemExit) as exit_info:
        main(
            ["judge-eval", "--evals", str(evals), "--bootstrap", "-1"],
            judge=_AlwaysFailure(),
        )

    assert exit_info.value.code == 2


def _scored_count(out: str) -> int:
    match = re.search(r"scored: (\d+)", out)
    assert match is not None
    return int(match.group(1))


def test_split_keeps_only_the_cases_of_that_split(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from rolda.evals.split import Split, split_of

    evals = _write(tmp_path / "e.jsonl", 40)
    wanted = {s: sum(split_of(f"t{i}") is s for i in range(40)) for s in Split}
    counts = {}
    for split in Split:
        code = main(
            [
                "judge-eval",
                "--evals",
                str(evals),
                "--min-cases",
                "1",
                "--split",
                split.value,
            ],
            judge=_AlwaysFailure(),
        )
        out = capsys.readouterr().out
        counts[split] = _scored_count(out)
        assert code in (0, 1)
        if code == 0:
            assert f"split: {split.value}" in out

    assert counts == wanted


def test_split_option_is_off_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evals = _write(tmp_path / "e.jsonl", 6)

    main(
        ["judge-eval", "--evals", str(evals), "--min-cases", "4"],
        judge=_AlwaysFailure(),
    )

    out = capsys.readouterr().out
    assert "scored: 6" in out
    assert "split:" not in out
