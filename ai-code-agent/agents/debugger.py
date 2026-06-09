# agents/debugger.py
# Debugger Agent — uses Groq to analyze failures and create fix instructions.

import os
import re
import json
from core.context import Context
from utils.logger import get_logger, Timer

log = get_logger("debugger")

try:
    from groq import Groq
    GROQ_AVAILABLE = True
except ImportError:
    GROQ_AVAILABLE = False
    log.warning("groq package not installed — debugger will use rule-based fallback")


def _build_debug_prompt(ctx: Context) -> str:
    """Build the debugging prompt with failure context."""
    prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "debug.txt")
    if os.path.exists(prompt_path):
        with open(prompt_path) as f:
            template = f.read()
    else:
        template = """You are an expert debugger. Analyze the following failures and create precise fix instructions.

ORIGINAL TASK:
{feature_request}

TEST FAILURES:
{test_output}

FAILED TESTS:
{failed_tests}

CURRENT CODE (files that were changed):
{changed_files}

SYNTAX ERRORS:
{syntax_errors}

SECURITY ISSUES:
{security_issues}

INSTRUCTIONS:
Analyze ALL failures above. For each file that needs fixing, provide:
1. Root cause analysis
2. Exact fix instructions (be specific about line numbers if possible)

Respond with a JSON object where keys are file paths and values are fix instructions.
Example:
{{
  "src/auth.py": "Line 23: Change `user.check_password(pwd)` to `check_password_hash(user.password, pwd)`. Also fix the import on line 5.",
  "src/models.py": "Add missing `password_hash` field to User model."
}}

Respond ONLY with valid JSON:
"""

    test_output = ""
    failed_tests = "None"
    if ctx.test_result:
        test_output = ctx.test_result.output[-3000:]  # Last 3000 chars
        failed_tests = "\n".join(ctx.test_result.failed_tests) or "None"

    syntax_errors = "\n".join(ctx.diff_validation.syntax_errors) or "None"
    security_issues = "\n".join(ctx.security_report.vulnerabilities) or "None"

    # Build changed files context
    changed_files_parts = []
    for diff in ctx.diffs[:5]:
        content_preview = diff.new_content[:1000]
        changed_files_parts.append(f"### {diff.file_path}:\n```\n{content_preview}\n```")
    changed_files = "\n\n".join(changed_files_parts) or "No files changed"

    return template.format(
        feature_request=ctx.feature_request,
        test_output=test_output,
        failed_tests=failed_tests,
        changed_files=changed_files,
        syntax_errors=syntax_errors,
        security_issues=security_issues,
    )


def _parse_debug_response(response: str) -> dict:
    """Extract JSON debug plan from LLM response."""
    try:
        return json.loads(response.strip())
    except json.JSONDecodeError:
        pass

    # Try to extract JSON object
    match = re.search(r'\{.*?\}', response, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    # Code block
    match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', response, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # Fallback: return empty dict so caller can build generic instructions
    log.warning("Could not parse debug JSON, returning empty plan")
    return {}


def _rule_based_debug(ctx: Context) -> dict:
    """
    Simple rule-based debugging when Groq is unavailable.
    Matches common error patterns to fixes.
    """
    debug_plan = {}
    test_output = ctx.test_result.output if ctx.test_result else ""

    for diff in ctx.diffs:
        instructions = []

        # Common Python error patterns
        if "ImportError" in test_output or "ModuleNotFoundError" in test_output:
            instructions.append("Fix import statements — check module names and paths")
        if "AttributeError" in test_output:
            instructions.append("Fix attribute access — check object types and method names")
        if "TypeError" in test_output:
            instructions.append("Fix type errors — check function signatures and argument types")
        if "NameError" in test_output:
            instructions.append("Fix undefined variables — ensure all names are defined before use")
        if "IndentationError" in test_output:
            instructions.append("Fix indentation — ensure consistent use of spaces/tabs")
        if "SyntaxError" in test_output:
            instructions.append("Fix syntax errors — check brackets, quotes, and operators")
        if "AssertionError" in test_output:
            instructions.append("Fix assertion failures — the returned values don't match expected values")

        if instructions:
            debug_plan[diff.file_path] = "\n".join(instructions)

    return debug_plan


class DebuggerAgent:
    """
    Analyzes failures using Groq LLM and creates precise fix instructions.
    """

    def __init__(self, api_key: str, model: str = "llama-3.1-8b-instant"):
        self.api_key = api_key
        self.model = model
        self.client = None

        if GROQ_AVAILABLE and api_key:
            self.client = Groq(api_key=api_key)
            log.info(f"Groq debugger initialized", extra={"model": model})

    def run(self, ctx: Context) -> Context:
        log.info("=== DEBUGGER AGENT STARTED ===")

        # Collect all failure info
        failures = []
        if ctx.test_result and not ctx.test_result.passed:
            failures.append(f"Test failures: {', '.join(ctx.test_result.failed_tests)}")
        if ctx.diff_validation.syntax_errors:
            failures.append(f"Syntax errors: {', '.join(ctx.diff_validation.syntax_errors)}")
        if ctx.security_report.vulnerabilities:
            failures.append(f"Security issues: {', '.join(ctx.security_report.vulnerabilities)}")

        if not failures:
            log.info("No failures to debug")
            return ctx

        log.info(f"Debugging {len(failures)} failure type(s)")

        if not self.client:
            log.warning("Groq unavailable — using rule-based debugging")
            ctx.debug_plan = _rule_based_debug(ctx)
            return ctx

        prompt = _build_debug_prompt(ctx)

        with Timer() as t:
            try:
                log.info(f"Calling Groq ({self.model}) for debug analysis...")
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {
                            "role": "system",
                            "content": "You are an expert software debugger. Analyze failures and provide precise, actionable fix instructions as JSON."
                        },
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.1,
                    max_tokens=2048,
                )
                raw_text = response.choices[0].message.content
                log.info(f"Groq responded", extra={"duration_ms": t.elapsed_ms, "chars": len(raw_text)})
            except Exception as e:
                log.error(f"Groq API error: {e}")
                ctx.errors.append(f"Debugger Groq error: {e}")
                ctx.debug_plan = _rule_based_debug(ctx)
                return ctx

        debug_plan = _parse_debug_response(raw_text)

        # If parsing failed entirely, use context from raw text
        if not debug_plan:
            debug_plan = {}
            for diff in ctx.diffs:
                debug_plan[diff.file_path] = f"Apply these fixes:\n{raw_text[:500]}"

        ctx.debug_plan = debug_plan
        log.info(f"Debug plan created", extra={"files_with_instructions": len(debug_plan)})
        for file_path, instructions in debug_plan.items():
            log.info(f"  [{file_path}]: {str(instructions)[:100]}...")

        log.info("=== DEBUGGER AGENT COMPLETE ===")
        return ctx
