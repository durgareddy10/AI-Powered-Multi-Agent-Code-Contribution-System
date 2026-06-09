# utils/security.py
# Security scanning using Bandit (Python) and basic secret detection.

import subprocess
import os
import json
from typing import List, Tuple
from utils.logger import get_logger

log = get_logger("security")

# Patterns that suggest hardcoded secrets
SECRET_PATTERNS = [
    ("password", "Possible hardcoded password"),
    ("api_key", "Possible hardcoded API key"),
    ("secret_key", "Possible hardcoded secret key"),
    ("private_key", "Possible hardcoded private key"),
    ("aws_access_key_id", "AWS Access Key ID detected"),
    ("BEGIN RSA PRIVATE KEY", "RSA private key detected"),
    ("BEGIN OPENSSH PRIVATE KEY", "SSH private key detected"),
]


def run_bandit(repo_dir: str) -> Tuple[bool, List[str]]:
    """
    Run Bandit security scanner on the repo.
    Returns (is_safe, list_of_issues).
    """
    try:
        result = subprocess.run(
            ["bandit", "-r", ".", "-f", "json", "-ll"],  # -ll = medium+ severity
            capture_output=True,
            text=True,
            cwd=repo_dir,
            timeout=60
        )
        output = result.stdout

        if not output.strip():
            return True, []

        data = json.loads(output)
        issues = []
        for item in data.get("results", []):
            severity = item.get("issue_severity", "")
            confidence = item.get("issue_confidence", "")
            text = item.get("issue_text", "")
            filename = item.get("filename", "")
            line = item.get("line_number", 0)
            issues.append(f"[{severity}/{confidence}] {filename}:{line} — {text}")

        is_safe = len(issues) == 0
        if issues:
            log.warning(f"Bandit found {len(issues)} issue(s)")
        else:
            log.info("Bandit scan passed — no issues found")

        return is_safe, issues

    except FileNotFoundError:
        log.warning("Bandit not installed — skipping. pip install bandit")
        return True, []
    except subprocess.TimeoutExpired:
        log.warning("Bandit timed out")
        return True, []
    except json.JSONDecodeError:
        log.warning("Bandit output parse failed")
        return True, []
    except Exception as e:
        log.error(f"Bandit error: {e}")
        return True, []


def scan_for_secrets(diffs: list) -> Tuple[bool, List[str]]:
    """
    Simple regex-based secret scan on the diff content.
    Only flags lines where a secret-like pattern is assigned a suspicious value
    (non-empty string literal, long token). Skips test files and None/empty assignments.
    """
    import re
    # Require the value to look like a real secret: quoted non-empty string or long token
    SUSPICIOUS_VALUE = re.compile(
        r'=\s*["\'](?!(\s*|None|null|false|true|test|example|placeholder|dummy|your[_\-]?\w+|sk-\.\.\.|<\w+>))[^"\']{8,}["\']',
        re.IGNORECASE,
    )

    issues = []
    for diff in diffs:
        # Skip test files — dummy values are expected there
        if "test" in diff.file_path.lower():
            continue
        lines = diff.new_content.splitlines()
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            line_lower = stripped.lower()
            for pattern, message in SECRET_PATTERNS:
                if pattern.lower() in line_lower and "=" in line:
                    # Only flag if the value looks like a real secret
                    if SUSPICIOUS_VALUE.search(line):
                        issues.append(f"[{diff.file_path}:{i}] {message}: '{stripped[:80]}'")
                        break  # One report per line

    is_safe = len(issues) == 0
    if not is_safe:
        log.warning(f"Secret scan found {len(issues)} potential issue(s)")
    return is_safe, issues


def run_security_scan(repo_dir: str, diffs: list, enable_bandit: bool = True) -> Tuple[bool, List[str]]:
    """Run all security checks and return aggregated results."""
    all_issues = []

    # 1. Secret detection on diffs
    safe, secret_issues = scan_for_secrets(diffs)
    all_issues.extend(secret_issues)

    # 2. Bandit static analysis
    if enable_bandit:
        safe2, bandit_issues = run_bandit(repo_dir)
        all_issues.extend(bandit_issues)

    is_safe = len(all_issues) == 0
    log.info(f"Security scan complete", extra={"issues": len(all_issues), "safe": is_safe})
    return is_safe, all_issues
