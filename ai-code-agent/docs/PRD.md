# Product Requirements Document (PRD)
# AI Multi-Agent GitHub Auto-Fix PR System

---

## 1. Overview

### 1.1 Product Summary

**AI Code Agent** is an autonomous multi-agent AI system designed to automatically analyze GitHub repositories, identify and fix code issues, validate the changes, and submit a Pull Request — all without human intervention. It bridges the gap between natural-language task descriptions and production-ready code changes.

### 1.2 Problem Statement

Modern engineering teams spend significant time on repetitive code fixes, debugging cycles, and review iterations. Developers write a task like _"Fix failing authentication tests"_ but must manually dig through the repo, understand context, write fixes, test, and create a PR. This is slow, error-prone, and not scalable.

### 1.3 Solution

A pipeline of specialized AI agents — each with a defined role — that collaborates to:

1. Understand the repository structure
2. Plan the required changes using LLMs
3. Generate the actual code changes
4. Validate and test the changes
5. Debug failures automatically
6. Review code quality
7. Create a pull request on GitHub

---

## 2. Goals & Non-Goals

### ✅ Goals

- Autonomously fix bugs, add features, and refactor code via a natural-language prompt
- Support Python repositories (primary), extensible to others
- Integrate with GitHub (clone → fix → PR) end-to-end
- Provide a Web UI (Flask) and a CLI for flexibility
- Self-correct via a retry loop when tests or reviews fail
- Maintain memory of past fixes using a local vector database (ChromaDB)
- Be hackathon-ready: fast setup, minimal configuration

### ❌ Non-Goals (v1)

- Multi-repo changes in a single pipeline run
- Real-time collaborative editing with a human in the loop
- Support for non-GitHub VCS (GitLab, Bitbucket) — planned for v2
- CI/CD integration (e.g., triggering on GitHub Actions) — planned for v2
- Full test coverage generation from scratch

---

## 3. Target Users

| User Type | Description |
|-----------|-------------|
| **Solo Developer** | Wants to automate repetitive fixes without spending time on boilerplate debugging |
| **Hackathon Participants** | Need to rapidly prototype and fix code with minimal friction |
| **Engineering Teams** | Want an AI-assisted code review and fix pipeline for their repos |
| **Open Source Maintainers** | Need to auto-triage and fix issues from contributors |

---

## 4. User Stories

### Primary User Stories

| ID | As a... | I want to... | So that... |
|----|---------|-------------|------------|
| US-01 | Developer | Point the agent at a GitHub repo and give it a task | It autonomously fixes the code and opens a PR |
| US-02 | Developer | Run the pipeline in dry-run mode | I can preview changes without creating a PR |
| US-03 | Developer | See real-time progress in the Web UI | I know what phase the pipeline is in |
| US-04 | Developer | Skip tests or security scans via flags | I can iterate faster during development |
| US-05 | Engineering Lead | See a self-correction loop in action | The system recovers from test failures without human input |
| US-06 | Developer | Have past fix patterns remembered | The system learns from previous runs and applies those learnings |

### Secondary User Stories

| ID | As a... | I want to... | So that... |
|----|---------|-------------|------------|
| US-07 | Developer | Configure all API keys in a single `.env` file | Setup is simple and consistent |
| US-08 | Developer | Read structured logs in the terminal or browser | I can debug pipeline failures easily |
| US-09 | Team Lead | View the PR created by the agent on GitHub | I can review, approve, or close it like any other PR |

---

## 5. Features & Requirements

### 5.1 Functional Requirements

#### FR-01: Repository Ingestion (Intake Agent)
- Clone any public GitHub repository via HTTPS
- Detect language (Python, JS, etc.), framework, and test command
- Generate a file map of the cloned repo

#### FR-02: Repository Indexing (Indexer Utility)
- Build an AST summary of all Python files
- Map file paths to their classes, functions, and imports

#### FR-03: Memory & Context Retrieval (Memory / ChromaDB)
- Retrieve semantically similar past fixes for the current task
- Retrieve stored repo conventions
- Store new fixes after successful pipeline runs

#### FR-04: Planning (Planner Agent — Gemini)
- Accept a natural-language task description
- Produce a step-by-step implementation plan
- Return an ordered list of atomic tasks with target files

#### FR-05: Code Generation (Coder Agent — NVIDIA NIM)
- Read relevant files from the cloned repo
- Apply diffs/patches based on the plan
- Handle multi-file changes

#### FR-06: Syntax Validation (Validator Utility)
- Validate generated diffs for Python syntax correctness
- Reject changes with syntax errors and trigger a retry

#### FR-07: Test Execution (Test Runner Utility)
- Run the repo's test suite (pytest or detected test command)
- Report pass/fail and list failing test names

