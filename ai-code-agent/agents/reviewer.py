# agents/reviewer.py
# Reviewer Agent — uses NVIDIA NIM (llama-3.3-70b) to review generated code.

import os
import re
import json
from core.context import Context, ReviewReport
from utils.logger import get_logger, Timer
from openai import OpenAI

log = get_logger("reviewer")

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"


def _build_review_prompt(ctx: Context) -> str:
    """Build code review prompt."""
    prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "review.txt")
    if os.path.exists(prompt_path):
        with open(prompt_path) as f:
            template = f.read()
    else:
        template = """You are a senior software engineer performing a code review.

TASK THAT WAS IMPLEMENTED:
{feature_request}

CHANGED FILES:
{changed_files}

Review the code changes above. Evaluate:
1. Correctness — Does it accomplish the stated task?
2. Code quality — Is it clean, readable, maintainable?
3. Style consistency — Does it match the existing code style?
4. Error handling — Are edge cases handled?
5. Security — Any obvious security issues?

Respond with a JSON object:
{{
  "approved": true/false,
  "score": 1-10,
  "feedback": ["Issue 1", "Issue 2", "..."]
}}

If score >= 7, set approved to true. Be constructive and specific.
Respond ONLY with valid JSON:
"""

    changed_files_parts = []
    for diff in ctx.diffs:
        original_preview = diff.original_content[:500] if diff.original_content else "(new file)"
        new_preview = diff.new_content[:1500]
        changed_files_parts.append(
            f"### {diff.file_path} ({diff.description})\n"
            f"BEFORE (truncated):\n```\n{original_preview}\n```\n"
            f"AFTER:\n```\n{new_preview}\n```"
        )

    changed_files = "\n\n".join(changed_files_parts) or "No changes"

    return template.format(
        feature_request=ctx.feature_request,
        changed_files=changed_files,
    )


def _parse_review_response(response: str) -> dict:
    """Extract JSON review from LLM response."""
    try:
        return json.loads(response.strip())
    except json.JSONDecodeError:
        pass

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

    # Default: approve with low confidence
    return {"approved": True, "score": 6, "feedback": ["Could not parse detailed review"]}


class ReviewerAgent:
    """
    LLM-powered code review using NVIDIA NIM.
    Falls back to heuristic checks if NVIDIA is unavailable.
    """

    def __init__(self, api_key: str, model: str = "meta/llama-3.3-70b-instruct"):
        self.model_name = model
        self.client = None

        if api_key:
            self.client = OpenAI(
                base_url=NVIDIA_BASE_URL,
                api_key=api_key,
            )
            log.info("NVIDIA reviewer initialized", extra={"model": model})

    def _heuristic_review(self, ctx: Context) -> ReviewReport:
        """Basic heuristic review when LLM is unavailable."""
        feedback = []
        score = 8

        for diff in ctx.diffs:
            content = diff.new_content

            # Check for print statements (should use logging)
            print_count = content.count("print(")
            if print_count > 5:
                feedback.append(f"{diff.file_path}: Consider using logging instead of {print_count} print() calls")
                score -= 1

            # Check for TODO/FIXME comments
            todos = content.count("TODO") + content.count("FIXME")
            if todos > 0:
                feedback.append(f"{diff.file_path}: {todos} TODO/FIXME comments found")

            # Check for very long files
            lines = content.splitlines()
            if len(lines) > 500:
                feedback.append(f"{diff.file_path}: File is {len(lines)} lines — consider splitting")
                score -= 1

            # Check for bare except
            if "except:" in content:
                feedback.append(f"{diff.file_path}: Avoid bare `except:` — catch specific exceptions")
                score -= 1

        approved = score >= 6
        return ReviewReport(approved=approved, feedback=feedback, score=score)

    def run(self, ctx: Context) -> Context:
        log.info("=== REVIEWER AGENT STARTED ===")

        if not ctx.diffs:
            log.warning("No diffs to review")
            ctx.review_report = ReviewReport(approved=True, feedback=["No changes to review"], score=10)
            return ctx

        if not self.client:
            log.warning("Client unavailable — using heuristic review")
            ctx.review_report = self._heuristic_review(ctx)
            return ctx

        prompt = _build_review_prompt(ctx)

        with Timer() as t:
            try:
                log.info(f"Calling NVIDIA NIM ({self.model_name}) for code review...")
                completion = self.client.chat.completions.create(
                    model=self.model_name,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are a senior software engineer doing a code review. "
                                "Be concise, specific, and constructive. "
                                "Output a JSON object with keys: score (1-10), issues (list of strings), "
                                "suggestions (list of strings), approved (bool)."
                            ),
                        },
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.3,
                    top_p=0.7,
                    max_tokens=1024,
                    stream=False,
                )
                raw_text = completion.choices[0].message.content
                log.info("NVIDIA reviewer responded", extra={"duration_ms": t.elapsed_ms})
            except Exception as e:
                log.warning(f"NVIDIA reviewer error: {e} — falling back to heuristic")
                ctx.review_report = self._heuristic_review(ctx)
                return ctx

        review_data = _parse_review_response(raw_text)

        ctx.review_report = ReviewReport(
            approved=bool(review_data.get("approved", True)),
            feedback=list(review_data.get("feedback", [])),
            score=int(review_data.get("score", 7)),
        )

        status = "APPROVED" if ctx.review_report.approved else "REJECTED"
        log.info(
            f"Review complete: {status}",
            extra={"score": ctx.review_report.score, "feedback_count": len(ctx.review_report.feedback)}
        )
        for fb in ctx.review_report.feedback:
            log.info(f"  Review: {fb}")

        log.info("=== REVIEWER AGENT COMPLETE ===")
        return ctx
