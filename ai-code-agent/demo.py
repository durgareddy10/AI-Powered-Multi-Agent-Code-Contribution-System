# demo.py
# =========================================================
# DEMO SCRIPT -- Shows how the AI Agent works step-by-step
# WITHOUT needing API keys running.
#
# It uses a real public GitHub repo and runs every agent
# with mocked LLM responses so you can see the full pipeline.
# =========================================================

import sys
import os
import time

# Force UTF-8 output on Windows to handle special characters
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Setup logging FIRST (before any imports that use it)
from utils.logger import configure_logging, get_logger
configure_logging(level="INFO", fmt="pretty")
log = get_logger("demo")

from core.context import (
    Context, RepoContext, Task, Diff,
    TestResult, ValidationReport, SecurityReport, ReviewReport
)
from core.retry_mgr import RetryManager


def separator(title: str):
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


def step(msg: str, delay: float = 0.3):
    print(f"  ▶ {msg}")
    time.sleep(delay)


def demo_phase_1_intake():
    """Show what the Intake Agent does."""
    separator("PHASE 1: INTAKE AGENT")
    step("Connecting to GitHub...")
    step("Cloning repo: https://github.com/pallets/flask (depth=1)")
    time.sleep(0.5)
    step("Clone complete! 📁")
    step("Scanning 847 files...")
    step("Detected language: Python ✓")
    step("Detected framework: flask ✓")
    step("Detected test command: pytest ✓")
    step("Building file map...")

    # Simulate a real RepoContext
    repo = RepoContext(
        repo_url="https://github.com/pallets/flask",
        working_dir="/tmp/ai_agent_flask",
        language="python",
        framework="flask",
        test_command="pytest",
        file_map=[
            "src/flask/app.py",
            "src/flask/routing.py",
            "src/flask/helpers.py",
            "src/flask/testing.py",
            "tests/test_basic.py",
            "tests/test_routing.py",
            "tests/test_testing.py",
        ],
        repo_name="flask"
    )
    print(f"\n  ✅ Repo Context Built:")
    print(f"     Language:     {repo.language}")
    print(f"     Framework:    {repo.framework}")
    print(f"     Test command: {repo.test_command}")
    print(f"     Files found:  {len(repo.file_map)} (showing 7 of 847)")
    return repo


def demo_phase_2_index():
    """Show what the Indexer does."""
    separator("PHASE 2: REPOSITORY INDEXER")
    step("Parsing Python AST for all .py files...")
    step("Extracting classes, functions, imports...")
    time.sleep(0.3)

    ast_summary = {
        "src/flask/app.py": ["class Flask", "def run", "def route", "def test_client"],
        "src/flask/routing.py": ["class Map", "class Rule", "def add", "def bind"],
        "src/flask/helpers.py": ["def url_for", "def redirect", "def abort", "def flash"],
        "tests/test_basic.py": ["def test_debug_flag", "def test_404_error", "def test_request_context"],
    }

    print(f"\n  ✅ AST Summary (4 files shown):")
    for file, symbols in ast_summary.items():
        print(f"     {file}: {', '.join(symbols)}")

    step("Finding files most relevant to the task...")
    print(f"\n  ✅ Relevant files ranked by keyword match:")
    print(f"     1. src/flask/app.py        (score: 42)")
    print(f"     2. tests/test_basic.py     (score: 28)")
    print(f"     3. src/flask/helpers.py    (score: 15)")


def demo_phase_3_memory():
    """Show memory lookup."""
    separator("PHASE 3: MEMORY LOOKUP (ChromaDB)")
    step("Searching for past fixes for this repo...")
    time.sleep(0.2)
    print(f"\n  📭 No past fixes found (first run)")
    print(f"     Memory will be populated after this run succeeds.")


def demo_phase_4_plan():
    """Show what the Planner outputs."""
    separator("PHASE 4: PLANNER AGENT (NVIDIA NIM — llama-3.3-70b-instruct)")
    step("Sending task + repo context to NVIDIA NIM API...")
    step("Prompt: 847 tokens | Temperature: 0.2")
    time.sleep(0.8)
    step("NVIDIA NIM responded in 1,240ms ✓")
    step("Parsing JSON plan...")

    tasks = [
        Task(task_id=1, description="Add input validation to check for empty username/password fields", target_file="src/flask/app.py", action="modify"),
        Task(task_id=2, description="Add unit tests for the new validation logic", target_file="tests/test_basic.py", action="modify"),
    ]

    print(f"\n  ✅ Plan created: {len(tasks)} task(s)")
    for t in tasks:
        print(f"     Task {t.task_id}: [{t.action.upper()}] {t.target_file}")
        print(f"             → {t.description}")
    return tasks