#### FR-08: Debugging (Debugger Agent — Groq)
- Analyze test failure logs
- Generate specific fix instructions for the Coder agent
- Trigger re-coding with debug context

#### FR-09: Security Scanning (Security Utility — Bandit)
- Run Bandit SAST scan on changed Python files
- Report vulnerability severity and location

#### FR-10: Code Review (Reviewer Agent — Gemini)
- Review code changes for quality, readability, correctness
- Score the change 1–10
- Approve or reject with feedback

#### FR-11: PR Creation (PR Agent — GitHub API)
- Create a new branch from the repo's default branch
- Commit all diffs
- Push branch and open a GitHub Pull Request
- Return the PR URL

#### FR-12: Web UI (Flask App)
- Form to enter GitHub repo URL, task, and flags
- Real-time log streaming via Server-Sent Events (SSE)
- Phase indicator showing current pipeline stage
- Display PR URL on success

#### FR-13: CLI Interface (main.py)
- `--repo` and `--task` required arguments
- `--dry-run`, `--no-tests`, `--no-security`, `--max-retries`, `--log-level`, `--log-format` optional flags

### 5.2 Non-Functional Requirements

| Category | Requirement |
|----------|-------------|
| **Performance** | Pipeline must complete within 10 minutes for a typical small repo |
| **Reliability** | Self-correction loop with up to 3 retries on failure |
| **Security** | API keys stored in `.env`, never logged or committed |
| **Extensibility** | Agents are modular and independently replaceable |
| **Observability** | Structured logging with JSON and pretty modes |
| **Compatibility** | Python 3.11+, Windows/macOS/Linux |

---

## 6. Pipeline Flow

```
User Input (repo URL + task description)
          │
          ▼
    ┌──────────────┐
    │  INTAKE      │  Clone repo, detect language/framework/tests
    └──────┬───────┘
           │
    ┌──────▼───────┐
    │  INDEX       │  AST parse, build file map
    └──────┬───────┘
           │
    ┌──────▼───────┐
    │  MEMORY      │  Retrieve similar fixes & repo conventions
    └──────┬───────┘
           │
    ┌──────▼───────┐
    │  PLAN        │  Gemini generates step-by-step task plan
    └──────┬───────┘
           │
    ┌──────▼───────┐◄─────────────────────────┐
    │  CODE        │  NVIDIA NIM generates diffs│
    └──────┬───────┘                           │
           │                                   │
    ┌──────▼───────┐                           │
    │  VALIDATE    │  Syntax check             │
    └──────┬───────┘  (fail → retry coder)     │
           │                                   │
    ┌──────▼───────┐                           │
    │  TEST        │  Run test suite            │
    └──────┬───────┘  (fail → debugger) ───────┘
           │
    ┌──────▼───────┐
    │  SECURITY    │  Bandit SAST scan
    └──────┬───────┘
           │
    ┌──────▼───────┐
    │  REVIEW      │  Gemini code review
    └──────┬───────┘
           │
    ┌──────▼───────┐
    │ MEMORY SAVE  │  Store fix for future runs
    └──────┬───────┘
           │
    ┌──────▼───────┐
    │  PR AGENT    │  Commit, push, open PR
    └──────────────┘
```

---

## 7. Success Metrics

| Metric | Target |
|--------|--------|
| End-to-end pipeline success rate | > 70% on well-defined tasks |
| Self-correction recovery rate | > 50% of failures fixed in ≤ 2 retries |
| Average pipeline completion time | < 5 minutes for small repos |
| PR creation success rate | 100% when diffs are valid |
| Web UI availability | 100% during local session |

---

## 8. Constraints & Assumptions

- **API Rate Limits**: Gemini free tier limits may throttle large repos; users should use `--no-tests` for faster runs
- **NVIDIA NIM API**: Coder agent requires a valid `NVIDIA_API_KEY` with access to `moonshotai/kimi-k2.6`
- **Public Repos**: Intake agent can only clone public repos or repos the GitHub token has read access to
- **Python Primary**: Deep AST indexing and Bandit scanning only works on Python repos currently
- **GitHub Token Scope**: Token must have `repo` and `pull_requests` scopes

---

## 9. Future Roadmap (v2+)

| Feature | Priority |
|---------|----------|
| Support for JavaScript/TypeScript repos | High |
| GitLab and Bitbucket integration | Medium |
| GitHub Actions trigger on issue creation | High |
| Slack/Discord notification on PR creation | Low |
| Web dashboard with run history | Medium |
| Multi-file atomic transaction support | High |
| Cost estimation per pipeline run | Low |

---

*Document Version: 1.0 | Created: May 2026*
