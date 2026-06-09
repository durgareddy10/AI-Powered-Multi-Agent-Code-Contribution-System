# tests/test_pipeline.py
# Integration and unit tests for the AI Code Agent pipeline.

import os
import sys
import tempfile
import pytest

# Ensure project root is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# UNIT TESTS: Context
# ============================================================

class TestContext:
    def test_context_creation(self):
        from core.context import Context
        ctx = Context(feature_request="Fix auth bug", repo_url="https://github.com/test/repo")
        assert ctx.feature_request == "Fix auth bug"
        assert ctx.repo_url == "https://github.com/test/repo"
        assert ctx.plan == []
        assert ctx.diffs == []

    def test_context_is_ready_for_pr_false_by_default(self):
        from core.context import Context
        ctx = Context(feature_request="Fix auth bug", repo_url="https://github.com/test/repo")
        assert ctx.is_ready_for_pr() is False

    def test_context_summary(self):
        from core.context import Context
        ctx = Context(feature_request="Fix auth bug", repo_url="https://github.com/test/repo")
        summary = ctx.summary()
        assert "Tasks=0" in summary
        assert "Diffs=0" in summary

    def test_retry_state_defaults(self):
        from core.context import RetryState
        rs = RetryState()
        assert rs.current_attempt == 0
        assert rs.max_attempts == 3
        assert rs.route_to == "coder"


# ============================================================
# UNIT TESTS: Retry Manager
# ============================================================

class TestRetryManager:
    def _make_ctx(self):
        from core.context import Context
        return Context(feature_request="test", repo_url="https://github.com/t/r")

    def test_should_retry_initially(self):
        from core.retry_mgr import RetryManager
        ctx = self._make_ctx()
        rm = RetryManager(ctx)
        assert rm.should_retry() is True

    def test_exhaust_retries(self):
        from core.retry_mgr import RetryManager
        ctx = self._make_ctx()
        rm = RetryManager(ctx)
        rm.record_failure("test")
        rm.record_failure("test")
        rm.record_failure("test")
        assert rm.is_exhausted() is True
        assert rm.should_retry() is False

    def test_routing_syntax(self):
        from core.retry_mgr import RetryManager
        ctx = self._make_ctx()
        rm = RetryManager(ctx)
        rm.record_failure("syntax")
        assert ctx.retry_strategy.route_to == "coder"

    def test_routing_test(self):
        from core.retry_mgr import RetryManager
        ctx = self._make_ctx()
        rm = RetryManager(ctx)
        rm.record_failure("test")
        assert ctx.retry_strategy.route_to == "debugger"

    def test_routing_security(self):
        from core.retry_mgr import RetryManager
        ctx = self._make_ctx()
        rm = RetryManager(ctx)
        rm.record_failure("security")
        assert ctx.retry_strategy.route_to == "debugger"

    def test_reset(self):
        from core.retry_mgr import RetryManager
        ctx = self._make_ctx()
        rm = RetryManager(ctx)
        rm.record_failure("test")
        rm.reset()
        assert ctx.retry_strategy.current_attempt == 0
        assert ctx.retry_strategy.last_failure_reason is None


# ============================================================
# UNIT TESTS: Validator
# ============================================================

class TestValidator:
    def test_valid_python(self):
        from utils.validator import validate_python_syntax
        valid, err = validate_python_syntax("x = 1\nprint(x)\n")
        assert valid is True
        assert err == ""

    def test_invalid_python(self):
        from utils.validator import validate_python_syntax
        valid, err = validate_python_syntax("def foo(\n    # missing closing paren")
        assert valid is False
        assert err != ""

    def test_valid_js(self):
        from utils.validator import validate_javascript_syntax
        valid, err = validate_javascript_syntax("function foo() { return 42; }")
        assert valid is True

    def test_empty_diffs(self):
        from utils.validator import validate_diff
        valid, errors = validate_diff([])
        assert valid is True
        assert errors == []

    def test_diff_with_valid_python(self):
        from utils.validator import validate_diff
        from core.context import Diff
        diff = Diff(
            file_path="main.py",
            original_content="",
            new_content="def hello():\n    return 'world'\n"
        )
        valid, errors = validate_diff([diff])
        assert valid is True
        assert len(errors) == 0

    def test_diff_with_invalid_python(self):
        from utils.validator import validate_diff
        from core.context import Diff
        diff = Diff(
            file_path="broken.py",
            original_content="",
            new_content="def foo(\n    # unclosed"
        )
        valid, errors = validate_diff([diff])
        assert valid is False
        assert len(errors) > 0


# ============================================================
# UNIT TESTS: Indexer
# ============================================================

