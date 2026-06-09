# utils/issue_reader.py
# Feature 1: Issue Auto-Triage
# Reads a GitHub Issue URL and extracts a structured task description
# using the GitHub REST API. Falls back gracefully if the URL is not an issue.

import re
from typing import Optional
from utils.logger import get_logger

log = get_logger("issue_reader")

try:
    from github import Github, Auth as GithubAuth
    GITHUB_AVAILABLE = True
except ImportError:
    GITHUB_AVAILABLE = False


def is_github_issue_url(url: str) -> bool:
    """Return True if the URL looks like a GitHub issue URL."""
    return bool(re.match(
        r'https?://github\.com/[^/]+/[^/]+/issues/\d+',
        url.strip()
    ))


def extract_task_from_issue(issue_url: str, github_token: str) -> Optional[str]:
    """
    Fetch a GitHub issue and build a rich task description from it.

    Returns a formatted string like:
        Issue #42: Fix login bug
        ---
        Description: ...
        Comments: ...

    Returns None on failure (caller uses original task string).
    """
    if not GITHUB_AVAILABLE:
        log.warning("PyGithub not installed — cannot auto-triage issue")
        return None

    # Parse owner/repo/number from URL
    match = re.search(
        r'github\.com/([^/]+)/([^/]+)/issues/(\d+)',
        issue_url.strip()
    )
    if not match:
        log.warning(f"Cannot parse issue URL: {issue_url}")
        return None

    owner, repo_name, issue_num = match.group(1), match.group(2), int(match.group(3))

    try:
        gh = Github(auth=GithubAuth.Token(github_token)) if github_token else Github()
        repo = gh.get_repo(f"{owner}/{repo_name}")
        issue = repo.get_issue(issue_num)

        lines = [
            f"Issue #{issue.number}: {issue.title}",
            "---",
        ]

        if issue.body:
            body = issue.body.strip()[:2000]  # Cap to avoid oversized prompts
            lines.append(f"Description:\n{body}")

        # Fetch top 3 comments for extra context
        comments = list(issue.get_comments())[:3]
        if comments:
            lines.append("\nKey comments:")
            for c in comments:
                lines.append(f"  @{c.user.login}: {c.body.strip()[:400]}")

        if issue.labels:
            label_names = [lbl.name for lbl in issue.labels]
            lines.append(f"\nLabels: {', '.join(label_names)}")

        task_text = "\n".join(lines)
        log.info(
            "Issue auto-triaged",
            extra={"issue": issue.number, "title": issue.title, "comments": len(comments)}
        )
        return task_text

    except Exception as e:
        log.warning(f"Issue fetch failed (non-fatal): {e}")
        return None