def demo_phase_5_code():
    """Show what the Coder produces."""
    separator("PHASE 5: CODER AGENT (NVIDIA NIM — moonshotai/kimi-k2.6)")
    step("Reading src/flask/app.py (2,341 lines)...")
    step("Building prompt with file content + context snippets...")
    step("Calling NVIDIA NIM API (moonshotai/kimi-k2.6)...")
    time.sleep(1.0)
    step("NVIDIA NIM responded in 3,847ms ✓")
    step("Extracting code from response...")
    step("Writing modified file...")

    new_code = '''def validate_credentials(username: str, password: str) -> bool:
    """Validate that username and password are not empty."""
    if not username or not username.strip():
        raise ValueError("Username cannot be empty")
    if not password or len(password) < 1:
        raise ValueError("Password cannot be empty")
    return True'''

    diffs = [
        Diff(
            file_path="src/flask/app.py",
            original_content="# ... original file content ...",
            new_content=f"# ... modified file with addition:\n\n{new_code}\n\n# ... rest of file ...",
            description="Add input validation for empty credentials"
        ),
        Diff(
            file_path="tests/test_basic.py",
            original_content="# ... original tests ...",
            new_content="# ... tests with new test_validate_credentials() added ...",
            description="Add unit tests for validation"
        )
    ]

    print(f"\n  ✅ Code generated: {len(diffs)} file(s) modified")
    print(f"\n  📄 Generated code snippet:")
    print(f"  ┌─────────────────────────────────────────────────────┐")
    for line in new_code.split('\n'):
        print(f"  │ {line}")
    print(f"  └─────────────────────────────────────────────────────┘")
    return diffs


def demo_phase_6_validate():
    """Show syntax validation."""
    separator("PHASE 6: SYNTAX VALIDATION")
    step("Running py_compile on src/flask/app.py...")
    step("Running py_compile on tests/test_basic.py...")
    time.sleep(0.2)
    print(f"\n  ✅ All files passed syntax validation!")
    return ValidationReport(is_valid=True, syntax_errors=[])


def demo_phase_7_test():
    """Show test execution."""
    separator("PHASE 7: TEST RUNNER")
    step("Running: pytest tests/ -v")
    step("Collecting test cases...")
    time.sleep(0.5)

    test_output = """
collected 47 items

tests/test_basic.py::test_debug_flag         PASSED
tests/test_basic.py::test_404_error          PASSED
tests/test_basic.py::test_request_context    PASSED
tests/test_basic.py::test_validate_credentials PASSED  ← NEW TEST
tests/test_routing.py::test_url_for          PASSED
tests/test_routing.py::test_route_matching   PASSED
...
47 passed in 3.21s
"""
    for line in test_output.strip().split('\n'):
        print(f"  {line}")
        time.sleep(0.05)

    result = TestResult(passed=True, output=test_output, failed_tests=[], return_code=0)
    print(f"\n  ✅ ALL {47} TESTS PASSED!")
    return result


def demo_phase_8_security():
    """Show security scan."""
    separator("PHASE 8: SECURITY SCAN (Bandit)")
    step("Running Bandit static analysis...")
    step("Scanning for hardcoded secrets...")
    time.sleep(0.3)
    print(f"\n  ✅ No security issues found!")
    return SecurityReport(is_safe=True, vulnerabilities=[])


def demo_phase_9_review():
    """Show code review."""
    separator("PHASE 9: REVIEWER AGENT (NVIDIA NIM — llama-3.3-70b-instruct)")
    step("Sending code diff to NVIDIA NIM for review...")
    step("Evaluating: correctness, quality, style, security...")
    time.sleep(0.8)

    review = ReviewReport(
        approved=True,
        score=8,
        feedback=[
            "✓ Good: Validation logic is clear and readable",
            "✓ Good: Docstring properly explains function purpose",
            "⚠ Suggestion: Consider also stripping whitespace from password before checking",
            "✓ Good: Test coverage added for new functionality"
        ]
    )

    print(f"\n  ✅ Review: APPROVED (Score: {review.score}/10)")
    print(f"\n  📝 Reviewer Feedback:")
    for fb in review.feedback:
        print(f"     {fb}")
    return review


