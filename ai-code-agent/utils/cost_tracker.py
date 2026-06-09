# utils/cost_tracker.py
# Feature 8: Cost Estimator
# Tracks token usage and API cost per pipeline phase.
# Provides a summary report at the end of a run.

from dataclasses import dataclass, field
from typing import Dict, List
from utils.logger import get_logger

log = get_logger("cost_tracker")

# ── Rough pricing per 1M tokens (USD) as of May 2026 ──────────────────
# These are approximate — update if provider pricing changes.
_PRICING: Dict[str, Dict[str, float]] = {
    "nvidia-nim-llama-3.3-70b": {"input": 0.59, "output": 0.59},   # $/1M tokens
    "nvidia-nim-kimi-k2.6":     {"input": 1.00, "output": 3.00},
    "groq-llama-3.1-8b":        {"input": 0.05, "output": 0.08},
    "openrouter":               {"input": 0.00, "output": 0.00},   # free tier
}

# Chars-per-token approximation (conservative)
_CHARS_PER_TOKEN = 4


@dataclass
class PhaseUsage:
    phase: str
    model_key: str
    input_chars: int = 0
    output_chars: int = 0

    @property
    def input_tokens(self) -> int:
        return self.input_chars // _CHARS_PER_TOKEN

    @property
    def output_tokens(self) -> int:
        return self.output_chars // _CHARS_PER_TOKEN

    @property
    def cost_usd(self) -> float:
        pricing = _PRICING.get(self.model_key, {"input": 0.0, "output": 0.0})
        return (
            self.input_tokens * pricing["input"]
            + self.output_tokens * pricing["output"]
        ) / 1_000_000

    def to_dict(self) -> dict:
        return {
            "phase": self.phase,
            "model": self.model_key,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": round(self.cost_usd, 6),
        }


@dataclass
class CostTracker:
    """
    Accumulate per-phase token usage then produce a full cost report.
    Attach one instance to Context.cost_tracker at pipeline start.
    """
    phases: List[PhaseUsage] = field(default_factory=list)

    def record(
        self,
        phase: str,
        model_key: str,
        input_chars: int,
        output_chars: int,
    ) -> None:
        """Record usage for a single LLM call."""
        usage = PhaseUsage(
            phase=phase,
            model_key=model_key,
            input_chars=input_chars,
            output_chars=output_chars,
        )
        self.phases.append(usage)
        log.debug(
            f"Cost recorded",
            extra={
                "phase": phase,
                "in_tok": usage.input_tokens,
                "out_tok": usage.output_tokens,
                "usd": usage.cost_usd,
            },
        )

    @property
    def total_tokens(self) -> int:
        return sum(p.input_tokens + p.output_tokens for p in self.phases)

    @property
    def total_cost_usd(self) -> float:
        return sum(p.cost_usd for p in self.phases)

    def summary(self) -> dict:
        """Return a serialisable summary suitable for the UI."""
        return {
            "phases": [p.to_dict() for p in self.phases],
            "total_tokens": self.total_tokens,
            "total_cost_usd": round(self.total_cost_usd, 6),
        }

    def pretty_print(self) -> str:
        """Return a human-readable cost table."""
        lines = [
            "=" * 55,
            f"{'Phase':<22} {'Model':<20} {'Tokens':>8} {'Cost $':>8}",
            "-" * 55,
        ]
        for p in self.phases:
            tok = p.input_tokens + p.output_tokens
            lines.append(
                f"{p.phase:<22} {p.model_key:<20} {tok:>8,} {p.cost_usd:>8.5f}"
            )
        lines.append("=" * 55)
        lines.append(
            f"{'TOTAL':<22} {'':<20} {self.total_tokens:>8,} {self.total_cost_usd:>8.5f}"
        )
        return "\n".join(lines)
