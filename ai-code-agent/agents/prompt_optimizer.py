# agents/prompt_optimizer.py
# PURPOSE: Reduce token usage and improve task quality before sending
# requests to expensive downstream models (NVIDIA NIM / Groq).
#
# Uses OpenRouter API (free tier models):
#   Primary:  qwen/qwen-2.5-72b-instruct:free
#   Fallback: deepseek/deepseek-chat
#
# Input:  raw user task (natural language, potentially verbose)
# Output: structured JSON with optimized_task, relevant_files,
#         constraints, execution_strategy — stored in ctx.optimized_prompt

import json
import time
import requests
from typing import Optional

from core.context import Context
from utils.logger import get_logger

log = get_logger("prompt_optimizer")

# ── Constants ────────────────────────────────────────────────────────────────
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
PRIMARY_MODEL   = "qwen/qwen-2.5-72b-instruct:free"
FALLBACK_MODEL  = "deepseek/deepseek-chat"
REQUEST_TIMEOUT = 30          # seconds
MAX_RETRIES     = 3
RETRY_DELAY     = 2           # seconds between retries

SYSTEM_PROMPT = """You are a Prompt Optimization Specialist for an AI coding agent pipeline.
Your task is to take a raw user request and transform it into a precise, concise, technically-focused task description.

Rules:
1. Remove filler words, redundant context, and vague statements
2. Extract the core technical intent in ≤ 2 sentences
3. Identify specific files likely to need modification based on the request
4. List any explicit constraints mentioned (e.g., "don't change the API", "keep backward compat")
5. Suggest a high-level execution strategy as ordered steps

You MUST respond with ONLY valid JSON. No markdown, no explanation outside the JSON block.

Output schema:
{
  "optimized_task": "<concise technical description of exactly what must be done>",
  "relevant_files": ["<likely file paths or patterns>"],
  "constraints": ["<constraint 1>", "<constraint 2>"],
  "execution_strategy": ["<step 1>", "<step 2>", "<step 3>"]
}"""


