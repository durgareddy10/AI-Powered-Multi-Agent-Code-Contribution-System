# agents/coder.py
# Coder Agent — uses NVIDIA NIM API (meta/llama-3.3-70b-instruct) to generate code fixes.
# Reads relevant files, applies minimal changes, preserves style.

import os
import re
import json
import requests
from typing import Optional
from core.context import Context, Diff, Task
from utils.logger import get_logger, Timer

log = get_logger("coder")

# NVIDIA NIM endpoint
NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
NVIDIA_CHAT_URL = f"{NVIDIA_BASE_URL}/chat/completions"


def _read_file(path: str) -> str:
    """Read a file safely."""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except FileNotFoundError:
        return ""
    except Exception as e:
        log.error(f"Cannot read {path}: {e}")
        return ""


def _write_file(path: str, content: str):
    """Write content to file, creating directories as needed."""
    os.makedirs(os.path.dirname(path) if os.path.dirname(path) else ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


# Large-file threshold: files bigger than this will use append/patch mode
_LARGE_FILE_CHARS = 3000


def _build_coding_prompt(
    task: Task,
    original_content: str,
    debug_instructions: str,
    context_snippets: list,
    feature_request: str,
    language: str,
    past_fixes: list,
) -> str:
    """Build the coding prompt for NVIDIA NIM.
    
    For small files: asks for a full file replacement (safe, model can handle it).
    For large files: asks for only the NEW code to add, with exact insertion point.
    """
    prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "code.txt")
    if os.path.exists(prompt_path):
        with open(prompt_path) as f:
            template = f.read()
    else:
        template = """You are an expert {language} developer. Your job is to implement exactly what is requested.

FEATURE REQUEST: {feature_request}

CURRENT TASK: {task_description}
TARGET FILE: {target_file}
ACTION: {action}

CURRENT FILE CONTENT:
```{language}
{original_content}
```

RELATED CODE CONTEXT:
{context_snippets}

DEBUG INSTRUCTIONS (fix these specific issues if present):
{debug_instructions}

PAST FIXES FOR REFERENCE:
{past_fixes}

INSTRUCTIONS:
1. Return ONLY the complete new file content for {target_file}
2. Do NOT include any explanation, markdown, or code fences
3. Preserve existing code style (indentation, naming conventions)
4. Make minimal changes — only what's needed for the task
5. Keep all existing functionality working
6. Add proper error handling

Return the complete file content now:
"""

    context_str = "\n\n".join(
        f"// {s['path']}:\n{s['content'][:800]}"
        for s in context_snippets[:3]
    )
    past_fixes_str = "\n".join(past_fixes[:3]) or "None"

    is_large = len(original_content) > _LARGE_FILE_CHARS
    if is_large and task.action == "modify":
        # For large existing files, show first+last chunk and ask for append-only additions
        head = original_content[:1500]
        tail = original_content[-1000:]
        content_display = (
            f"{head}\n\n... (file continues — {len(original_content)} chars total) ...\n\n{tail}"
        )
        # Override template to patch-only mode
        template = """You are an expert {language} developer.

FEATURE REQUEST: {feature_request}

CURRENT TASK: {task_description}
TARGET FILE: {target_file} (LARGE FILE — {file_size} chars)

FILE EXCERPT (beginning and end shown):
```{language}
{original_content}
```

RELATED CODE CONTEXT:
{context_snippets}

DEBUG INSTRUCTIONS:
{debug_instructions}

CRITICAL INSTRUCTIONS — READ CAREFULLY:
1. This file is very large. Do NOT return the entire file.
2. Return ONLY the NEW code to ADD (functions, classes, etc.) — nothing else.
3. Do NOT include any explanation, markdown, or code fences.
4. Write self-contained, syntactically valid {language} code.
5. The new code will be APPENDED to the end of the existing file.
6. Match the existing code style (indentation, naming conventions).

Return ONLY the new code to append:
"""
        return template.format(
            language=language,
            feature_request=feature_request,
            task_description=task.description,
            target_file=task.target_file,
            file_size=len(original_content),
            original_content=content_display,
            context_snippets=context_str or "No additional context",
            debug_instructions=debug_instructions or "None",
        )

    return template.format(
        language=language,
        feature_request=feature_request,
        task_description=task.description,
        target_file=task.target_file,
        action=task.action,
        original_content=original_content[:_LARGE_FILE_CHARS] if original_content else "(new file)",
        context_snippets=context_str or "No additional context",
        debug_instructions=debug_instructions or "None",
        past_fixes=past_fixes_str,
    )


def _extract_code(response: str, file_path: str) -> str:
    """
    Extract just the code from LLM response.
    Handles code fences, markdown, explanations, etc.
    """
    # Strip code fences if present
    fence_pattern = re.compile(
        r'```(?:\w+)?\s*\n?(.*?)```',
        re.DOTALL
    )
    matches = fence_pattern.findall(response)
    if matches:
        return max(matches, key=len).strip()

    # If no fences, return the raw response (trim any leading explanation)
    lines = response.splitlines()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if (
            stripped.startswith(("import ", "from ", "def ", "class ", "#", "//", "package ", "<?", "<!"))
            or (file_path.endswith(".py") and stripped and not stripped[0].isupper())
        ):
            return "\n".join(lines[i:]).strip()

    return response.strip()


