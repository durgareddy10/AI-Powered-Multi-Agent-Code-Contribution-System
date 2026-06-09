# utils/validator.py
# Syntax validation — fast sanity checks BEFORE running the full test suite.

import py_compile
import tempfile
import os
from typing import List, Tuple
from utils.logger import get_logger

log = get_logger("validator")


def validate_python_syntax(content: str, filename: str = "<string>") -> Tuple[bool, str]:
    """
    Validate Python syntax using py_compile.
    Returns (is_valid, error_message).
    """
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".py", delete=False, encoding="utf-8"
    ) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        py_compile.compile(tmp_path, doraise=True)
        return True, ""
    except py_compile.PyCompileError as e:
        error = str(e).replace(tmp_path, filename)
        return False, error
    finally:
        # Suppress OSError so it doesn't mask the original PyCompileError
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def validate_javascript_syntax(content: str, filename: str = "<string>") -> Tuple[bool, str]:
    """Basic JS syntax check — looks for obvious bracket mismatches."""
    opens = content.count("{") + content.count("(") + content.count("[")
    closes = content.count("}") + content.count(")") + content.count("]")
    if abs(opens - closes) > 5:  # Allow some tolerance for strings
        return False, f"Possible bracket mismatch in {filename}: {opens} opens vs {closes} closes"
    return True, ""


def validate_diff(diffs: list) -> Tuple[bool, List[str]]:
    """
    Validate all diffs (list of Diff objects).
    Returns (all_valid, list_of_errors).
    """
    errors = []
    for diff in diffs:
        file_path = diff.file_path
        content = diff.new_content

        if not content or not content.strip():
            log.warning(f"Empty content for {file_path}")
            continue

        if file_path.endswith(".py"):
            valid, err = validate_python_syntax(content, file_path)
            if not valid:
                errors.append(f"[{file_path}] SyntaxError: {err}")
                log.error(f"Syntax error", extra={"file": file_path, "error": err})
        elif file_path.endswith((".js", ".ts", ".jsx", ".tsx")):
            valid, err = validate_javascript_syntax(content, file_path)
            if not valid:
                errors.append(f"[{file_path}] {err}")

    all_valid = len(errors) == 0
    if all_valid:
        log.info(f"All {len(diffs)} diffs passed syntax validation")
    else:
        log.warning(f"Validation found {len(errors)} error(s)")

    return all_valid, errors
