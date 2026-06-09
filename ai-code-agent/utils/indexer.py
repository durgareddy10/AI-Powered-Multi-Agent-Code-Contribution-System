# utils/indexer.py
# Repository indexer — builds a file map and extracts code structure via AST.
# Falls back gracefully if tree-sitter is not installed.

import os
import ast
from typing import Dict, List, Any
from utils.logger import get_logger

log = get_logger("indexer")

# File extensions to index per language
INDEXABLE_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go",
    ".rb", ".rs", ".cpp", ".c", ".h", ".cs", ".php",
    ".yaml", ".yml", ".json", ".md", ".toml", ".cfg", ".ini"
}

SKIP_DIRS = {
    ".git", "__pycache__", "node_modules", ".venv", "venv",
    "env", "dist", "build", ".next", "target", ".mypy_cache"
}


def build_file_map(repo_dir: str) -> List[str]:
    """Return a list of all relevant file paths (relative to repo_dir)."""
    file_map = []
    for root, dirs, files in os.walk(repo_dir):
        # Prune skip directories in-place
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fname in files:
            _, ext = os.path.splitext(fname)
            if ext in INDEXABLE_EXTENSIONS:
                abs_path = os.path.join(root, fname)
                rel_path = os.path.relpath(abs_path, repo_dir)
                file_map.append(rel_path.replace("\\", "/"))
    log.info(f"File map built", extra={"file_count": len(file_map)})
    return file_map


def extract_python_symbols(file_path: str) -> List[str]:
    """Extract top-level classes, functions, and imports from a Python file."""
    symbols = []
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            source = f.read()
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                symbols.append(f"class {node.name}")
            elif isinstance(node, ast.FunctionDef):
                symbols.append(f"def {node.name}")
            elif isinstance(node, ast.AsyncFunctionDef):
                symbols.append(f"async def {node.name}")
    except Exception as e:
        log.debug(f"AST parse failed for {file_path}: {e}")
    return symbols


def build_ast_summary(repo_dir: str, file_map: List[str]) -> Dict[str, Any]:
    """
    Build an AST summary for Python files in the repo.
    Returns: {relative_path: [symbols]}
    """
    summary = {}
    for rel_path in file_map:
        if rel_path.endswith(".py"):
            abs_path = os.path.join(repo_dir, rel_path)
            symbols = extract_python_symbols(abs_path)
            if symbols:
                summary[rel_path] = symbols
    log.info(f"AST summary built", extra={"python_files": len(summary)})
    return summary


def read_file_content(repo_dir: str, rel_path: str) -> str:
    """Safely read a file's content."""
    abs_path = os.path.join(repo_dir, rel_path)
    try:
        with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception as e:
        log.error(f"Cannot read {rel_path}: {e}")
        return ""


def get_relevant_files(
    repo_dir: str,
    file_map: List[str],
    keywords: List[str],
    max_files: int = 10
) -> List[Dict[str, str]]:
    """
    Simple keyword-based file relevance ranking.
    Returns list of {path, content} dicts sorted by keyword hit count.
    """
    scored = []
    kw_lower = [k.lower() for k in keywords]

    for rel_path in file_map:
        content = read_file_content(repo_dir, rel_path)
        content_lower = content.lower()
        score = sum(content_lower.count(kw) for kw in kw_lower)
        # Also boost if keyword appears in filename
        path_lower = rel_path.lower()
        score += sum(5 for kw in kw_lower if kw in path_lower)
        if score > 0:
            scored.append((score, rel_path, content))

    scored.sort(key=lambda x: x[0], reverse=True)
    results = [
        {"path": rel_path, "content": content[:3000]}  # Truncate for context window
        for _, rel_path, content in scored[:max_files]
    ]
    log.info(f"Relevant files found", extra={"count": len(results)})
    return results
