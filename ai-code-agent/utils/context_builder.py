# utils/context_builder.py
# Feature 3: Multi-file Context Awareness
# Automatically discovers related files (imports, tests, configs) for
# a given set of target files and loads their content for richer
# Planner / Coder context.

import os
import re
from typing import List, Dict, Set
from utils.logger import get_logger

log = get_logger("context_builder")

# Extensions that can be meaningfully read as context
_TEXT_EXTS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go", ".rb",
    ".rs", ".cpp", ".c", ".h", ".cs", ".php",
    ".yaml", ".yml", ".json", ".toml", ".cfg", ".ini", ".md",
    ".txt", ".env.example",
}

# Directories that are never useful as context
_SKIP_DIRS = {
    ".git", "__pycache__", "node_modules", ".venv", "venv",
    "env", "dist", "build", ".next", "target", ".mypy_cache",
    "chroma_db",
}


# ──────────────────────────────────────────────────────────────────────
# Internal helpers
# ──────────────────────────────────────────────────────────────────────

def _read(path: str, max_chars: int = 3000) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read(max_chars)
    except Exception:
        return ""


def _extract_python_imports(source: str) -> List[str]:
    """Return local module names referenced by import/from statements."""
    modules = []
    for m in re.finditer(r'^\s*(?:import|from)\s+([\w\.]+)', source, re.MULTILINE):
        name = m.group(1).split(".")[0]
        if name and not name.startswith("_"):
            modules.append(name)
    return list(set(modules))


def _find_file_by_module(module_name: str, repo_dir: str, file_map: List[str]) -> str | None:
    """Try to resolve a Python module name to a relative path in the repo."""
    candidates = [
        f"{module_name}.py",
        f"{module_name}/__init__.py",
    ]
    for cand in candidates:
        for rel in file_map:
            if rel.endswith(cand):
                return rel
    return None


def _find_tests_for_file(rel_path: str, file_map: List[str]) -> List[str]:
    """Find test files that likely test the given file."""
    base = os.path.splitext(os.path.basename(rel_path))[0]
    test_patterns = [
        f"test_{base}.py",
        f"{base}_test.py",
        f"tests/{base}.py",
        f"tests/test_{base}.py",
    ]
    found = []
    for pattern in test_patterns:
        for rel in file_map:
            if rel.endswith(pattern) and rel not in found:
                found.append(rel)
    return found[:2]


def _find_config_files(repo_dir: str, file_map: List[str]) -> List[str]:
    """Return paths to common config/setup files."""
    config_names = {
        "pyproject.toml", "setup.py", "setup.cfg",
        "package.json", "tsconfig.json", ".eslintrc.json",
        "Makefile", "requirements.txt",
    }
    return [rel for rel in file_map if os.path.basename(rel) in config_names][:3]


# ──────────────────────────────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────────────────────────────

def build_rich_context(
    repo_dir: str,
    file_map: List[str],
    target_files: List[str],
    max_related: int = 6,
) -> List[Dict[str, str]]:
    """
    Given a list of primary target files, discover and return related files:
      - Imported modules found inside target files
      - Matching test files
      - Root-level config files

    Returns a list of {path, content, reason} dicts ready for prompt injection.
    """
    collected: Dict[str, str] = {}  # rel_path -> reason
    seen: Set[str] = set(target_files)

    for rel_path in target_files:
        abs_path = os.path.join(repo_dir, rel_path)
        source = _read(abs_path)

        # 1. Import discovery (Python only)
        if rel_path.endswith(".py") and source:
            for mod in _extract_python_imports(source):
                found = _find_file_by_module(mod, repo_dir, file_map)
                if found and found not in seen:
                    collected[found] = f"imported by {rel_path}"
                    seen.add(found)

        # 2. Test files
        for test_path in _find_tests_for_file(rel_path, file_map):
            if test_path not in seen:
                collected[test_path] = f"tests for {rel_path}"
                seen.add(test_path)

    # 3. Config files (once, not per-target)
    for cfg in _find_config_files(repo_dir, file_map):
        if cfg not in seen:
            collected[cfg] = "project config"
            seen.add(cfg)

    # Build result list, cap at max_related
    snippets = []
    for rel_path, reason in list(collected.items())[:max_related]:
        ext = os.path.splitext(rel_path)[1]
        if ext not in _TEXT_EXTS:
            continue
        abs_path = os.path.join(repo_dir, rel_path)
        content = _read(abs_path)
        if content:
            snippets.append({
                "path": rel_path,
                "content": content,
                "reason": reason,
            })

    log.info(
        "Context builder: related files loaded",
        extra={"target_count": len(target_files), "related_count": len(snippets)},
    )
    return snippets