class PromptOptimizerAgent:
    """
    Optimizes the raw user task before it enters the main pipeline.

    Connects to OpenRouter's free-tier LLMs to:
    - Compress verbose descriptions into tight technical intent
    - Extract relevant file hints for the Planner/Coder
    - Surface hidden constraints
    - Propose a high-level execution strategy

    Falls back gracefully: if OpenRouter fails, the original task is
    preserved unchanged and the pipeline continues normally.
    """

    def __init__(self, api_key: str):
        if not api_key or api_key.strip() == "":
            raise ValueError("OPENROUTER_API_KEY is required for PromptOptimizerAgent")
        self.api_key = api_key.strip()
        self._headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/ai-code-agent",   # OpenRouter recommendation
            "X-Title": "AI Code Agent — Prompt Optimizer",
        }

    # ── Public Interface ──────────────────────────────────────────────────────

    def run(self, ctx: Context) -> Context:
        """
        Optimize ctx.feature_request and store result in ctx.optimized_prompt.
        Always returns ctx — never raises (degrades gracefully on failure).
        """
        log.info("🧠 PROMPT OPTIMIZER — Analyzing and compressing task...")
        log.info(f"Raw task ({len(ctx.feature_request)} chars): {ctx.feature_request[:120]}{'...' if len(ctx.feature_request) > 120 else ''}")

        result = self._optimize_with_retry(ctx.feature_request)

        if result:
            ctx.optimized_prompt = result
            log.info(f"✅ Optimized task: {result['optimized_task'][:120]}")
            log.info(f"   Relevant files: {result['relevant_files']}")
            log.info(f"   Constraints:    {result['constraints']}")
            log.info(f"   Strategy steps: {len(result['execution_strategy'])}")

            # Machine-readable marker for app.py SSE emitter
            # app.py scans stdout for this prefix and emits an 'optimized' SSE event
            log.info(f"[OPTIMIZER_RESULT] {json.dumps(result)}")

            # Replace feature_request with the optimized version for downstream agents
            ctx.feature_request = result["optimized_task"]
            log.info("✅ ctx.feature_request updated with optimized task")
        else:
            # Non-fatal — pipeline continues with original task
            log.warning("⚠️  Prompt optimization failed — using original task unchanged")
            ctx.optimized_prompt = {
                "optimized_task": ctx.feature_request,
                "relevant_files": [],
                "constraints": [],
                "execution_strategy": [],
            }

        return ctx

    # ── Private Helpers ───────────────────────────────────────────────────────

    def _optimize_with_retry(self, raw_task: str) -> Optional[dict]:
        """
        Try PRIMARY_MODEL first, then FALLBACK_MODEL, each with MAX_RETRIES attempts.
        Returns parsed dict on success, None on total failure.
        """
        for model in [PRIMARY_MODEL, FALLBACK_MODEL]:
            log.info(f"Trying model: {model}")
            result = self._call_openrouter(raw_task, model)
            if result is not None:
                return result
            log.warning(f"Model {model} failed — trying next option")

        return None

    def _call_openrouter(self, raw_task: str, model: str) -> Optional[dict]:
        """
        Call OpenRouter API with retry logic and JSON validation.
        Returns parsed dict on success, None on failure.
        """
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": f"Optimize this coding task:\n\n{raw_task}"},
            ],
            "temperature": 0.2,   # Low temperature for deterministic, structured output
            "max_tokens": 512,
            "response_format": {"type": "json_object"},
        }

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                log.info(f"  OpenRouter request — model={model}, attempt={attempt}/{MAX_RETRIES}")

                response = requests.post(
                    OPENROUTER_URL,
                    headers=self._headers,
                    json=payload,
                    timeout=REQUEST_TIMEOUT,
                )

                # ── Handle HTTP errors ────────────────────────────────────────
                if response.status_code == 429:
                    wait = RETRY_DELAY * attempt
                    log.warning(f"  Rate limited (429) — waiting {wait}s before retry")
                    time.sleep(wait)
                    continue

                if response.status_code == 402:
                    log.warning(f"  Payment required (402) — model {model} may need credits")
                    return None  # Try fallback model

                if response.status_code >= 500:
                    log.warning(f"  Server error ({response.status_code}) — retrying in {RETRY_DELAY}s")
                    time.sleep(RETRY_DELAY)
                    continue

                response.raise_for_status()

                # ── Parse response ────────────────────────────────────────────
                data = response.json()
                raw_content = (
                    data.get("choices", [{}])[0]
                        .get("message", {})
                        .get("content", "")
                        .strip()
                )

                if not raw_content:
                    log.warning(f"  Empty response content from {model}")
                    continue

                # ── Validate JSON ─────────────────────────────────────────────
                parsed = self._parse_and_validate(raw_content)
                if parsed:
                    return parsed

                log.warning(f"  JSON validation failed on attempt {attempt} — retrying")
                time.sleep(RETRY_DELAY)

            except requests.exceptions.Timeout:
                log.warning(f"  Request timed out after {REQUEST_TIMEOUT}s (attempt {attempt})")
                time.sleep(RETRY_DELAY)

            except requests.exceptions.ConnectionError as e:
                log.warning(f"  Connection error (attempt {attempt}): {e}")
                time.sleep(RETRY_DELAY)

            except requests.exceptions.RequestException as e:
                log.warning(f"  Request exception (attempt {attempt}): {e}")
                time.sleep(RETRY_DELAY)

            except Exception as e:
                log.error(f"  Unexpected error (attempt {attempt}): {e}", exc_info=True)
                time.sleep(RETRY_DELAY)

        return None

    def _parse_and_validate(self, raw: str) -> Optional[dict]:
        """
        Parse the LLM response as JSON and validate the required schema.
        Handles common issues like markdown code fences around JSON.
        """
        # Strip markdown fences if present
        content = raw.strip()
        if content.startswith("```"):
            lines = content.split("\n")
            # Remove first and last fence lines
            content = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
            content = content.strip()

        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as e:
            log.debug(f"  JSON decode error: {e} | Raw: {content[:200]}")
            return None

        # Validate required fields and types
        required = {
            "optimized_task":    str,
            "relevant_files":    list,
            "constraints":       list,
            "execution_strategy": list,
        }
        for field, expected_type in required.items():
            if field not in parsed:
                log.debug(f"  Missing required field: '{field}'")
                return None
            if not isinstance(parsed[field], expected_type):
                log.debug(f"  Field '{field}' has wrong type: expected {expected_type.__name__}, got {type(parsed[field]).__name__}")
                return None

        # Ensure optimized_task is non-empty
        if not parsed["optimized_task"].strip():
            log.debug("  optimized_task is empty string")
            return None

        # Normalize: ensure list items are strings
        parsed["relevant_files"]    = [str(f) for f in parsed["relevant_files"]]
        parsed["constraints"]       = [str(c) for c in parsed["constraints"]]
        parsed["execution_strategy"] = [str(s) for s in parsed["execution_strategy"]]

        return parsed
