# CLAUDE.md — AI Assistant Context & Conventions
# AI Multi-Agent GitHub Auto-Fix PR System

This file provides context and conventions for AI coding assistants (Claude, Gemini, Copilot, etc.) working on this codebase.

---

## 🗂️ Project Summary

This project is an **autonomous multi-agent pipeline** that:
1. Accepts a GitHub repo URL + natural-language task
2. Clones the repo and indexes it with AST parsing
3. Plans, codes, debugs, reviews, and creates a GitHub Pull Request — all autonomously

**Entry points:**
- `python main.py` — CLI mode
- `python app.py` — Flask Web UI at `http://localhost:5000`

---

## 🏗️ Architecture Mental Model

The **Orchestrator** (`orchestrator.py`) is the brain. It runs a linear 11-phase pipeline, with a **retry loop** between phases 5–7:

```
Intake → Index → Memory → Plan → [CODE ↔ VALIDATE ↔ TEST ↔ DEBUG] → Security → Review → Memory Save → PR
```

The **Context** (`core/context.py`) is a dataclass that flows through every phase. All agents read from and write to it. Think of it as the pipeline's shared whiteboard.

---

## 📐 Code Conventions

### Python Style
- **Python 3.11+** — use modern syntax (`match`, `|` unions, `dataclass`)
- **Type hints everywhere** — all function signatures must be fully typed
- **Pydantic v2** for data models in `core/`
- **Dataclasses** for pipeline state objects in `context.py`
- **No global mutable state** outside of `_jobs` in `app.py`

### Agent Interface
Every agent must follow this interface:
```python
class XxxAgent:
    def __init__(self, api_key: str, ...): ...
    def run(self, ctx: Context) -> Context: ...
```
- `run()` accepts a `Context`, mutates it, and returns it
- Agents should never `sys.exit()` — raise exceptions instead
- Errors should be appended to `ctx.errors` (non-fatal) or raised (fatal)

### Utility Functions
- Utilities in `utils/` are **stateless functions**, not classes
- They take simple inputs (paths, strings, dicts) and return results
- They must not import from `agents/` — no circular deps

### Imports
Follow this import order within each file:
```python
# 1. stdlib
import os, sys, json

# 2. third-party
from pydantic import BaseModel
import google.generativeai as genai

# 3. local (core first, then utils, then agents)
from core.context import Context
from utils.logger import get_logger
```

---

## 🔑 Key Files Quick Reference

| File | What it does | When to edit |
|------|-------------|--------------|
| `orchestrator.py` | Runs all 11 phases in order | Adding a new pipeline phase |
| `core/context.py` | Defines all pipeline state | Adding new data to pipeline |
| `core/config.py` | Loads `.env` settings | Adding a new config key |
| `core/retry_mgr.py` | Controls retry routing | Changing retry logic |
| `core/memory.py` | ChromaDB read/write | Changing memory behavior |
| `agents/intake.py` | Clones repo, detects language | Supporting new repo types |
| `agents/planner.py` | Gemini planning prompt | Improving plan quality |
| `agents/coder.py` | NVIDIA NIM code generation | Changing code gen behavior |
| `agents/debugger.py` | Groq debug analysis | Improving debug instructions |
| `agents/reviewer.py` | Gemini code review | Changing review criteria |
| `agents/pr_agent.py` | GitHub PR creation | Changing PR format |
| `utils/indexer.py` | AST file parsing | Supporting new languages |
| `utils/validator.py` | Syntax checking | Adding new validators |
| `utils/test_runner.py` | Running tests | Supporting new test runners |
| `utils/security.py` | Bandit SAST scan | Adding new security tools |
| `utils/logger.py` | Logging setup | Changing log format |
| `app.py` | Flask Web UI + SSE | Changing UI behavior |
| `main.py` | CLI argument parsing | Adding new CLI flags |
| `prompts/*.txt` | LLM prompt templates | Tuning LLM behavior |

---

## 🤖 LLM Models Used

| Agent | Model | API | Notes |
|-------|-------|-----|-------|
| Planner | `meta/llama-3.3-70b-instruct` | NVIDIA NIM | Configured via `NVIDIA_PLANNER_API_KEY` |
| Coder | `moonshotai/kimi-k2.6` | NVIDIA NIM | Configured via `NVIDIA_API_KEY` |
| Debugger | `llama-3.1-8b-instant` | Groq Cloud | Configured via `GROQ_API_KEY` |
| Reviewer | `meta/llama-3.3-70b-instruct` | NVIDIA NIM | Same key as Planner (`NVIDIA_PLANNER_API_KEY`) |
| PR Body | `meta/llama-3.3-70b-instruct` | NVIDIA NIM | Used for PR description generation |

