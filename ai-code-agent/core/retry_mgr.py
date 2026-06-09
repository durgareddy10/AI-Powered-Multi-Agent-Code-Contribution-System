# core/retry_mgr.py
# Retry manager — decides what to do when a pipeline step fails.
# Rules: syntax → coder | test → debugger → coder | review → coder | security → debugger

from core.context import Context, RetryState
from utils.logger import get_logger

log = get_logger("retry_mgr")


class RetryManager:
    """
    Manages the self-correction loop.
    Call `should_retry()` after each quality gate.
    """

    def __init__(self, ctx: Context):
        self.ctx = ctx

    @property
    def state(self) -> RetryState:
        return self.ctx.retry_strategy

    def record_failure(self, reason: str):
        """
        Record a failure and increment attempt counter.
        reason: "syntax" | "test" | "security" | "review"
        """
        self.state.current_attempt += 1
        self.state.last_failure_reason = reason

        # Routing logic
        if reason == "syntax":
            self.state.route_to = "coder"
        elif reason == "test":
            self.state.route_to = "debugger"
        elif reason == "security":
            self.state.route_to = "debugger"
        elif reason == "review":
            self.state.route_to = "coder"
        else:
            self.state.route_to = "coder"

        log.warning(
            f"Failure recorded",
            extra={
                "reason": reason,
                "attempt": self.state.current_attempt,
                "route_to": self.state.route_to,
                "remaining": self.state.max_attempts - self.state.current_attempt,
            }
        )

    def should_retry(self) -> bool:
        """Returns True if we have retries left."""
        can = self.state.current_attempt < self.state.max_attempts
        if not can:
            log.error(
                "Max retries exhausted — pipeline will stop",
                extra={"attempts": self.state.current_attempt}
            )
        return can

    def is_exhausted(self) -> bool:
        return self.state.current_attempt >= self.state.max_attempts

    def reset(self):
        """Reset for a fresh attempt (used between tasks)."""
        self.state.current_attempt = 0
        self.state.last_failure_reason = None
        self.state.route_to = "coder"
