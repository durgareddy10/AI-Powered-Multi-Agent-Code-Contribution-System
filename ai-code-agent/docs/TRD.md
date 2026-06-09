# Technical Requirements Document (TRD)
# AI Multi-Agent GitHub Auto-Fix PR System

---

## 1. System Overview

The AI Code Agent is a Python-based multi-agent pipeline that orchestrates six specialized AI agents to autonomously fix code in a GitHub repository and raise a Pull Request. The system uses a shared `Context` object to pass state between agents, a `RetryManager` for self-correction, and ChromaDB as a local vector memory store.

---

## 2. Technology Stack

| Layer | Technology | Version | Purpose |
|-------|-----------|---------|---------|
| **Language** | Python | 3.11+ | Core system language |
| **Web Framework** | Flask | Latest | Web UI server |
| **LLM — Planning/Review** | Google Gemini 2.0 Flash | `≥ 0.7` | Planner & Reviewer agents |
| **LLM — Code Generation** | NVIDIA NIM (`moonshotai/kimi-k2.6`) | `≥ 2.31` | Coder agent (cloud inference via NVIDIA NIM API) |
| **LLM — Debugging** | Groq (`llama-3.1-8b-instant`) | `≥ 0.9` | Debugger agent |
| **GitHub Integration** | PyGithub | `≥ 2.1` | PR creation, branch management |
| **Git Operations** | GitPython | `≥ 3.1.40` | Clone, commit, push |
| **Vector Memory** | ChromaDB | `≥ 0.5` | Semantic memory / RAG |
| **Security Scanning** | Bandit | `≥ 1.7` | SAST for Python |
| **Config Management** | pydantic-settings | `≥ 2.0` | `.env` loading & validation |
| **Testing** | pytest + pytest-cov | `≥ 8.0` | Test runner |
| **HTTP** | requests | `≥ 2.31` | External API calls |

---

## 3. System Architecture

### 3.1 Module Structure

```
ai-code-agent/
│
├── main.py                    # CLI entry point (argparse)
├── orchestrator.py            # Pipeline controller (Orchestrator class)
├── app.py                     # Flask Web UI + SSE streaming
│
├── agents/                    # Specialized AI agents
│   ├── __init__.py
│   ├── intake.py              # IntakeAgent — clone & inspect repo
│   ├── planner.py             # PlannerAgent — Gemini planning
│   ├── coder.py               # CoderAgent — NVIDIA NIM code generation
│   ├── debugger.py            # DebuggerAgent — Groq debugging
│   ├── reviewer.py            # ReviewerAgent — Gemini code review
│   └── pr_agent.py            # PRAgent — GitHub PR creation
│
├── core/                      # Shared system infrastructure
│   ├── __init__.py
│   ├── config.py              # Settings (pydantic-settings from .env)
│   ├── context.py             # Context dataclass (shared pipeline state)
│   ├── memory.py              # ChromaDB memory layer
│   └── retry_mgr.py           # RetryManager (self-correction loop)
│
├── utils/                     # Utilities (stateless helpers)
│   ├── __init__.py
│   ├── indexer.py             # AST parsing & file indexing
│   ├── validator.py           # Python syntax validation
│   ├── test_runner.py         # Subprocess test execution
│   ├── security.py            # Bandit SAST scanner wrapper
│   └── logger.py              # Structured logging (pretty + JSON)
│
├── prompts/                   # LLM prompt templates
│   ├── plan.txt               # Planner prompt
│   ├── code.txt               # Coder prompt
│   ├── debug.txt              # Debugger prompt
│   ├── review.txt             # Reviewer prompt
│   └── pr_body.txt            # PR description template
│
├── templates/                 # Flask HTML templates
│   └── index.html             # Single-page Web UI
│
├── tests/                     # Unit and integration tests
│   ├── conftest.py            # pytest fixtures
│   └── test_pipeline.py       # Pipeline integration tests
│
├── docs/                      # Project documentation
│   ├── PRD.md                 # Product Requirements Document
│   └── TRD.md                 # Technical Requirements Document (this file)
│
├── .env                       # Local secrets (not committed)
├── .env.example               # Template for .env
├── .gitignore                 # Git exclusions
├── requirements.txt           # Python dependencies
├── pytest.ini                 # pytest configuration
├── README.md                  # Project overview & quick start
└── CLAUDE.md                  # AI assistant conventions
```

### 3.2 Data Flow