---

## 🔄 How the Retry Loop Works

The retry loop (orchestrator.py lines 114–192) uses `RetryManager`:

1. `ctx.retry_strategy.route_to` starts as `"coder"`
2. If coding → validation → tests fails, `retry_mgr.record_failure(reason)` is called
3. Failure reasons map to routes:
   - `"syntax"` → re-route to `"coder"` with error context
   - `"test"` → re-route to `"debugger"` (which then re-routes to `"coder"`)
4. Loop exits when tests pass OR `retry_mgr.is_exhausted()` is True
5. Pipeline continues to Security → Review → PR even if tests failed (hackathon mode)

---

## 🔧 Environment Variables

All config is in `.env` (see `.env.example` for full list):

```env
# Required
NVIDIA_API_KEY=          # NVIDIA NIM (Coder — moonshotai/kimi-k2.6)
NVIDIA_PLANNER_API_KEY=  # NVIDIA NIM (Planner + Reviewer — llama-3.3-70b-instruct)
GROQ_API_KEY=            # Groq Console (Debugger)
GITHUB_TOKEN=            # GitHub PAT (repo + pull_requests scopes)
GITHUB_USERNAME=         # Your GitHub handle

# Optional (have sensible defaults)
NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1
NVIDIA_MODEL=moonshotai/kimi-k2.6
NVIDIA_PLANNER_MODEL=meta/llama-3.3-70b-instruct
OPENROUTER_API_KEY=      # Optional: enables Prompt Optimizer Agent
MAX_RETRIES=3
CHROMA_DB_PATH=./chroma_db
ENABLE_BANDIT=True
LOG_LEVEL=INFO
LOG_FORMAT=pretty
```

Access settings anywhere via:
```python
from core.config import settings
settings.gemini_api_key
```

---

## 🚫 Do NOT

- **Commit `.env`** — it's in `.gitignore`. Never move API keys into code.
- **Import agents from utils** — utils are lower-level, agents depend on utils, not vice versa
- **Call `sys.exit()` inside agents** — raise exceptions, let the orchestrator handle cleanup
- **Mutate `context.py` dataclasses outside the agent's `run()` method** — keep state changes localized
- **Use synchronous LLM calls with no timeout** — always implement error handling and timeouts
- **Delete `chroma_db/` directory manually during a run** — it will corrupt the memory store

---

## ✅ Do

- **Read from `ctx`, write to `ctx`** in every agent's `run()` method
- **Log all phase transitions** using `log.info("\\n📥 PHASE N: NAME")` format
- **Use `Timer()`** from `utils/logger.py` to wrap timed operations
- **Add new config keys** to both `core/config.py` and `.env.example`
- **Keep prompt templates** in `prompts/*.txt`, not inline in agent code
- **Write tests** in `tests/test_pipeline.py` for any new agent or utility

---

## 🧪 Running Tests

```bash
# All tests
pytest

# With coverage report
pytest --cov=. --cov-report=term-missing

# Verbose specific test
pytest tests/test_pipeline.py -v
```

---

## 📡 Web UI / SSE Protocol

`app.py` runs the pipeline in a background thread and streams events to the frontend via SSE.

```
POST /api/run  →  { job_id }
GET  /api/stream/<job_id>  →  SSE stream
```

**SSE event structure:**
```json
{"event": "phase",  "data": {"label": "📥 Phase 1: Intake"}}
{"event": "log",    "data": {"line": "Cloning repository..."}}
{"event": "done",   "data": {"success": true, "pr_url": "https://github.com/..."}}
```

The stream ends with a sentinel: `data: __DONE__`

---

## 🗺️ Adding a New Agent (Checklist)

- [ ] Create `agents/new_agent.py` with `class NewAgent` and a `run(ctx) -> ctx` method
- [ ] Add its output fields to `core/context.py` (add a new dataclass or field)
- [ ] Add its API key/config to `core/config.py` and `.env.example`
- [ ] Instantiate it in `orchestrator.py → _init_agents()`
- [ ] Call it in the appropriate phase in `orchestrator.run()`
- [ ] Add a prompt template to `prompts/` if it uses an LLM
- [ ] Write a test in `tests/test_pipeline.py`
- [ ] Update `README.md` agent table

---

## 🗺️ Adding a New Pipeline Phase (Checklist)

- [ ] Add the phase logic in `orchestrator.py` with a clear `log.info("\\n🔢 PHASE N: NAME")` header
- [ ] Add any new state fields to `core/context.py`
- [ ] Update the phase detector in `app.py → phase_keywords` for Web UI display
- [ ] Update the Architecture diagram in `README.md`
- [ ] Update `docs/TRD.md` data flow section

---

*Last updated: May 2026*
