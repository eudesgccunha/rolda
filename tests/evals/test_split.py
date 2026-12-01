"""Tests for the dev and test split of eval cases."""

import pytest

from rolda.evals.split import Split, split_of

TRACES = [f"trace-{i}" for i in range(1000)]


def test_the_same_trace_always_gets_the_same_split() -> None:
    assert [split_of(t) for t in TRACES] == [split_of(t) for t in TRACES]


def test_the_default_share_is_about_half() -> None:
    dev = sum(split_of(t) is Split.DEV for t in TRACES)

    assert 400 <= dev <= 600


def test_the_share_sets_the_size_of_dev() -> None:
    dev = sum(split_of(t, dev_share=0.2) is Split.DEV for t in TRACES)

    assert 100 <= dev <= 300


def test_a_trace_in_dev_at_a_small_share_stays_in_dev_at_a_larger_one() -> (
    None
):
    small = {t for t in TRACES if split_of(t, dev_share=0.2) is Split.DEV}
    large = {t for t in TRACES if split_of(t, dev_share=0.6) is Split.DEV}

    assert small <= large


@pytest.mark.parametrize("share", [0.0, 1.0, -0.1, 1.5])
def test_the_share_must_be_above_0_and_below_1(share: float) -> None:
    with pytest.raises(ValueError, match="above 0"):
        split_of("t", dev_share=share)