```
CLI / Web UI
    │
    ▼
Context (created)
    │
    ▼
Orchestrator.run(ctx)
    │
    ├─ Phase 1:  IntakeAgent.run(ctx)          → ctx.repo populated
    ├─ Phase 2:  build_ast_summary()           → ctx.code_index.ast_summary
    ├─ Phase 3:  memory.retrieve_similar_fixes → ctx.memory.past_fixes
    ├─ Phase 4:  PlannerAgent.run(ctx)         → ctx.plan populated
    │
    │   ┌─────── RETRY LOOP (max 3) ──────────────────────────────┐
    ├─ Phase 5:  CoderAgent.run(ctx)           → ctx.diffs populated
    ├─ Phase 6:  validate_diff(ctx.diffs)      → ctx.diff_validation
    ├─ Phase 7:  run_tests()                   → ctx.test_result
    │   └─────────────────────────── (fail → DebuggerAgent) ──────┘
    │
    ├─ Phase 8:  run_security_scan()           → ctx.security_report
    ├─ Phase 9:  ReviewerAgent.run(ctx)        → ctx.review_report
    ├─ Phase 10: memory.store_fix()
    └─ Phase 11: PRAgent.run(ctx)             → ctx.pr_url
```

---

## 4. Core Data Structures

### 4.1 Context (`core/context.py`)

The `Context` dataclass is the single source of truth passed between all agents:

```python
@dataclass
class Context:
    feature_request: str          # Natural-language task
    repo_url: str                 # GitHub repo URL
    repo: RepoInfo | None         # Cloned repo metadata (set by IntakeAgent)
    plan: list[PlanTask]          # Step-by-step task list (set by PlannerAgent)
    diffs: list[FileDiff]         # File diffs/patches (set by CoderAgent)
    diff_validation: ValidationReport
    test_result: TestResult | None
    security_report: SecurityReport
    review_report: ReviewReport
    memory: MemoryContext
    code_index: CodeIndex
    pr_url: str | None
    retry_strategy: RetryStrategy
    errors: list[str]
```

### 4.2 Key Sub-Structures

```python
@dataclass
class RepoInfo:
    url: str
    working_dir: str
    language: str              # "python", "javascript", etc.
    framework: str | None
    test_command: str          # "pytest", "npm test", etc.
    file_map: dict[str, str]   # {relative_path: file_content}

@dataclass
class FileDiff:
    file_path: str             # Relative path in repo
    diff: str                  # Unified diff format
    new_content: str           # Full new file content

@dataclass
class RetryStrategy:
    current_attempt: int
    max_attempts: int          # Default: 3
    route_to: str              # "coder" | "debugger"
    last_failure_reason: str | None
```

---

## 5. Agent Specifications

### 5.1 IntakeAgent
- **Model**: None (deterministic)
- **Input**: `ctx.repo_url`
- **Output**: `ctx.repo` (RepoInfo)
- **Operations**: `git clone`, language detection, test command detection

### 5.2 PlannerAgent
- **Model**: Gemini 2.0 Flash
- **Input**: `ctx.feature_request`, `ctx.repo`, `ctx.code_index`, `ctx.memory`
- **Output**: `ctx.plan` (list[PlanTask])
- **Prompt**: `prompts/plan.txt`

### 5.3 CoderAgent
- **Model**: NVIDIA NIM `moonshotai/kimi-k2.6` (cloud API at `https://integrate.api.nvidia.com/v1`)
- **Input**: `ctx.plan`, `ctx.repo.file_map`, `ctx.retry_strategy.debug_instructions`
- **Output**: `ctx.diffs` (list[FileDiff])
- **Prompt**: `prompts/code.txt`

### 5.4 DebuggerAgent
- **Model**: Groq `llama-3.1-8b-instant`
- **Input**: `ctx.test_result`, `ctx.diff_validation`, `ctx.diffs`
- **Output**: `ctx.retry_strategy.debug_instructions`
- **Prompt**: `prompts/debug.txt`

### 5.5 ReviewerAgent
- **Model**: Gemini 2.0 Flash
- **Input**: `ctx.diffs`, `ctx.plan`, `ctx.feature_request`
- **Output**: `ctx.review_report` — JSON `{approved: bool, score: int, feedback: str}`
- **Prompt**: `prompts/review.txt`

