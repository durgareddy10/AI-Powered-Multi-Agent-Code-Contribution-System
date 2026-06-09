# agents/intake.py
# Intake Agent — clones repo, inspects structure, detects language/framework/test command.

import os
import shutil
import tempfile
from typing import Optional
from git import Repo, GitCommandError
from core.context import Context, RepoContext
from utils.indexer import build_file_map
from utils.test_runner import detect_test_command
from utils.logger import get_logger, Timer

log = get_logger("intake")


def detect_language(file_map: list) -> str:
    """Detect primary language by file extension frequency."""
    ext_count: dict = {}
    for f in file_map:
        _, ext = os.path.splitext(f)
        if ext:
            ext_count[ext] = ext_count.get(ext, 0) + 1

    LANG_MAP = {
        ".py": "python", ".js": "javascript", ".ts": "typescript",
        ".java": "java", ".go": "go", ".rb": "ruby", ".rs": "rust",
        ".cpp": "cpp", ".c": "c", ".cs": "csharp", ".php": "php",
    }
    # Sort by count
    sorted_exts = sorted(ext_count.items(), key=lambda x: x[1], reverse=True)
    for ext, _ in sorted_exts:
        if ext in LANG_MAP:
            return LANG_MAP[ext]
    return "unknown"


def detect_framework_from_files(repo_dir: str, file_map: list) -> str:
    """Simple framework detection from config files."""
    checks = {
        "fastapi": ["requirements.txt", "pyproject.toml"],
        "django": ["manage.py", "settings.py"],
        "flask": ["app.py", "wsgi.py"],
        "react": ["package.json"],
        "nextjs": ["next.config.js", "next.config.ts"],
        "express": ["package.json"],
        "spring": ["pom.xml", "build.gradle"],
        "rails": ["Gemfile", "config/routes.rb"],
    }

    files_lower = [f.lower() for f in file_map]

    # Check package.json content for JS framework
    pkg_path = os.path.join(repo_dir, "package.json")
    if os.path.exists(pkg_path):
        try:
            import json
            with open(pkg_path) as f:
                pkg = json.load(f)
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            if "next" in deps:
                return "nextjs"
            if "react" in deps:
                return "react"
            if "express" in deps:
                return "express"
            if "vue" in deps:
                return "vue"
        except Exception:
            pass

    for framework, indicators in checks.items():
        for indicator in indicators:
            if indicator.lower() in files_lower:
                # Verify content for ambiguous ones
                if framework in ("django", "fastapi", "flask"):
                    req_path = os.path.join(repo_dir, "requirements.txt")
                    if os.path.exists(req_path):
                        try:
                            content = open(req_path).read().lower()
                            if framework in content:
                                return framework
                        except Exception:
                            pass
                elif os.path.exists(os.path.join(repo_dir, indicator)):
                    return framework

    return "generic"


class IntakeAgent:
    """
    Clones the GitHub repository and builds the initial context.
    """

    def __init__(self, work_dir: Optional[str] = None):
        """
        Args:
            work_dir: Directory to clone into. If None, uses a temp directory.
        """
        self.work_dir = work_dir or tempfile.mkdtemp(prefix="ai_agent_")

    def run(self, ctx: Context) -> Context:
        """
        Clone the repository and populate ctx.repo.
        """
        log.info("=== INTAKE AGENT STARTED ===", extra={"repo": ctx.repo_url})

        # Determine clone target
        repo_name = ctx.repo_url.rstrip("/").split("/")[-1]
        if repo_name.endswith(".git"):
            repo_name = repo_name[:-4]

        clone_dir = os.path.join(self.work_dir, repo_name)

        # Remove existing clone if present
        if os.path.exists(clone_dir):
            log.info(f"Removing existing clone at {clone_dir}")
            shutil.rmtree(clone_dir, ignore_errors=True)

        # Clone
        log.info(f"Cloning repo", extra={"url": ctx.repo_url, "target": clone_dir})
        with Timer() as t:
            try:
                git_repo = Repo.clone_from(ctx.repo_url, clone_dir, depth=1)
                log.info(f"Clone complete", extra={"duration_ms": t.elapsed_ms})
            except GitCommandError as e:
                log.error(f"Git clone failed: {e}")
                ctx.errors.append(f"Git clone failed: {e}")
                raise

        # Build file map
        file_map = build_file_map(clone_dir)

        # Detect language, framework, test command
        language = detect_language(file_map)
        framework = detect_framework_from_files(clone_dir, file_map)
        test_command = detect_test_command(clone_dir)

        log.info(
            "Repo inspection complete",
            extra={
                "language": language,
                "framework": framework,
                "test_command": test_command,
                "file_count": len(file_map),
            }
        )

        # Populate context
        ctx.repo = RepoContext(
            repo_url=ctx.repo_url,
            working_dir=clone_dir,
            language=language,
            framework=framework,
            test_command=test_command,
            file_map=file_map,
            repo_name=repo_name,
        )

        log.info("=== INTAKE AGENT COMPLETE ===")
        return ctx
