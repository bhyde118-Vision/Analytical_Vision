"""How long the transfer will take, and how far through it is.

Provisioning one resident costs two Alocity calls — create, then group association — and
the account is rate limited. That makes the arithmetic simple and the answer useful: a
4,500-resident backfill is about 9,000 calls, which at the documented 100 requests a minute
is roughly ninety minutes.

Two estimates are produced. The *ceiling* is what the rate limit allows, and is what to
quote before a run starts. The *observed* rate is what is actually happening — slower when
Alocity is responding slowly, and the honest number once a run is under way.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

#: Create user, then associate with the access group.
CALLS_PER_RESIDENT = 2

#: One selfie invitation, or one mobile credential.
CALLS_PER_ENROLLMENT = 1


@dataclass(frozen=True)
class Estimate:
    """What is left, how fast it can go, and when it should be done."""

    remaining: int
    calls_remaining: int
    rate_limit_per_minute: int
    observed_calls_per_minute: float | None = None

    @property
    def limited_seconds(self) -> float:
        """The fastest the rate limit allows."""
        if self.calls_remaining <= 0 or self.rate_limit_per_minute <= 0:
            return 0.0
        return 60.0 * self.calls_remaining / self.rate_limit_per_minute

    @property
    def observed_seconds(self) -> float | None:
        """What the rate actually achieved so far implies, if there is one yet."""
        if not self.observed_calls_per_minute or self.calls_remaining <= 0:
            return None
        return 60.0 * self.calls_remaining / self.observed_calls_per_minute

    @property
    def seconds_remaining(self) -> float:
        """The number to show: the observed rate when known, the ceiling otherwise.

        Observed is used even when it is *faster* than the limit — a short burst can run
        ahead of the sliding window — but never faster than the limit allows overall.
        """
        observed = self.observed_seconds
        if observed is None:
            return self.limited_seconds
        return max(observed, self.limited_seconds)

    @property
    def finish_at(self) -> datetime | None:
        if self.remaining <= 0:
            return None
        return datetime.now(timezone.utc) + timedelta(seconds=self.seconds_remaining)

    def describe(self) -> str:
        """A sentence for the interface."""
        if self.remaining <= 0:
            return "Nothing waiting to transfer."
        from .runtime import humanize_seconds

        finish = self.finish_at
        text = (
            f"{self.remaining:,} resident(s) left — about "
            f"{humanize_seconds(self.seconds_remaining)}"
        )
        if finish is not None:
            text += f", finishing around {finish.astimezone():%H:%M}"
        return text


def estimate_transfer(
    remaining_residents: int,
    rate_limit_per_minute: int,
    *,
    observed_calls_per_minute: float | None = None,
    calls_per_resident: int = CALLS_PER_RESIDENT,
) -> Estimate:
    """The estimate for creating ``remaining_residents`` in Alocity."""
    remaining = max(0, int(remaining_residents))
    return Estimate(
        remaining=remaining,
        calls_remaining=remaining * max(1, calls_per_resident),
        rate_limit_per_minute=max(1, int(rate_limit_per_minute or 1)),
        observed_calls_per_minute=observed_calls_per_minute,
    )


def estimate_enrollment(
    remaining_residents: int,
    rate_limit_per_minute: int,
    *,
    observed_calls_per_minute: float | None = None,
) -> Estimate:
    """The same, for a sweep — one call per resident rather than two."""
    return estimate_transfer(
        remaining_residents,
        rate_limit_per_minute,
        observed_calls_per_minute=observed_calls_per_minute,
        calls_per_resident=CALLS_PER_ENROLLMENT,
    )


def compare_rates(
    remaining_residents: int,
    rates: tuple[int, ...] = (50, 100, 200, 300, 600),
    *,
    calls_per_resident: int = CALLS_PER_RESIDENT,
) -> list[tuple[int, float]]:
    """``(requests per minute, seconds)`` — what the throttle setting is worth.

    Shown beside the throttle so the trade is visible before anyone asks Alocity to raise
    a limit: doubling the rate halves the wait, and nothing else changes.
    """
    return [
        (
            rate,
            estimate_transfer(
                remaining_residents, rate, calls_per_resident=calls_per_resident
            ).limited_seconds,
        )
        for rate in rates
    ]


class RateTracker:
    """Observed throughput, from the client's own request counter.

    Sampled rather than instrumented: each sample is (when, how many requests in total),
    and the rate is the slope across the window. That works identically whether the engine
    is in this process or reporting through the heartbeat file.
    """

    def __init__(self, window_seconds: float = 120.0) -> None:
        self.window_seconds = window_seconds
        self._samples: list[tuple[float, int]] = []

    def observe(self, total_requests: int, at: float | None = None) -> None:
        import time

        moment = at if at is not None else time.monotonic()
        if self._samples and total_requests < self._samples[-1][1]:
            # The counter went backwards: a new run started. Begin again.
            self._samples = []
        self._samples.append((moment, int(total_requests)))
        cutoff = moment - self.window_seconds
        self._samples = [sample for sample in self._samples if sample[0] >= cutoff]

    @property
    def calls_per_minute(self) -> float | None:
        if len(self._samples) < 2:
            return None
        (first_at, first_count), (last_at, last_count) = self._samples[0], self._samples[-1]
        elapsed = last_at - first_at
        if elapsed < 5.0:                       # too short a window to mean anything
            return None
        calls = last_count - first_count
        if calls <= 0:
            return 0.0
        return 60.0 * calls / elapsed

    def reset(self) -> None:
        self._samples = []
