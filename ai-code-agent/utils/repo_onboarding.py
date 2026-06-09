# utils/repo_onboarding.py
# Feature 6: Repo Onboarding Summary
# On the first run for a new repo, analyzes the project and produces a
# structured "repo personality" doc stored in ChromaDB for all future runs.

import os
from typing import Optional
from utils.logger import get_logger

log = get_logger("repo_onboarding")

_ONBOARD_COLLECTION = "repo_onboarding"


def _read_file(path: str, max_chars: int = 3000) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read(max_chars)
    except Exception:
        return ""


def _collect_project_files(repo_dir: str) -> dict:
    """Gather content from key project descriptor files."""
    names = [
        "README.md", "README.rst", "README.txt",
        "pyproject.toml", "setup.py", "setup.cfg",
        "package.json", "Cargo.toml", "go.mod",
        "requirements.txt", "Pipfile",
        ".editorconfig", ".flake8", "mypy.ini", "tox.ini",
    ]
    found = {}
    for name in names:
        full = os.path.join(repo_dir, name)
        if os.path.isfile(full):
            found[name] = _read_file(full)
    return found


def build_onboarding_prompt(repo_dir: str, repo_url: str, language: str, file_map: list) -> str:
    """Build a prompt asking an LLM to produce a repo personality doc."""
    project_files = _collect_project_files(repo_dir)
    project_file_block = "\n\n".join(
        f"=== {name} ===\n{content[:1500]}"
        for name, content in project_files.items()
    )

    file_list = "\n".join(file_map[:60])

    return f"""You are a senior software architect reviewing a new repository for the first time.

REPOSITORY: {repo_url}
PRIMARY LANGUAGE: {language}

PROJECT FILES:
{project_file_block or "(none found)"}

FILE STRUCTURE (first 60 files):
{file_list}

TASK:
Produce a concise "Repository Personality" document with these sections:
1. Tech Stack — frameworks, libraries, runtime versions detected
2. Architecture Patterns — MVC, microservices, monorepo, etc.
3. Coding Conventions — naming style, docstring format, typing approach
4. Test Strategy — test runner, folder layout, coverage targets
5. Common Gotchas — pitfalls, non-obvious setup steps, env requirements
6. Entry Points — main files/functions a developer should know

Keep each section to 3-5 bullet points. Be specific, not generic.
Output ONLY the document, no preamble.
"""


def get_or_create_onboarding(
    repo_url: str,
    repo_dir: str,
    language: str,
    file_map: list,
    memory_client,           # AgentMemory instance
    nvidia_client=None,      # openai.OpenAI instance for NVIDIA NIM
    model: str = "meta/llama-3.3-70b-instruct",
    force: bool = False,
) -> Optional[str]:
    """
    Return the onboarding summary for this repo.
    - If one already exists in ChromaDB, return it directly (fast path).
    - If not (first run), generate via LLM, store, then return.
    - If LLM unavailable, return None (caller skips gracefully).
    """
    # ── Check if already stored ──
    existing = memory_client.get_onboarding(repo_url)
    if existing and not force:
        log.info("Repo onboarding: using cached summary", extra={"repo": repo_url})
        return existing

    # ── Need to generate ──
    if nvidia_client is None:
        log.info("Repo onboarding: no LLM client, skipping generation")
        return None

    log.info("Repo onboarding: first run — generating repo personality...", extra={"repo": repo_url})
    prompt = build_onboarding_prompt(repo_dir, repo_url, language, file_map)

    try:
        completion = nvidia_client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": "You are a senior software architect. Produce concise, specific documentation.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=1024,
            stream=False,
        )
        summary = completion.choices[0].message.content.strip()
        memory_client.store_onboarding(repo_url, summary)
        log.info("Repo onboarding: summary generated and stored", extra={"chars": len(summary)})
        return summary
    except Exception as e:
        log.warning(f"Repo onboarding generation failed (non-fatal): {e}")
        return None
