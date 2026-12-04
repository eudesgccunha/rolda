"""The worker and calibrate build the same baseline."""

from rolda.detection import history
from rolda.entrypoints.worker import WorkerConfig


def test_worker_defaults_are_the_baseline_defaults() -> None:
    config = WorkerConfig()

    assert config.baseline_span == history.BASELINE_SPAN
    assert config.baseline_slice == history.BASELINE_SLICE
    assert config.lag == history.BASELINE_LAG
