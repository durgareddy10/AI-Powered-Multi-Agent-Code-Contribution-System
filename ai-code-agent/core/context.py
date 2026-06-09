# core/context.py
# PURPOSE: The "baton" passed between every agent. One Context object is
# created at pipeline start and every agent reads from / writes to it.

from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any


@dataclass
class RepoContext:
    """Filled by Intake Agent."""
    repo_url: str
    working_dir: str
    language: str
    framework: str
    test_command: str
    file_map: List[str] = field(default_factory=list)
    repo_name: str = ""


@dataclass
class Task:
    """One atomic unit of work from the Planner."""
    task_id: int
    description: str
    target_file: str
    action: str  # "create" | "modify" | "delete"


@dataclass
class Diff:
    """Code changes for a single file."""
    file_path: str
    original_content: str
    new_content: str
    description: str = ""


@dataclass
class TestResult:
    """Output of the test runner."""
    passed: bool
    output: str
    failed_tests: List[str] = field(default_factory=list)
    return_code: int = 0


@dataclass
class CodeIndex:
    """Repo structure knowledge for Planner/Coder."""
    ast_summary: Dict[str, Any] = field(default_factory=dict)
    relevant_snippets: List[Dict] = field(default_factory=list)       # primary files
    related_snippets: List[Dict] = field(default_factory=list)        # Feature 3: imported/test/config files


@dataclass
class MemoryContext:
    """Knowledge from past runs."""
    past_fixes: List[str] = field(default_factory=list)
    repo_conventions: List[str] = field(default_factory=list)


@dataclass
class ValidationReport:
    """Syntax validation result."""
    is_valid: bool = True
    syntax_errors: List[str] = field(default_factory=list)


@dataclass
class SecurityReport:
    """Security scan result."""
    is_safe: bool = True
    vulnerabilities: List[str] = field(default_factory=list)


@dataclass
class ReviewReport:
    """LLM code review result."""
    approved: bool = True
    feedback: List[str] = field(default_factory=list)
    score: int = 10


@dataclass
class RetryState:
    """Retry loop tracker."""
    current_attempt: int = 0
    max_attempts: int = 3
    last_failure_reason: Optional[str] = None
    route_to: str = "coder"
    # Feature 4: Partial retry — only recode files that failed
    failed_files: List[str] = field(default_factory=list)


@dataclass
class Context:
    """Single source of truth for one full pipeline run."""

    # Required at creation
    feature_request: str
    repo_url: str

    # Filled by PromptOptimizerAgent (Phase 0 — before Planner)
    # Keys: optimized_task, relevant_files, constraints, execution_strategy
    optimized_prompt: Dict[str, Any] = field(default_factory=dict)

    # Filled by Intake
    repo: Optional[RepoContext] = None

    # Filled by Planner
    plan: List[Task] = field(default_factory=list)

    # Filled by Coder
    diffs: List[Diff] = field(default_factory=list)

    # Filled by Test Runner
    test_result: Optional[TestResult] = None

    # Filled by Debugger
    debug_plan: Dict[str, str] = field(default_factory=dict)

    # Filled by PR Agent
    pr_url: Optional[str] = None
    branch_name: Optional[str] = None

    # Supporting data
    code_index: CodeIndex = field(default_factory=CodeIndex)
    memory: MemoryContext = field(default_factory=MemoryContext)
    diff_validation: ValidationReport = field(default_factory=ValidationReport)
    security_report: SecurityReport = field(default_factory=SecurityReport)
    review_report: ReviewReport = field(default_factory=ReviewReport)
    retry_strategy: RetryState = field(default_factory=RetryState)

    # Pipeline error tracking
    errors: List[str] = field(default_factory=list)

    # ── New feature fields ────────────────────────────────────────
    # Feature 6: Repo Onboarding Summary
    repo_onboarding: Optional[str] = None

    # Feature 7: Diff Preview / human gate
    # True = user approved the diff; None = not yet reviewed; False = rejected
    diff_approved: Optional[bool] = None

    # Feature 8: Cost Estimator
    # Attached at pipeline start by Orchestrator
    cost_tracker: Optional[Any] = None

    def is_ready_for_pr(self) -> bool:
        """True only if all quality gates passed."""
        return (
            self.diff_validation.is_valid
            and self.test_result is not None
            and self.test_result.passed
            and self.security_report.is_safe
            and self.review_report.approved
        )

    def summary(self) -> str:
        """Human-readable one-line pipeline status."""
        tasks = len(self.plan)
        diffs = len(self.diffs)
        tests_ok = self.test_result.passed if self.test_result else "pending"
        secure = self.security_report.is_safe
        reviewed = self.review_report.approved
        attempt = self.retry_strategy.current_attempt
        return (
            f"Tasks={tasks} | Diffs={diffs} | Tests={tests_ok} | "
            f"Secure={secure} | Reviewed={reviewed} | Attempt={attempt}"
        )
