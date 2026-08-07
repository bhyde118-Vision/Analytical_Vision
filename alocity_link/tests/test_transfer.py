"""The ETA arithmetic.

The number this produces is the one an operator repeats to a property manager — "the
list will be in by half past three" — so it gets tested rather than eyeballed. Two rules
matter: the rate limit is a ceiling nothing can beat, and once a run is under way the
observed rate wins if it is the slower of the two.
"""

from __future__ import annotations

from alocity_link.transfer import (
    CALLS_PER_RESIDENT,
    RateTracker,
    compare_rates,
    estimate_enrollment,
    estimate_transfer,
)


# ------------------------------------------------------------------------ the ceiling

def test_a_backfill_at_the_documented_limit_is_about_ninety_minutes():
    """4,500 residents × 2 calls ÷ 100 a minute = 90 minutes. The whole model, in one line."""
    estimate = estimate_transfer(4500, 100)
    assert estimate.calls_remaining == 9000
    assert estimate.limited_seconds == 5400.0
    assert estimate.seconds_remaining == 5400.0


def test_a_sweep_costs_one_call_per_resident_not_two():
    assert estimate_enrollment(4500, 100).calls_remaining == 4500
    assert estimate_enrollment(4500, 100).limited_seconds == 2700.0


def test_nothing_left_takes_no_time():
    estimate = estimate_transfer(0, 100)
    assert estimate.seconds_remaining == 0.0
    assert estimate.finish_at is None
    assert estimate.describe() == "Nothing waiting to transfer."


def test_a_negative_count_is_treated_as_none():
    assert estimate_transfer(-5, 100).remaining == 0


def test_a_missing_rate_limit_does_not_divide_by_zero():
    assert estimate_transfer(100, 0).limited_seconds > 0


# ------------------------------------------------------------------- the observed rate

def test_a_slow_alocity_makes_the_estimate_longer_not_shorter():
    """Half the throughput, twice the wait — this is the honest number mid-run."""
    estimate = estimate_transfer(1000, 100, observed_calls_per_minute=50)
    assert estimate.limited_seconds == 1200.0
    assert estimate.observed_seconds == 2400.0
    assert estimate.seconds_remaining == 2400.0


def test_a_short_burst_cannot_promise_faster_than_the_rate_limit():
    """A burst can outrun the sliding window briefly; the quoted finish must not."""
    estimate = estimate_transfer(1000, 100, observed_calls_per_minute=400)
    assert estimate.seconds_remaining == estimate.limited_seconds


def test_before_any_traffic_the_ceiling_is_what_is_quoted():
    estimate = estimate_transfer(1000, 100)
    assert estimate.observed_seconds is None
    assert estimate.seconds_remaining == estimate.limited_seconds


def test_the_sentence_names_the_count_and_a_finishing_time():
    text = estimate_transfer(4500, 100).describe()
    assert "4,500" in text
    assert "finishing around" in text


def test_the_finish_time_is_in_the_future_by_the_estimate():
    estimate = estimate_transfer(600, 100)
    finish = estimate.finish_at
    assert finish is not None
    from datetime import datetime, timezone

    ahead = (finish - datetime.now(timezone.utc)).total_seconds()
    assert 700 < ahead < 740          # 1,200 calls ÷ 100 a minute = 720 seconds


# ------------------------------------------------------------------- rate comparison

def test_doubling_the_rate_halves_the_wait():
    table = dict(compare_rates(4500))
    assert table[100] == 5400.0
    assert table[200] == 2700.0
    assert table[50] == 10800.0


def test_the_comparison_keeps_the_rates_in_the_order_given():
    assert [rate for rate, _seconds in compare_rates(10, rates=(25, 100, 400))] == [25, 100, 400]


def test_two_calls_per_resident_is_what_the_module_documents():
    assert CALLS_PER_RESIDENT == 2


# ----------------------------------------------------------------------- rate tracker

def test_the_tracker_says_nothing_until_it_has_a_window():
    tracker = RateTracker()
    assert tracker.calls_per_minute is None
    tracker.observe(0, at=0.0)
    assert tracker.calls_per_minute is None


def test_a_window_shorter_than_five_seconds_is_not_a_measurement():
    tracker = RateTracker()
    tracker.observe(0, at=0.0)
    tracker.observe(50, at=2.0)
    assert tracker.calls_per_minute is None


def test_the_slope_across_the_window_is_the_rate():
    tracker = RateTracker()
    tracker.observe(0, at=0.0)
    tracker.observe(100, at=60.0)
    assert tracker.calls_per_minute == 100.0


def test_samples_older_than_the_window_are_dropped():
    tracker = RateTracker(window_seconds=60.0)
    tracker.observe(0, at=0.0)          # falls out of the window
    tracker.observe(500, at=100.0)
    tracker.observe(600, at=160.0)
    assert tracker.calls_per_minute == 100.0


def test_a_counter_that_goes_backwards_starts_a_new_measurement():
    """The client's counter resets per run. A new run must not read as a huge burst."""
    tracker = RateTracker()
    tracker.observe(900, at=0.0)
    tracker.observe(950, at=30.0)
    tracker.observe(10, at=60.0)        # a fresh run
    assert tracker.calls_per_minute is None
    tracker.observe(70, at=120.0)
    assert tracker.calls_per_minute == 60.0


def test_an_idle_engine_reports_zero_rather_than_a_stale_number():
    tracker = RateTracker()
    tracker.observe(400, at=0.0)
    tracker.observe(400, at=60.0)
    assert tracker.calls_per_minute == 0.0


def test_reset_clears_everything():
    tracker = RateTracker()
    tracker.observe(0, at=0.0)
    tracker.observe(100, at=60.0)
    tracker.reset()
    assert tracker.calls_per_minute is None