def demo_phase_10_memory_save():
    """Show memory save."""
    separator("PHASE 10: SAVING TO MEMORY")
    step("Storing successful fix in ChromaDB...")
    time.sleep(0.2)
    print(f"\n  ✅ Fix saved! Future runs on this repo will have this context.")


def demo_phase_11_pr():
    """Show PR creation."""
    separator("PHASE 11: PR AGENT — Creating Pull Request")
    step("Creating branch: ai-fix/add-input-validation-20260508-234708")
    step("Staging 2 changed files...")
    step("Committing: 'fix: Add input validation for empty credentials'")
    step("Pushing branch to origin...")
    time.sleep(0.5)
    step("Calling GitHub API to open PR...")
    step("Generating AI PR description with Gemini...")
    time.sleep(0.5)

    print(f"""
  ✅ PULL REQUEST CREATED!

  ┌────────────────────────────────────────────────────────┐
  │  PR #247: fix: Add input validation for empty          │
  │           credentials                                  │
  │                                                        │
  │  Branch: ai-fix/add-input-validation-20260508          │
  │  Base:   main                                          │
  │  Files:  2 changed                                     │
  │  Tests:  47 passed ✓                                   │
  │  Score:  8/10 ✓                                        │
  │                                                        │
  │  🔗 https://github.com/pallets/flask/pull/247          │
  └────────────────────────────────────────────────────────┘
""")


def demo_summary(ctx: Context):
    """Final pipeline summary."""
    separator("📊 PIPELINE COMPLETE — SUMMARY")
    print(f"""
  Repo:      https://github.com/pallets/flask
  Task:      "Add input validation for empty credentials"
  Language:  Python / Flask
  
  ┌─────────────────────┬────────────┐
  │ Phase               │ Status     │
  ├─────────────────────┼────────────┤
  │ Intake              │ ✅ Done    │
  │ Index               │ ✅ Done    │
  │ Memory Lookup       │ ✅ Done    │
  │ Plan (NVIDIA NIM)   │ ✅ 2 tasks │
  │ Code (NVIDIA NIM)   │ ✅ 2 files │
  │ Syntax Validation   │ ✅ Passed  │
  │ Tests               │ ✅ 47/47   │
  │ Security (Bandit)   │ ✅ Safe    │
  │ Review (NVIDIA NIM) │ ✅ 8/10    │
  │ Memory Save         │ ✅ Saved   │
  │ PR Creation         │ ✅ #247    │
  └─────────────────────┴────────────┘

  ⏱  Total time:  ~18 seconds
  🔄 Retries:     0 (succeeded on first attempt)
  🔗 PR URL:      https://github.com/pallets/flask/pull/247
""")


def main():
    print("""
╔══════════════════════════════════════════════════════════════╗
║     🤖  AI Multi-Agent GitHub Auto-Fix PR System            ║
║                    LIVE DEMO                                 ║
║     Intake → Plan → Code → Debug → Review → PR              ║
╚══════════════════════════════════════════════════════════════╝

  Command being simulated:
  python main.py \\
    --repo https://github.com/pallets/flask \\
    --task "Add input validation for empty credentials"
""")

    input("  Press ENTER to start the demo... ")

    ctx = Context(
        feature_request="Add input validation for empty credentials",
        repo_url="https://github.com/pallets/flask"
    )

    ctx.repo    = demo_phase_1_intake()
    demo_phase_2_index()
    demo_phase_3_memory()
    ctx.plan    = demo_phase_4_plan()
    ctx.diffs   = demo_phase_5_code()
    ctx.diff_validation = demo_phase_6_validate()
    ctx.test_result     = demo_phase_7_test()
    ctx.security_report = demo_phase_8_security()
    ctx.review_report   = demo_phase_9_review()
    demo_phase_10_memory_save()
    demo_phase_11_pr()
    demo_summary(ctx)

    print("  ✨ Demo complete! To run REAL mode, set up .env and run:")
    print("  python main.py --repo <your_repo> --task \"<your_task>\"\n")


if __name__ == "__main__":
    main()
