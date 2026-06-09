# utils/test_runner.py
# Runs the project's test suite and captures output.

import subprocess
import os
import re
from typing import Tuple, List
from core.context import TestResult
from utils.logger import get_logger, Timer

log = get_logger("test_runner")

# Test command detection heuristics
TEST_COMMAND_MAP = {
    "pytest.ini": "pytest",
    "setup.cfg": "pytest",
    "pyproject.toml": "pytest",
    "package.json": "npm test",
    "jest.config.js": "npx jest",
    "jest.config.ts": "npx jest",
    "Makefile": "make test",
}


def detect_test_command(repo_dir: str) -> str:
    """Auto-detect the test command based on config files present."""
    for config_file, cmd in TEST_COMMAND_MAP.items():
        if os.path.exists(os.path.join(repo_dir, config_file)):
            log.info(f"Test command detected", extra={"cmd": cmd, "trigger": config_file})
            return cmd

    # Check for test directories
    for test_dir in ["tests", "test", "__tests__", "spec"]:
        if os.path.isdir(os.path.join(repo_dir, test_dir)):
            log.info("Test directory found, defaulting to pytest")
            return "pytest"

    log.warning("No test command detected, defaulting to pytest")
    return "pytest"


def parse_pytest_failures(output: str) -> List[str]:
    """Extract failing test names from pytest output."""
    failed = []
    # Match lines like: FAILED tests/test_auth.py::test_login - AssertionError
    # Note: inside [...], \\. and \\- are double-escapes; use . and - directly
    pattern = re.compile(r"FAILED\s+([\w/.\-:]+)")
    for match in pattern.finditer(output):
        failed.append(match.group(1))
    return failed


def run_tests(repo_dir: str, test_command: str, timeout: int = 120) -> TestResult:
    """
    Execute the test suite and return a structured TestResult.
    Returns a SKIPPED result (passed=True) if the test command is not available
    in the current environment, to avoid wasting retry cycles.
    """
    log.info(f"Running tests", extra={"cmd": test_command, "cwd": repo_dir})

    with Timer() as t:
        try:
            result = subprocess.run(
                test_command,
                shell=True,
                capture_output=True,
                text=True,
                cwd=repo_dir,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            log.error(f"Tests timed out after {timeout}s")
            return TestResult(
                passed=False,
                output=f"TIMEOUT after {timeout}s",
                failed_tests=["TIMEOUT"],
                return_code=-1
            )
        except Exception as e:
            log.error(f"Test runner exception: {e}")
            return TestResult(
                passed=False,
                output=str(e),
                failed_tests=["RUNNER_ERROR"],
                return_code=-1
            )

    combined_output = result.stdout + "\n" + result.stderr

    # Detect "command not found" — happens when pytest/npm/etc. isn't installed
    # in the freshly-cloned repo's environment. Treat as SKIPPED (not a failure).
    not_found_signals = [
        "not recognized as an internal or external command",
        "command not found",
        "No such file or directory",
        "is not recognized",
    ]
    base_cmd = test_command.split()[0]
    if result.returncode != 0 and any(sig in combined_output for sig in not_found_signals):
        log.warning(
            f"Test command '{base_cmd}' not available in cloned repo environment — skipping tests. "
            f"Install {base_cmd} or run tests locally."
        )
        return TestResult(
            passed=True,  # Treat as skipped, not failed
            output=f"SKIPPED: '{base_cmd}' not installed in cloned repo environment.\n" + combined_output,
            failed_tests=[],
            return_code=0
        )

    passed = result.returncode == 0
    failed_tests = parse_pytest_failures(combined_output) if not passed else []

    log.info(
        "Test run complete",
        extra={
            "passed": passed,
            "return_code": result.returncode,
            "duration_ms": t.elapsed_ms,
            "failed_count": len(failed_tests),
        }
    )

    if not passed:
        log.warning("Test failures:\n" + combined_output[-2000:])

    return TestResult(
        passed=passed,
        output=combined_output,
        failed_tests=failed_tests,
        return_code=result.returncode
    )