class CoderAgent:
    """
    Generates code fixes using NVIDIA NIM API (meta/llama-3.3-70b-instruct).
    Falls back to a placeholder if the API call fails.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "meta/llama-3.3-70b-instruct",
        base_url: str = "https://integrate.api.nvidia.com/v1",
    ):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.chat_url = f"{base_url.rstrip('/')}/chat/completions"
        self.available = bool(api_key)
        log.info(f"CoderAgent initialized", extra={"model": model, "provider": "NVIDIA NIM"})

    def _call_nvidia(self, prompt: str) -> str:
        """Call NVIDIA NIM Chat Completions API and return generated text."""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an expert software engineer. "
                        "Return ONLY raw code without any markdown, explanations, or code fences. "
                        "Ensure the code is complete, syntactically valid, and has no truncation."
                    )
                },
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
            "max_tokens": 8192,
            "temperature": 0.1,
            "top_p": 0.9,
            "stream": False,
        }

        try:
            response = requests.post(
                self.chat_url,
                headers=headers,
                json=payload,
                timeout=180,  # kimi-k2.6 needs up to 2 min on cold start
            )
            response.raise_for_status()
            data = response.json()
            return data["choices"][0]["message"]["content"]
        except requests.exceptions.HTTPError as e:
            log.error(f"NVIDIA NIM HTTP error: {e.response.status_code} — {e.response.text[:300]}")
            raise
        except requests.exceptions.Timeout:
            log.error("NVIDIA NIM request timed out (180s) — kimi-k2.6 may be cold starting, retry in a moment")
            raise
        except Exception as e:
            log.error(f"NVIDIA NIM API call failed: {e}")
            raise

    def run(self, ctx: Context) -> Context:
        log.info("=== CODER AGENT STARTED ===", extra={"tasks": len(ctx.plan)})

        # Feature 4: Partial Retry — only recode failed files if specified
        failed_files = ctx.retry_strategy.failed_files
        if failed_files and ctx.retry_strategy.current_attempt > 0:
            tasks_to_run = [t for t in ctx.plan if t.target_file in failed_files]
            log.info(
                f"Partial retry: recoding {len(tasks_to_run)} of {len(ctx.plan)} file(s)",
                extra={"files": failed_files},
            )
            # Keep existing diffs for files NOT being retried
            existing_diffs = {d.file_path: d for d in ctx.diffs if d.file_path not in failed_files}
        else:
            tasks_to_run = ctx.plan
            existing_diffs = {}

        new_diffs = list(existing_diffs.values())  # Start with untouched diffs

        for task in tasks_to_run:
            log.info(f"Processing task", extra={"task_id": task.task_id, "file": task.target_file})

            # Build full file path
            abs_path = os.path.join(ctx.repo.working_dir, task.target_file)

            # Read current content
            original_content = _read_file(abs_path)

            # Get debug instructions for this file
            debug_instructions = ctx.debug_plan.get(task.target_file, "")

            # Build prompt — inject related snippets (Feature 3) if available
            related = getattr(ctx.code_index, 'related_snippets', [])
            combined_snippets = ctx.code_index.relevant_snippets + related
            prompt = _build_coding_prompt(
                task=task,
                original_content=original_content,
                debug_instructions=debug_instructions,
                context_snippets=combined_snippets,
                feature_request=ctx.feature_request,
                language=ctx.repo.language,
                past_fixes=ctx.memory.past_fixes,
            )

            # Generate code via NVIDIA NIM
            if self.available:
                with Timer() as t:
                    try:
                        log.info(f"Calling NVIDIA NIM ({self.model})...")
                        raw_response = self._call_nvidia(prompt)
                        log.info(
                            f"NVIDIA NIM responded",
                            extra={"duration_ms": t.elapsed_ms, "chars": len(raw_response)}
                        )
                    except Exception as e:
                        log.error(f"NVIDIA NIM failed for task {task.task_id}: {e}")
                        ctx.errors.append(f"Coder NVIDIA error: {e}")
                        continue

                new_content = _extract_code(raw_response, task.target_file)

                # Guard: if the model returned much less than the original,
                # it likely truncated the file — append to original instead.
                is_large_file = len(original_content) > _LARGE_FILE_CHARS
                if is_large_file and task.action == "modify":
                    # In large-file patch mode, append the LLM output to original
                    stripped = new_content.strip()
                    if stripped and stripped not in original_content:
                        new_content = original_content.rstrip() + "\n\n" + stripped + "\n"
                        log.info(f"Large-file mode: appended new code to existing file",
                                 extra={"file": task.target_file, "appended_chars": len(stripped)})
                    else:
                        log.info(f"Large-file mode: LLM output already present or empty, keeping original")
                        new_content = original_content
                elif not is_large_file and len(new_content.strip()) < len(original_content) * 0.3 and original_content:
                    # Small file but output suspiciously short — probably truncation
                    log.warning(f"Output suspiciously short ({len(new_content)} vs {len(original_content)} original) — appending instead")
                    new_content = original_content.rstrip() + "\n\n" + new_content.strip() + "\n"
            else:
                log.warning("NVIDIA NIM unavailable — generating placeholder code")
                new_content = original_content + f"\n\n# TODO: Implement — {task.description}\n"

            if not new_content.strip():
                log.warning(f"Empty code generated for {task.target_file}, keeping original")
                new_content = original_content

            # Write file
            if task.action != "delete":
                _write_file(abs_path, new_content)
                log.info(f"File written", extra={"path": task.target_file, "bytes": len(new_content)})

            # Record diff
            diff = Diff(
                file_path=task.target_file,
                original_content=original_content,
                new_content=new_content,
                description=task.description,
            )
            new_diffs.append(diff)

        ctx.diffs = new_diffs
        log.info(f"=== CODER AGENT COMPLETE ===", extra={"diffs_created": len(new_diffs)})
        return ctx
