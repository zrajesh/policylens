"""How long a provider call may take and how often it is retried. A plain value; adapters enforce it."""

from dataclasses import dataclass

REQUEST_PATH_MAX_TIMEOUT_S = 2.0


@dataclass(frozen=True)
class RetryPolicy:
    timeout_s: float = REQUEST_PATH_MAX_TIMEOUT_S
    retries: int = 3
    base_delay_s: float = 0.1
    max_delay_s: float = 1.0
    # Budget for the whole call, attempts and waits included. None: only each attempt is bounded.
    deadline_s: float | None = None

    def __post_init__(self) -> None:
        if (
            self.timeout_s <= 0
            or self.retries < 0
            or self.base_delay_s <= 0
            or self.max_delay_s < self.base_delay_s
            or (self.deadline_s is not None and self.deadline_s <= 0)
        ):
            raise ValueError(f"invalid retry policy: {self}")

    def ceiling(self, retry_number: int) -> float:
        """Upper bound of the delay before retry `retry_number` (0-based): base * 2^n, capped."""
        return float(min(self.max_delay_s, self.base_delay_s * 2**retry_number))