class TestIndexer:
    def test_build_file_map(self, tmp_path):
        from utils.indexer import build_file_map

        # Create test files
        (tmp_path / "main.py").write_text("print('hello')")
        (tmp_path / "utils.py").write_text("def helper(): pass")
        (tmp_path / "__pycache__").mkdir()
        (tmp_path / "__pycache__" / "main.cpython-311.pyc").write_bytes(b"")
        (tmp_path / "README.md").write_text("# Test")

        files = build_file_map(str(tmp_path))
        paths = [f for f in files]

        assert "main.py" in paths
        assert "utils.py" in paths
        assert "README.md" in paths
        # __pycache__ should be excluded
        assert not any("__pycache__" in p for p in paths)

    def test_extract_python_symbols(self, tmp_path):
        from utils.indexer import extract_python_symbols

        test_file = tmp_path / "test_module.py"
        test_file.write_text("""
class MyClass:
    pass

def my_function():
    pass

async def async_func():
    pass
""")
        symbols = extract_python_symbols(str(test_file))
        assert "class MyClass" in symbols
        assert "def my_function" in symbols
        assert "async def async_func" in symbols

    def test_get_relevant_files(self, tmp_path):
        from utils.indexer import get_relevant_files

        (tmp_path / "auth.py").write_text("def authenticate(user, password): pass")
        (tmp_path / "models.py").write_text("class User: name = 'test'")
        (tmp_path / "utils.py").write_text("def format_date(): pass")

        files = ["auth.py", "models.py", "utils.py"]
        results = get_relevant_files(str(tmp_path), files, keywords=["authenticate", "auth"])

        assert len(results) > 0
        assert results[0]["path"] == "auth.py"  # Most relevant first


# ============================================================
# UNIT TESTS: Test Runner
# ============================================================

class TestTestRunner:
    def test_detect_test_command_pytest(self, tmp_path):
        from utils.test_runner import detect_test_command

        (tmp_path / "pytest.ini").write_text("[pytest]")
        cmd = detect_test_command(str(tmp_path))
        assert cmd == "pytest"

    def test_detect_test_command_npm(self, tmp_path):
        from utils.test_runner import detect_test_command

        (tmp_path / "package.json").write_text('{"scripts": {"test": "jest"}}')
        cmd = detect_test_command(str(tmp_path))
        assert cmd == "npm test"

    def test_detect_test_command_default(self, tmp_path):
        from utils.test_runner import detect_test_command

        # No config files
        cmd = detect_test_command(str(tmp_path))
        assert cmd == "pytest"  # Default

    def test_parse_pytest_failures(self):
        from utils.test_runner import parse_pytest_failures

        output = """
FAILED tests/test_auth.py::test_login - AssertionError: assert False
FAILED tests/test_models.py::test_user_creation - TypeError: ...
1 passed, 2 failed
"""
        failures = parse_pytest_failures(output)
        assert "tests/test_auth.py::test_login" in failures
        assert "tests/test_models.py::test_user_creation" in failures


# ============================================================
# UNIT TESTS: Logger
# ============================================================

class TestLogger:
    def test_get_logger(self):
        from utils.logger import get_logger
        log = get_logger("test_agent")
        assert log is not None
        assert log.name == "test_agent"

    def test_get_logger_singleton(self):
        from utils.logger import get_logger
        log1 = get_logger("same_agent")
        log2 = get_logger("same_agent")
        assert log1 is log2  # Same instance

    def test_timer(self):
        import time
        from utils.logger import Timer

        with Timer() as t:
            time.sleep(0.01)

        assert t.elapsed_ms >= 10
        assert t.elapsed_ms < 1000

    def test_timer_access_during_run(self):
        import time
        from utils.logger import Timer

        with Timer() as t:
            time.sleep(0.01)
            # Accessing during the block should work now (Feature fix)
            ms = t.elapsed_ms
            assert ms >= 10
            assert ms < 500

        # After block should also work
        assert t.elapsed_ms >= ms


# ============================================================
# INTEGRATION TEST: Full pipeline dry run (requires no API keys)
# ============================================================

class TestIntegrationDryRun:
    """
    These tests verify the pipeline structure works end-to-end
    using mocked agents. No API keys required.
    """

    def test_context_flows_through_pipeline_stages(self):
        """Verify context object can hold all pipeline outputs."""
        from core.context import (
            Context, RepoContext, Task, Diff, TestResult,
            ValidationReport, SecurityReport, ReviewReport
        )

        ctx = Context(feature_request="Add health endpoint", repo_url="https://github.com/test/repo")

        # Simulate intake
        ctx.repo = RepoContext(
            repo_url="https://github.com/test/repo",
            working_dir="/tmp/test",
            language="python",
            framework="fastapi",
            test_command="pytest",
            file_map=["main.py", "tests/test_main.py"],
            repo_name="repo"
        )

        # Simulate planner
        ctx.plan = [
            Task(task_id=1, description="Add /health route", target_file="main.py", action="modify")
        ]

        # Simulate coder
        ctx.diffs = [
            Diff(file_path="main.py", original_content="", new_content="def health(): return 200")
        ]

        # Simulate validation
        ctx.diff_validation = ValidationReport(is_valid=True, syntax_errors=[])

        # Simulate test
        ctx.test_result = TestResult(passed=True, output="1 passed", failed_tests=[])

        # Simulate security
        ctx.security_report = SecurityReport(is_safe=True, vulnerabilities=[])

        # Simulate review
        ctx.review_report = ReviewReport(approved=True, feedback=[], score=9)

        # Verify ready for PR
        assert ctx.is_ready_for_pr() is True
        assert "Tasks=1" in ctx.summary()
        assert "Diffs=1" in ctx.summary()
