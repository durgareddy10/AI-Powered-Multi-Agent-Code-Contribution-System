# agents/planner.py
# Planner Agent — uses NVIDIA NIM (llama-3.3-70b-instruct) to analyze the task and create a plan.

import json
import re
import os
from typing import List
from core.context import Context, Task
from utils.indexer import get_relevant_files
from utils.logger import get_logger, Timer
from openai import OpenAI

log = get_logger("planner")

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"


def _build_planner_prompt(ctx: Context, relevant_files: List[dict]) -> str:
    """Build the planning prompt with repo context."""

    # Load prompt template
    prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "plan.txt")
    if os.path.exists(prompt_path):
        with open(prompt_path) as f:
            template = f.read()
    else:
        template = """{feature_request}

Repository: {repo_name} ({language}/{framework})
Files: {file_list}

Relevant code context:
{code_context}

Past fixes from memory:
{memory_context}

Create a JSON array of implementation tasks. Each task MUST have:
- task_id (int)
- description (string, specific and actionable)
- target_file (string, relative file path)
- action ("create" | "modify" | "delete")

Respond ONLY with valid JSON. Example:
[
  {{"task_id": 1, "description": "Add health check endpoint", "target_file": "src/main.py", "action": "modify"}}
]
"""

    file_list = "\n".join(ctx.repo.file_map[:50])  # First 50 files
    code_context = "\n\n".join(
        f"### {f['path']}:\n```\n{f['content'][:1500]}\n```"
        for f in relevant_files[:5]
    )
    memory_context = "\n".join(ctx.memory.past_fixes[:3]) or "None available"

    return template.format(
        feature_request=ctx.feature_request,
        repo_name=ctx.repo.repo_name,
        language=ctx.repo.language,
        framework=ctx.repo.framework,
        file_list=file_list,
        code_context=code_context,
        memory_context=memory_context,
    )


def _parse_plan_response(response_text: str) -> List[dict]:
    """Extract JSON array from LLM response, handling common wrapper keys."""
    text = response_text.strip()
    
    # Remove markdown code fences if present
    if text.startswith("```"):
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if match:
            text = match.group(1).strip()

    # Try to find a JSON-like structure if it's buried in text
    if not (text.startswith("[") or text.startswith("{")):
        match = re.search(r"(\[[\s\S]*\]|\{[\s\S]*\})", text)
        if match:
            text = match.group(1).strip()

    try:
        data = json.loads(text)
        
        # If it's a dict, look for a list under common keys
        if isinstance(data, dict):
            for key in ["tasks", "plan", "steps", "implementation", "data"]:
                if key in data and isinstance(data[key], list):
                    return data[key]
            # If no list found but it looks like a single task
            if any(k in data for k in ["task_id", "description", "target_file"]):
                return [data]
            return []
            
        return data if isinstance(data, list) else []
    except Exception as e:
        log.error(f"Failed to parse plan JSON: {e}")
        log.debug(f"Raw text was: {response_text[:500]}")
        return []


def _fallback_plan(ctx: Context) -> List[Task]:
    """Create a minimal fallback plan when Gemini is unavailable or parsing fails."""
    log.warning("Using fallback planner")
    
    # Try to find a sensible target file
    target = "main.py"
    if ctx.repo and ctx.repo.file_map:
        # Prefer app.py, main.py, or any file with "app" or "main" in it
        for f in ctx.repo.file_map:
            fl = f.lower()
            if fl in ["app.py", "main.py", "index.py"]:
                target = f
                break
        else:
            target = ctx.repo.file_map[0]

    return [
        Task(
            task_id=1,
            description=f"Analyze and implement request: {ctx.feature_request}",
            target_file=target,
            action="modify"
        )
    ]


class PlannerAgent:
    """
    Uses NVIDIA NIM (meta/llama-3.3-70b-instruct) to analyze the feature
    request and create a structured implementation plan.
    """

    def __init__(self, api_key: str, model: str = "meta/llama-3.3-70b-instruct"):
        self.model_name = model
        self.client = None

        if api_key:
            self.client = OpenAI(
                base_url=NVIDIA_BASE_URL,
                api_key=api_key,
            )
            log.info("NVIDIA planner initialized", extra={"model": model})

    def run(self, ctx: Context) -> Context:
        log.info("=== PLANNER AGENT STARTED ===")
        log.info(f"Task: {ctx.feature_request}")

        # Get relevant files using keyword extraction from the task
        keywords = ctx.feature_request.lower().split()
        relevant_files = get_relevant_files(
            ctx.repo.working_dir,
            ctx.repo.file_map,
            keywords=keywords,
            max_files=8
        )

        # Store in context for coder
        ctx.code_index.relevant_snippets = relevant_files

        if not self.client:
            ctx.plan = _fallback_plan(ctx)
            return ctx

        prompt = _build_planner_prompt(ctx, relevant_files)

        with Timer() as t:
            try:
                log.info(f"Calling NVIDIA NIM ({self.model_name}) for planning...")
                completion = self.client.chat.completions.create(
                    model=self.model_name,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are a senior software engineer. "
                                "Analyze the repository and task, then output a JSON plan. "
                                "Return ONLY valid JSON, no explanations."
                            ),
                        },
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.2,
                    top_p=0.7,
                    max_tokens=2048,
                    stream=False,
                )
                raw_text = completion.choices[0].message.content
                log.info("NVIDIA planner responded", extra={"duration_ms": t.elapsed_ms, "chars": len(raw_text)})
            except Exception as e:
                log.error(f"NVIDIA planner error: {e}")
                ctx.errors.append(f"Planner NVIDIA error: {e}")
                ctx.plan = _fallback_plan(ctx)
                return ctx

        plan_data = _parse_plan_response(raw_text)

        if not plan_data:
            log.warning("Plan parse failed, using fallback")
            ctx.plan = _fallback_plan(ctx)
            return ctx

        tasks = []
        for item in plan_data:
            if not isinstance(item, dict):
                continue
            try:
                tasks.append(Task(
                    task_id=int(item.get("task_id", len(tasks) + 1)),
                    description=str(item.get("description", "No description provided")),
                    target_file=str(item.get("target_file", "main.py")),
                    action=str(item.get("action", "modify")),
                ))
            except Exception as e:
                log.warning(f"Skipping malformed task: {item} — {e}")

        ctx.plan = tasks
        log.info(f"Plan created", extra={"task_count": len(tasks)})
        for task_ in tasks:
            log.info(f"  Task {task_.task_id}: [{task_.action}] {task_.target_file} — {task_.description}")

        log.info("=== PLANNER AGENT COMPLETE ===")
        return ctx
