"""Command line: label incidents and export evals."""

import argparse
import asyncio
import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rolda.detection import DetectionConfig
from rolda.detection.calibrate import (
    MIN_CONTROL_TRACES,
    CalibrationReport,
    InsufficientControlError,
    calibrate,
    wilson_upper,
)
from rolda.detection.history import BaselineHistory
from rolda.entrypoints.settings import SettingsError
from rolda.entrypoints.worker import WorkerConfig
from rolda.evals import (
    EvalCase,
    EvalFormatError,
    ExportSet,
    SetKind,
    Split,
    TraceStanding,
    build_cases,
    build_set,
    parse_line,
    sample_traces,
    split_of,
    to_line,
)
from rolda.evals.export import trace_case
from rolda.incidents import (
    IncidentStore,
    Label,
    LabelSource,
    LabelStore,
    ReviewStore,
    ReviewVerdict,
    TraceReview,
    UnknownIncidentError,
)
from rolda.judge import Judge, Verdict
from rolda.judge.evaluate import (
    DEFAULT_MIN_CASES,
    InsufficientCasesError,
    evaluate_judge,
    summarize,
)
from rolda.traces import SpanSource, Trace, build_traces


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _rate(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        msg = f"not a number: {text!r}"
        raise argparse.ArgumentTypeError(msg) from exc
    if not 0 < value < 1:
        msg = "must be above 0 and below 1"
        raise argparse.ArgumentTypeError(msg)
    return value


def _count(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        msg = f"not an integer: {text!r}"
        raise argparse.ArgumentTypeError(msg) from exc
    if value < 0:
        msg = "must be 0 or more"
        raise argparse.ArgumentTypeError(msg)
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rolda")
    commands = parser.add_subparsers(dest="command", required=True)
    label = commands.add_parser("label", help="label an incident")
    label.add_argument("trace_id")
    label.add_argument("rule")
    label.add_argument("verdict", choices=[v.value for v in Verdict])
    label.add_argument("--reason", default="")
    label.add_argument("--labeler", default="cli")
    export = commands.add_parser(
        "export-evals", help="export labeled incidents as JSONL"
    )
    export.add_argument("--out", required=True, type=Path)
    export.add_argument("--force", action="store_true")
    export.add_argument(
        "--source",
        default=LabelSource.HUMAN.value,
        choices=[source.value for source in LabelSource],
    )
    review = commands.add_parser(
        "review", help="review a trace that has no incident"
    )
    review.add_argument("trace_id")
    review.add_argument("verdict", choices=[v.value for v in ReviewVerdict])
    review.add_argument("--reviewer", default="cli")
    sample = commands.add_parser(
        "review-sample", help="list traces without incidents to review"
    )
    sample.add_argument("--n", type=int, default=20)
    sample.add_argument("--hours", type=int, default=24)
    sample.add_argument("--seed", type=int, default=0)
    export_set = commands.add_parser(
        "export-set", help="export the control set or the replay set"
    )
    export_set.add_argument(
        "--kind", required=True, choices=[k.value for k in SetKind]
    )
    export_set.add_argument("--out", required=True, type=Path)
    export_set.add_argument("--force", action="store_true")
    tune = commands.add_parser(
        "calibrate",
        help="propose thresholds that meet a false-positive target",
    )
    tune.add_argument("--control", required=True, type=Path)
    tune.add_argument("--replay", type=Path)
    tune.add_argument("--target", type=_rate, default=0.05)
    tune.add_argument("--min-traces", type=int, default=MIN_CONTROL_TRACES)
    judge_eval = commands.add_parser(
        "judge-eval", help="measure judge agreement with human labels"
    )
    judge_eval.add_argument("--evals", required=True, type=Path)
    judge_eval.add_argument("--min-cases", type=int, default=DEFAULT_MIN_CASES)
    judge_eval.add_argument("--bootstrap", type=_count, default=1000)
    judge_eval.add_argument(
        "--split", choices=[split.value for split in Split]
    )
    judge_eval.add_argument("--dev-share", type=_rate, default=0.5)
    return parser


class _MissingKeyError(RuntimeError):
    pass


def _default_judge() -> Judge:
    from rolda.adapters.anthropic_judge import DEFAULT_MODEL, AnthropicJudge

    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        msg = "ANTHROPIC_API_KEY is not set"
        raise _MissingKeyError(msg)
    return AnthropicJudge(
        key, model=os.environ.get("ROLDA_JUDGE_MODEL", DEFAULT_MODEL)
    )


def _read_cases(path: Path) -> list[EvalCase]:
    cases: list[EvalCase] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, start=1):
        try:
            cases.append(parse_line(line))
        except EvalFormatError as exc:
            msg = f"{path} line {number}: {exc}"
            raise EvalFormatError(msg) from exc
    return cases


def _judge_eval(args: argparse.Namespace, judge: Judge | None) -> int:
    try:
        # A trace with no incident has no rule for the judge to examine.
        cases = [c for c in _read_cases(args.evals) if c.rule]
        if args.split:
            cases = [
                c
                for c in cases
                if split_of(c.trace_id, args.dev_share).value == args.split
            ]
        report = asyncio.run(
            evaluate_judge(
                judge or _default_judge(),
                cases,
                min_cases=args.min_cases,
                bootstrap=args.bootstrap,
            )
        )
    except (EvalFormatError, InsufficientCasesError, _MissingKeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.split:
        print(f"split: {args.split}")
    print(f"kappa: {report.kappa:.3f}")
    if report.kappa_ci is not None:
        low, high = report.kappa_ci
        print(f"kappa 95% interval: [{low:.3f}, {high:.3f}]")
    print(f"agreement: {report.agreement:.3f}")
    for name, rate, (low, high) in (
        ("tpr", report.tpr, report.tpr_ci),
        ("tnr", report.tnr, report.tnr_ci),
    ):
        print(f"{name}: {rate:.3f} wilson 95%: [{low:.3f}, {high:.3f}]")
    if not report.better_than_chance:
        print("warning: tpr + tnr is 1 or less, no better than chance")
    print(f"scored: {report.scored}")
    print(f"uncertain: {report.uncertain}")
    print(f"uncertain rate: {report.uncertain_rate:.1%}")
    for (human, machine), count in sorted(report.confusion.items()):
        print(f"human={human} judge={machine}: {count}")
    return 0


def _default_label_store() -> LabelStore:
    from rolda.adapters.postgres import PostgresLabelStore
    from rolda.entrypoints.settings import load_postgres_dsn

    return PostgresLabelStore(load_postgres_dsn(os.environ))


def _default_incident_store() -> IncidentStore:
    from rolda.adapters.postgres import PostgresIncidentStore
    from rolda.entrypoints.settings import load_postgres_dsn

    return PostgresIncidentStore(load_postgres_dsn(os.environ))


def _default_review_store() -> ReviewStore:
    from rolda.adapters.postgres import PostgresReviewStore
    from rolda.entrypoints.settings import load_postgres_dsn

    return PostgresReviewStore(load_postgres_dsn(os.environ))


def _default_span_source() -> SpanSource:
    from rolda.adapters.clickhouse import ClickHouseSpanSource
    from rolda.entrypoints.settings import load_settings

    return ClickHouseSpanSource(load_settings(os.environ))


def _label(
    args: argparse.Namespace,
    store: LabelStore | None,
    clock: Callable[[], datetime],
) -> int:
    label = Label(
        trace_id=args.trace_id,
        rule=args.rule,
        source=LabelSource.HUMAN,
        verdict=Verdict(args.verdict),
        reason=args.reason,
        labeler=args.labeler,
        labeled_at=clock(),
    )
    try:
        asyncio.run((store or _default_label_store()).upsert(label))
    except UnknownIncidentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"labeled {label.trace_id} {label.rule}: {args.verdict}")
    return 0


def _review(
    args: argparse.Namespace,
    incidents: IncidentStore | None,
    reviews: ReviewStore | None,
    clock: Callable[[], datetime],
) -> int:
    if asyncio.run(
        (incidents or _default_incident_store()).for_trace(args.trace_id)
    ):
        print(
            f"error: trace {args.trace_id} has an incident; use 'label'",
            file=sys.stderr,
        )
        return 1
    review = TraceReview(
        trace_id=args.trace_id,
        verdict=ReviewVerdict(args.verdict),
        reviewer=args.reviewer,
        reviewed_at=clock(),
    )
    asyncio.run((reviews or _default_review_store()).upsert(review))
    print(f"reviewed {review.trace_id}: {args.verdict}")
    return 0


async def _sample_report(
    args: argparse.Namespace,
    incidents: IncidentStore,
    reviews: ReviewStore,
    spans: SpanSource,
    now: datetime,
) -> list[str]:
    picked = await sample_traces(
        spans,
        incidents,
        reviews,
        start=now - timedelta(hours=args.hours),
        end=now,
        n=args.n,
        seed=args.seed,
    )
    blocks: list[str] = []
    for trace_id in picked:
        case = trace_case(
            trace_id, await spans.spans_for_trace(trace_id), label="clean"
        )
        blocks.append(f"trace: {trace_id}\n{summarize(case)}")
    return blocks


def _review_sample(
    args: argparse.Namespace,
    incidents: IncidentStore | None,
    reviews: ReviewStore | None,
    spans: SpanSource | None,
    clock: Callable[[], datetime],
) -> int:
    blocks = asyncio.run(
        _sample_report(
            args,
            incidents or _default_incident_store(),
            reviews or _default_review_store(),
            spans or _default_span_source(),
            clock(),
        )
    )
    print("\n\n".join(blocks))
    return 0


async def _traces_of(
    spans: SpanSource, path: Path, *, expected: str | None = None
) -> tuple[list[Trace], int]:
    """Read the traces named in an eval file. Count those with no spans."""
    ids = list(
        dict.fromkeys(
            case.trace_id
            for case in _read_cases(path)
            if expected is None or case.expected == expected
        )
    )
    found = build_traces(await spans.spans_for_traces(ids))
    return found, len(ids) - len(found)


def _percent(count: int, total: int) -> str:
    return f"{100 * count / total:.1f}%"


def _print_calibration(
    report: CalibrationReport, skipped: int, target: float
) -> None:
    total = report.total
    print(
        f"control set: {total} confirmed benign traces "
        f"({skipped} without spans, skipped)"
    )
    print(f"target: at most {target:.1%} flagged, {report.allowed} of {total}")
    for name, counts in (
        ("current", report.before),
        ("proposed", report.after),
    ):
        print(
            f"{name} thresholds flag {counts.flagged} of {total} "
            f"({_percent(counts.flagged, total)}, 95% upper bound "
            f"{wilson_upper(counts.flagged, total):.1%})"
        )
        for rule, count in counts.by_rule.items():
            print(f"  {rule}: {count}")
    print(f"target met: {'yes' if report.met else 'no'}")
    if not report.met:
        print("rules without a threshold, such as span_error, flag the rest")
    if not report.proposals:
        print("no change needed")
    else:
        print("set these environment variables:")
        for item in report.proposals:
            print(f"{item.env}={item.proposed:g}")
    if report.replay is not None:
        print(
            f"replay: {report.replay.before} of {report.replay.total} known "
            f"failures flagged now, {report.replay.after} of "
            f"{report.replay.total} with the proposal"
        )


async def _calibrate_report(
    args: argparse.Namespace,
    spans: SpanSource,
    detection: DetectionConfig,
    now: datetime,
) -> tuple[CalibrationReport, int]:
    benign, skipped = await _traces_of(spans, args.control)
    replay = None
    if args.replay is not None:
        replay, _ = await _traces_of(spans, args.replay, expected="incident")
    worker = WorkerConfig()
    baseline = await BaselineHistory(
        spans,
        span=worker.baseline_span,
        slice_size=worker.baseline_slice,
        lag=worker.lag,
    ).refresh(now)
    report = calibrate(
        benign=benign,
        baseline=baseline,
        config=detection,
        target=args.target,
        replay=replay,
        min_traces=args.min_traces,
    )
    return report, skipped


def _calibrate(
    args: argparse.Namespace,
    spans: SpanSource | None,
    detection: DetectionConfig | None,
    clock: Callable[[], datetime],
) -> int:
    from rolda.entrypoints.settings import load_settings

    try:
        report, skipped = asyncio.run(
            _calibrate_report(
                args,
                spans or _default_span_source(),
                detection or load_settings(os.environ).detection,
                clock(),
            )
        )
    except (EvalFormatError, InsufficientControlError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _print_calibration(report, skipped, args.target)
    return 0 if report.met else 3


def _write_private(path: Path, text: str, *, force: bool) -> None:
    """Write a file readable by its owner only; refuse to overwrite."""
    flags = os.O_WRONLY | os.O_CREAT
    flags |= os.O_TRUNC if force else os.O_EXCL
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(text)


def _export(
    args: argparse.Namespace,
    store: LabelStore | None,
    spans: SpanSource | None,
) -> int:
    cases = asyncio.run(
        build_cases(
            store or _default_label_store(),
            spans or _default_span_source(),
            LabelSource(args.source),
        )
    )
    return _write_cases(args.out, cases, force=args.force)


def _export_set(
    args: argparse.Namespace,
    incidents: IncidentStore | None,
    store: LabelStore | None,
    reviews: ReviewStore | None,
    spans: SpanSource | None,
) -> int:
    kind = SetKind(args.kind)
    result = asyncio.run(
        build_set(
            kind,
            incidents or _default_incident_store(),
            store or _default_label_store(),
            reviews or _default_review_store(),
            spans or _default_span_source(),
        )
    )
    code = _write_cases(args.out, list(result.cases), force=args.force)
    if code == 0:
        print(_set_summary(kind, result))
    return code


def _set_summary(kind: SetKind, result: ExportSet) -> str:
    """Counts only: the output never names a trace."""
    other = (
        TraceStanding.CONFIRMED_FAILURE
        if kind is SetKind.CONTROL
        else TraceStanding.CONFIRMED_BENIGN
    )
    excluded = ", ".join(
        f"{result.excluded.get(s, 0)} {s.value.replace('_', ' ')}"
        for s in (other, TraceStanding.UNKNOWN)
    )
    return (
        f"traces: {result.included} included; excluded: {excluded}; "
        f"{result.without_spans} without spans"
    )


def _write_cases(out: Path, cases: list[EvalCase], *, force: bool) -> int:
    text = "".join(to_line(case) + "\n" for case in cases)
    try:
        _write_private(out, text, force=force)
    except FileExistsError:
        print(
            f"error: {out} exists; use --force to overwrite",
            file=sys.stderr,
        )
        return 1
    print(f"exported {len(cases)} cases to {out}")
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    label_store: LabelStore | None = None,
    span_source: SpanSource | None = None,
    incident_store: IncidentStore | None = None,
    review_store: ReviewStore | None = None,
    detection: DetectionConfig | None = None,
    judge: Judge | None = None,
    clock: Callable[[], datetime] = _utc_now,
) -> int:
    """Run one command. Return the process exit code."""
    args = _parser().parse_args(argv)
    try:
        if args.command == "label":
            return _label(args, label_store, clock)
        if args.command == "review":
            return _review(args, incident_store, review_store, clock)
        if args.command == "review-sample":
            return _review_sample(
                args, incident_store, review_store, span_source, clock
            )
        if args.command == "calibrate":
            return _calibrate(args, span_source, detection, clock)
        if args.command == "export-set":
            return _export_set(
                args,
                incident_store,
                label_store,
                review_store,
                span_source,
            )
        if args.command == "judge-eval":
            return _judge_eval(args, judge)
        return _export(args, label_store, span_source)
    except SettingsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