### 5.6 PRAgent
- **Libraries**: PyGithub + GitPython + Gemini (PR body generation)
- **Input**: `ctx.diffs`, `ctx.plan`, `ctx.repo_url`
- **Output**: `ctx.pr_url`
- **Branch naming**: `ai-fix/{timestamp}-{slug}`

---

## 6. Retry & Self-Correction Logic

```
Failure Type       →  Route To     →  Action
─────────────────────────────────────────────────────
syntax_error       →  coder        →  Re-code with syntax error context
test_failure       →  debugger     →  Debug → re-code with debug instructions
coder_crash        →  coder        →  Retry coder (up to max_attempts)
review_rejection   →  coder        →  Re-code with review feedback
```

**RetryManager API:**
```python
class RetryManager:
    def record_failure(self, reason: str) -> None
    def is_exhausted(self) -> bool       # True when current_attempt >= max_attempts
    def get_route(self) -> str           # "coder" | "debugger"
```

---

## 7. Memory Layer (`core/memory.py`)

**ChromaDB Collections:**

| Collection | Content |
|------------|---------|
| `fixes` | Past successful fixes (embedded by task description) |
| `conventions` | Per-repo code conventions |

**Memory API:**
```python
class MemoryManager:
    def retrieve_similar_fixes(self, task: str, n=3) -> list[str]
    def get_repo_conventions(self, repo_url: str) -> list[str]
    def store_fix(self, repo_url: str, task: str, summary: str) -> None
```

---

## 8. Configuration (`core/config.py`)

```python
class Settings(BaseSettings):
    nvidia_api_key: str                      # NVIDIA NIM (Coder)
    nvidia_model: str = "moonshotai/kimi-k2.6"
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_planner_api_key: str              # NVIDIA NIM (Planner + Reviewer)
    nvidia_planner_model: str = "meta/llama-3.3-70b-instruct"
    groq_api_key: str                        # Groq (Debugger)
    openrouter_api_key: str = ""             # OpenRouter (Prompt Optimizer, optional)
    openrouter_primary_model: str = "qwen/qwen-2.5-72b-instruct:free"
    openrouter_fallback_model: str = "deepseek/deepseek-chat"
    github_token: str
    github_username: str
    max_retries: int = 3
    chroma_db_path: str = "./chroma_db"
    enable_bandit: bool = True
    enable_semgrep: bool = False
    log_level: str = "INFO"
    log_format: str = "pretty"   # "pretty" | "json"
```

---

## 9. Flask API Endpoints (`app.py`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/` | Serves Web UI |
| `POST` | `/api/run` | Start pipeline, returns `{job_id}` |
| `GET` | `/api/stream/<job_id>` | SSE log stream for a job |

**SSE Event Types:**
```
{"event": "status",  "data": {"phase": "Starting", "message": "..."}}
{"event": "phase",   "data": {"label": "📥 Phase 1: Intake"}}
{"event": "log",     "data": {"line": "..."}}
{"event": "done",    "data": {"success": true, "pr_url": "..."}}
```

---

## 10. Security Considerations

| Risk | Mitigation |
|------|------------|
| API key exposure | Stored in `.env`, excluded via `.gitignore` |
| Malicious repo code | Cloned in temp directory; repo code never executed |
| GitHub token scope | Minimum: `repo` + `pull_requests` scopes |
| Bandit false positives | Reported but do not block PR in hackathon mode |

---

## 11. Testing Strategy

| Type | File | Coverage |
|------|------|----------|
| Unit | `tests/test_pipeline.py` | RetryManager, Validator, Context init |
| Integration | `tests/test_pipeline.py` | Full dry-run on a test repo |
| Manual | README checklist | Web UI, PR creation on GitHub |

---

## 12. Deployment Notes

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure environment
copy .env.example .env   # Fill in API keys
# Required keys: NVIDIA_API_KEY, NVIDIA_PLANNER_API_KEY, GROQ_API_KEY,
#                GITHUB_TOKEN, GITHUB_USERNAME

# 3. Run CLI
python main.py --repo <github_url> --task "<task>"

# 4. Run Web UI
python app.py
# Open: http://localhost:5000
```

**Environment Requirements:**

| Requirement | Detail |
|-------------|--------|
| Python | 3.11+ |
| RAM | 4GB min |
| Disk | ~200MB for ChromaDB |
| Network | Required for GitHub, NVIDIA NIM API, Groq API |
| NVIDIA NIM | Cloud API — no local GPU or Ollama required |

---

*Document Version: 1.0 | Created: May 2026*
