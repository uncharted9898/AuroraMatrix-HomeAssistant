"""Backoff-based helper for one-time capability probes."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class BackoffProbe:
    """Track probe retries with minimum interval and exhaustion semantics."""

    max_attempts: int = 3
    min_interval_s: float = 60.0
    attempts: int = 0
    last_attempt_monotonic: float | None = None
    succeeded: bool = False
    exhausted: bool = False

    def should_attempt(self, now: float) -> bool:
        """Return whether another probe attempt should be issued at ``now``."""
        if self.succeeded or self.exhausted or self.attempts >= self.max_attempts:
            return False
        if self.last_attempt_monotonic is None:
            return True
        return (now - self.last_attempt_monotonic) >= self.min_interval_s

    def record_attempt(self, now: float) -> None:
        """Record a probe attempt timestamp and increment attempt count."""
        self.attempts += 1
        self.last_attempt_monotonic = now

    def record_success(self) -> None:
        """Mark probe as successful so no further attempts are made."""
        self.succeeded = True
        self.exhausted = False

    def record_failure(self) -> None:
        """Record a failed attempt and exhaust probing when max attempts reached."""
        if self.attempts >= self.max_attempts:
            self.exhausted = True
