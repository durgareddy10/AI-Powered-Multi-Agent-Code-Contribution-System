# 🤖 AI Multi-Agent GitHub Auto-Fix PR System

> An autonomous multi-agent AI system that takes a GitHub repository URL and a task description, analyzes the repo, modifies the code, validates the fix, and automatically raises a Pull Request — with zero human intervention.

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue?logo=python)](https://www.python.org/)
[![NVIDIA NIM](https://img.shields.io/badge/NVIDIA%20NIM-kimi--k2.6-76b900?logo=nvidia)](https://build.nvidia.com/)
[![Groq](https://img.shields.io/badge/Groq-llama--3.1--8b-purple)](https://console.groq.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow)](LICENSE)

---

## 🏗️ Architecture

```
INPUT (repo URL + task description)
          │
          ▼
┌─────────────────────────────────────────────────────────────┐
│                        ORCHESTRATOR                          │
│                                                              │
│  [Intake] → [Index] → [Memory] → [Plan]                     │
│                                    │                         │
│                              ┌─────▼──────┐                 │
│                              │    Code    │ ◄──────────┐    │
│                              └─────┬──────┘            │    │
│                                    │                   │    │
│                              ┌─────▼──────┐            │    │
│                              │  Validate  │            │    │
│                              └─────┬──────┘            │    │
│                                    │                   │    │
│                              ┌─────▼──────┐            │    │
│                              │   Tests    │            │    │
│                              └─────┬──────┘            │    │
│                                    │ (fail)            │    │
│                              ┌─────▼──────┐            │    │
│                              │  Debugger  │────────────┘    │
│                              └────────────┘                  │
│                                    │ (pass)                  │
│                       [Security] → [Review] → [Memory Save] │
│                                                   │          │
│                                              [PR Agent]      │
└─────────────────────────────────────────────────────────────┘
```

---

## 🤖 Agents

| Agent | Model | Responsibility |
|-------|-------|----------------|
| **Intake** | — (deterministic) | Clone repo, detect language/framework/test command |
| **Planner** | NVIDIA NIM (llama-3.3-70b-instruct) | Analyze task, create atomic implementation plan |
| **Coder** | NVIDIA NIM (moonshotai/kimi-k2.6) | Read files, generate code fixes, apply changes |
| **Debugger** | Groq (llama-3.1-8b-instant) | Analyze failures, create specific fix instructions |
| **Reviewer** | NVIDIA NIM (llama-3.3-70b-instruct) | Code quality assessment, approval/rejection |
| **PR Agent** | PyGithub + NVIDIA NIM | Commit, push branch, create GitHub PR |

---

## ⚡ Quick Start

### 1. Prerequisites

```bash
# Python 3.11+
python --version

# No local model server required!
# The Coder agent uses NVIDIA NIM cloud API (moonshotai/kimi-k2.6).
# Make sure you have an NVIDIA_API_KEY from https://build.nvidia.com/
```

### 2. Install Dependencies

```bash
cd ai-code-agent
pip install -r requirements.txt
```

### 3. Configure Environment

```bash
# Copy the example env file
copy .env.example .env   # Windows
cp .env.example .env     # Mac/Linux

# Edit .env with your API keys
notepad .env             # Windows
nano .env                # Mac/Linux
```

Required keys in `.env`:
```env
NVIDIA_API_KEY=your_nvidia_nim_api_key_here
NVIDIA_PLANNER_API_KEY=your_nvidia_nim_api_key_here
GROQ_API_KEY=your_groq_api_key_here
GITHUB_TOKEN=your_github_personal_access_token
GITHUB_USERNAME=your_github_username
```

### 4. Get API Keys

| Service | URL | Notes |
|---------|-----|-------|
| NVIDIA NIM | https://build.nvidia.com/ | Free credits available; `moonshotai/kimi-k2.6` for coding, `llama-3.3-70b-instruct` for planning |
| Groq | https://console.groq.com/keys | Free tier available |
| GitHub Token | https://github.com/settings/tokens | Needs `repo` + `pull_requests` scopes |

### 5. Run It!

**CLI Mode:**
```bash
# Full run with PR creation
python main.py --repo https://github.com/user/project --task "Fix failing authentication tests"

# Dry run (no PR created)
python main.py --repo https://github.com/user/project --task "Add /health endpoint" --dry-run

# Skip tests (faster iteration)
python main.py --repo https://github.com/user/project --task "Fix bug" --no-tests

# Debug mode
python main.py --repo https://github.com/user/project --task "Fix bug" --log-level DEBUG
```

**Web UI Mode:**
```bash
python app.py
# Open your browser at: http://localhost:5000
```

---

## 📁 Project Structure

```
ai-code-agent/
│
├── main.py                    # CLI entry point
├── orchestrator.py            # Pipeline controller
├── app.py                     # Flask Web UI + SSE streaming
│
├── agents/                    # Specialized AI agents
│   ├── __init__.py
│   ├── intake.py              # Clone & inspect repo
│   ├── planner.py             # NVIDIA NIM planning agent
│   ├── coder.py               # NVIDIA NIM coding agent
│   ├── debugger.py            # Groq debug agent
│   ├── reviewer.py            # NVIDIA NIM review agent
│   └── pr_agent.py            # GitHub PR creation
│
├── core/                      # Shared infrastructure
│   ├── __init__.py
│   ├── config.py              # Settings from .env
│   ├── context.py             # Shared pipeline state
│   ├── memory.py              # ChromaDB memory layer
│   └── retry_mgr.py           # Self-correction loop
│
├── utils/                     # Stateless helpers
│   ├── __init__.py
│   ├── indexer.py             # File indexing & AST parsing
│   ├── validator.py           # Syntax validation
│   ├── test_runner.py         # Test execution
│   ├── security.py            # Bandit security scan
│   └── logger.py              # Structured logging
│
├── prompts/                   # LLM prompt templates
│   ├── plan.txt
│   ├── code.txt
│   ├── debug.txt
│   ├── review.txt
│   └── pr_body.txt
│
├── templates/                 # Flask HTML templates
│   └── index.html             # Web UI
│
├── tests/                     # Test suite
│   ├── conftest.py
│   └── test_pipeline.py
│
├── docs/                      # Documentation
│   ├── PRD.md                 # Product Requirements Document
│   └── TRD.md                 # Technical Requirements Document
│
├── .env                       # Your secrets (never commit!)
├── .env.example               # Configuration template
├── .gitignore
├── requirements.txt
├── pytest.ini
├── README.md                  # This file
└── CLAUDE.md                  # AI assistant conventions
```

---

## 🔄 Self-Correction Loop

The system automatically retries on failures (up to 3 attempts by default):

```
Syntax Error   →  Coder (fix syntax)
Test Failure   →  Debugger → Coder (debug-guided fix)
Security Issue →  Debugger → Coder (security fix)
Review Reject  →  Coder (quality improvement)
```

---

## ⚙️ CLI Options

```
python main.py [OPTIONS]

Required:
  --repo, -r      GitHub repository URL
  --task, -t      Task/fix description

Optional:
  --dry-run       Run agents but skip PR creation
  --no-tests      Skip test execution
  --no-security   Skip security scan
  --max-retries   Override max retry count (default: 3)
  --log-level     DEBUG | INFO | WARNING | ERROR
  --log-format    pretty | json
```

---

## 🔒 Security Notes

- API keys are stored in `.env` (never committed to git)
- `.gitignore` excludes `.env` and `chroma_db/`
- GitHub token needs minimum `repo` and `pull_requests` scopes
- Bandit scans generated code for common Python vulnerabilities

---

## 🐛 Troubleshooting

**NVIDIA NIM connection error**
```bash
# Verify your API key is set correctly in .env
# NVIDIA_API_KEY=...
# Test the endpoint:
curl -H "Authorization: Bearer $NVIDIA_API_KEY" https://integrate.api.nvidia.com/v1/models
```

**NVIDIA NIM / Gemini API quota exceeded**
- NVIDIA NIM free tier has rate limits; wait or use `--no-tests` for faster runs

**Git push failed**
- Ensure your GitHub token has `repo` scope (not just `public_repo`)
- Check that you have write access to the target repository

**ChromaDB errors**
- Delete `./chroma_db/` folder and retry
- Or set `CHROMA_DB_PATH=./chroma_db_new` in `.env`

---

## 📚 Documentation

- [PRD — Product Requirements Document](docs/PRD.md)
- [TRD — Technical Requirements Document](docs/TRD.md)
- [CLAUDE.md — AI assistant conventions](CLAUDE.md)

---

## 🧪 Running Tests

```bash
# Run all tests
pytest

# With coverage
pytest --cov=. --cov-report=term-missing

# Run a specific test
pytest tests/test_pipeline.py::test_context_init -v
```

---

## 📄 License

MIT License — Build, fork, hack freely.

---

*Built with ❤️ using NVIDIA NIM, Groq, and the GitHub API.*
