# streamlit_app.py
# Feature 7: Diff Preview Mode + full Streamlit UI
# Replaces / supplements the Flask UI with a richer interface that:
#   - Accepts GitHub Issue URLs or manual task text (Feature 1)
#   - Shows a live diff preview before PR creation (Feature 7)
#   - Displays the cost breakdown after each run (Feature 8)
#   - Shows onboarding summary when available (Feature 6)

import sys
import os
import threading
import queue
import time

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import streamlit as st

# ── Page config ──────────────────────────────────────────────────
st.set_page_config(
    page_title="AI Code Agent",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom CSS ───────────────────────────────────────────────────
st.markdown("""
<style>
  .diff-add  { background:#0d2b1e; color:#4ade80; padding:2px 6px; font-family:monospace; }
  .diff-del  { background:#2b0d0d; color:#f87171; padding:2px 6px; font-family:monospace; }
  .diff-ctx  { color:#64748b;       padding:2px 6px; font-family:monospace; }
  .cost-badge { background:#1e293b; border:1px solid #334155; border-radius:6px;
                padding:6px 12px; font-size:.85rem; color:#94a3b8; }
  .phase-done   { color:#4ade80; }
  .phase-active { color:#facc15; font-weight:600; }
  .phase-wait   { color:#475569; }
</style>
""", unsafe_allow_html=True)

# ── Sidebar ──────────────────────────────────────────────────────
with st.sidebar:
    st.image("https://img.shields.io/badge/AI%20Code%20Agent-v2.0-6366f1?style=for-the-badge")
    st.markdown("### ⚙️ Pipeline Settings")

    dry_run  = st.toggle("Dry Run (no PR)", value=False,
                         help="Run all phases but skip PR creation")
    no_tests = st.toggle("Skip Tests",      value=False,
                         help="Faster iteration — skips pytest")
    require_approval = st.toggle("🔍 Require Diff Approval", value=True,
                                 help="Pause before PR creation to review diffs")

    st.markdown("---")
    st.markdown("### 🔑 Optional Keys")
    openrouter_key = st.text_input(
        "OpenRouter API Key",
        type="password",
        placeholder="sk-or-v1-…",
        help="Enables Prompt Optimizer (free tier available at openrouter.ai)",
    )

    st.markdown("---")
    st.markdown("""
**Agents:**
- ⚡ Prompt Optimizer (OpenRouter)
- 📥 Intake
- 📖 Onboarding
- 🧠 Memory
- 📋 Planner (NVIDIA NIM)
- 💻 Coder (NVIDIA NIM)
- ✅ Validator
- 🧪 Tests
- 🔒 Security
- 🔍 Reviewer (NVIDIA NIM)
- 🔀 PR Agent
""")

# ── Main area ─────────────────────────────────────────────────────
st.title("🤖 AI Multi-Agent GitHub Auto-Fix PR System")
st.caption("Paste a GitHub repo URL + task description or a GitHub Issue URL to get started.")

col1, col2 = st.columns([1, 1])

with col1:
    repo_url = st.text_input(
        "📦 GitHub Repository URL",
        placeholder="https://github.com/username/repository",
    )

with col2:
    task_input = st.text_area(
        "📝 Task / Issue URL",
        placeholder=(
            "Describe the change you want…\n"
            "OR paste a GitHub Issue URL: https://github.com/org/repo/issues/42"
        ),
        height=100,
    )

run_btn = st.button("▶ Run AI Agent", type="primary", use_container_width=True)

# ── Session state defaults ────────────────────────────────────────
for key, default in [
    ("run_result", None),
    ("log_lines", []),
    ("running", False),
    ("diffs", []),
    ("diff_approved", None),
    ("cost_summary", None),
    ("onboarding", None),
]:
    if key not in st.session_state:
        st.session_state[key] = default

# ──────────────────────────────────────────────────────────────────
# Pipeline runner (runs in background thread)
# ──────────────────────────────────────────────────────────────────

def _run_pipeline(repo_url: str, task: str, dry_run: bool, no_tests: bool,
                  openrouter_key: str, log_q: queue.Queue, result_q: queue.Queue,
                  diff_event: threading.Event, diff_approved_ref: list):
    """Background thread: runs the full pipeline."""
    try:
        from utils.logger import configure_logging
        configure_logging(level="INFO", fmt="pretty")

        from core.config import Settings
        from core.context import Context
        from orchestrator import Orchestrator

        # Inject optional openrouter key at runtime
        extra_env = {}
        if openrouter_key:
            extra_env["OPENROUTER_API_KEY"] = openrouter_key
        for k, v in extra_env.items():
            os.environ.setdefault(k, v)

        settings = Settings()
        settings.max_retries = 3

        ctx = Context(feature_request=task, repo_url=repo_url)

        orch = Orchestrator(settings)

        # Monkey-patch log to forward messages to queue
        import logging
        class QueueHandler(logging.Handler):
            def emit(self, record):
                log_q.put(self.format(record))

        root = logging.getLogger()
        qh = QueueHandler()
        qh.setFormatter(logging.Formatter("%(message)s"))
        root.addHandler(qh)

        # Run up to diff preview
        from utils.issue_reader import is_github_issue_url, extract_task_from_issue
        if is_github_issue_url(ctx.feature_request):
            log_q.put("🎫 Auto-triaging GitHub Issue…")
            extracted = extract_task_from_issue(ctx.feature_request, settings.github_token)
            if extracted:
                ctx.feature_request = extracted
                log_q.put(f"✅ Issue triaged: {ctx.feature_request[:80]}…")

        ctx = orch.run(ctx)

        # Feature 7: Diff Preview Gate
        if ctx.diffs and not dry_run:
            log_q.put(("__DIFF_READY__", ctx.diffs))  # Signal UI to show diffs
            diff_event.wait(timeout=300)  # Wait up to 5 min for user approval
            approved = diff_approved_ref[0]
            if not approved:
                log_q.put("❌ User rejected diffs — PR creation cancelled.")
                ctx.pr_url = None
            else:
                log_q.put("✅ Diffs approved — submitting PR…")
                ctx.diff_approved = True
                if not dry_run and ctx.diff_validation.is_valid:
                    ctx = orch.pr_agent.run(ctx)

        result_q.put(ctx)
    except Exception as e:
        log_q.put(f"❌ Pipeline error: {e}")
        result_q.put(None)


# ── Trigger pipeline ──────────────────────────────────────────────
if run_btn and repo_url and task_input and not st.session_state.running:
    st.session_state.running      = True
    st.session_state.log_lines    = []
    st.session_state.run_result   = None
    st.session_state.diffs        = []
    st.session_state.diff_approved = None
    st.session_state.cost_summary  = None
    st.session_state.onboarding    = None

    log_q         = queue.Queue()
    result_q      = queue.Queue()
    diff_event    = threading.Event()
    diff_approved_ref = [None]

    thread = threading.Thread(
        target=_run_pipeline,
        args=(repo_url, task_input, dry_run, no_tests,
              openrouter_key, log_q, result_q, diff_event, diff_approved_ref),
        daemon=True,
    )
    thread.start()
    st.session_state["_log_q"]           = log_q
    st.session_state["_result_q"]        = result_q
    st.session_state["_diff_event"]      = diff_event
    st.session_state["_diff_approved_ref"] = diff_approved_ref
    st.session_state["_thread"]          = thread

# ── Live log + phase display ──────────────────────────────────────
if st.session_state.running or st.session_state.run_result:

    col_log, col_phases = st.columns([3, 1])

    PHASE_LABELS = [
        ("optimize",  "⚡ Optimizer"),
        ("intake",    "📥 Intake"),
        ("onboard",   "📖 Onboarding"),
        ("index",     "📂 Indexing"),
        ("memory",    "🧠 Memory"),
        ("plan",      "📋 Planning"),
        ("context",   "🔗 Context"),
        ("code",      "💻 Coding"),
        ("syntax",    "✅ Syntax"),
        ("test",      "🧪 Tests"),
        ("security",  "🔒 Security"),
        ("review",    "🔍 Review"),
        ("memsave",   "💾 Memory Save"),
        ("pr",        "🔀 PR Creation"),
    ]

    PHASE_KEYWORDS = {
        "optimize": ["PROMPT OPTIMIZER"],
        "intake":   ["INTAKE"],
        "onboard":  ["ONBOARDING"],
        "index":    ["INDEX"],
        "memory":   ["MEMORY LOOKUP"],
        "plan":     ["PLANNING"],
        "context":  ["MULTI-FILE CONTEXT"],
        "code":     ["CODING"],
        "syntax":   ["SYNTAX VALIDATION"],
        "test":     ["RUNNING TESTS"],
        "security": ["SECURITY SCAN"],
        "review":   ["CODE REVIEW"],
        "memsave":  ["SAVING TO MEMORY"],
        "pr":       ["PULL REQUEST", "PR AGENT"],
    }

    with col_phases:
        st.markdown("#### Pipeline Phases")
        done_phases = set()
        current_phase = None
        for line in st.session_state.log_lines:
            upper = line.upper()
            for key, kws in PHASE_KEYWORDS.items():
                if any(kw in upper for kw in kws):
                    if current_phase and current_phase != key:
                        done_phases.add(current_phase)
                    current_phase = key

        for key, label in PHASE_LABELS:
            if key in done_phases:
                st.markdown(f'<span class="phase-done">✅ {label}</span>', unsafe_allow_html=True)
            elif key == current_phase:
                st.markdown(f'<span class="phase-active">⟳ {label}</span>', unsafe_allow_html=True)
            else:
                st.markdown(f'<span class="phase-wait">○ {label}</span>', unsafe_allow_html=True)

    with col_log:
        st.markdown("#### Live Logs")
        log_box = st.empty()

        # Drain queue
        if st.session_state.running:
            log_q    = st.session_state.get("_log_q")
            result_q = st.session_state.get("_result_q")

            if log_q:
                while not log_q.empty():
                    msg = log_q.get_nowait()

                    if isinstance(msg, tuple) and msg[0] == "__DIFF_READY__":
                        st.session_state.diffs = msg[1]
                        st.session_state.running = False
                        break

                    if msg == "__DIFF_READY__":
                        st.session_state.running = False
                        # diffs are in result — show preview
                        break

                    st.session_state.log_lines.append(msg)

            if result_q and not result_q.empty():
                ctx = result_q.get_nowait()
                st.session_state.run_result   = ctx
                st.session_state.running      = False
                if ctx:
                    st.session_state.diffs        = ctx.diffs
                    st.session_state.cost_summary = ctx.cost_tracker.summary() if ctx.cost_tracker else None
                    st.session_state.onboarding   = ctx.repo_onboarding

        log_text = "\n".join(st.session_state.log_lines[-120:])
        log_box.code(log_text, language="")

        if st.session_state.running:
            time.sleep(1.5)
            st.rerun()

# ── Feature 7: Diff Preview Gate ─────────────────────────────────
if st.session_state.diffs and st.session_state.diff_approved is None and require_approval:
    st.markdown("---")
    st.subheader("🔍 Diff Preview — Approve before PR creation")
    st.info("Review the AI-generated changes below. Click **Approve** to create the PR or **Reject** to cancel.")

    for diff in st.session_state.diffs:
        with st.expander(f"📄 `{diff.file_path}`", expanded=True):
            # Build unified-diff-style view
            original_lines = (diff.original_content or "").splitlines()
            new_lines      = (diff.new_content      or "").splitlines()

            import difflib
            html_lines = []
            for line in difflib.unified_diff(
                original_lines, new_lines,
                fromfile=f"a/{diff.file_path}",
                tofile=f"b/{diff.file_path}",
                lineterm="",
            ):
                if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
                    html_lines.append(f'<div class="diff-ctx">{line}</div>')
                elif line.startswith("+"):
                    html_lines.append(f'<div class="diff-add">{line}</div>')
                elif line.startswith("-"):
                    html_lines.append(f'<div class="diff-del">{line}</div>')
                else:
                    html_lines.append(f'<div class="diff-ctx">{line}</div>')

            if html_lines:
                st.markdown("\n".join(html_lines), unsafe_allow_html=True)
            else:
                st.code(diff.new_content or "", language="python")

    col_a, col_r, _ = st.columns([1, 1, 3])
    with col_a:
        if st.button("✅ Approve & Create PR", type="primary"):
            st.session_state.diff_approved = True
            st.session_state.running = True
            ref = st.session_state.get("_diff_approved_ref")
            evt = st.session_state.get("_diff_event")
            if ref is not None: ref[0] = True
            if evt: evt.set()
            st.success("Diffs approved! PR creation in progress…")
            st.rerun()
    with col_r:
        if st.button("❌ Reject Changes"):
            st.session_state.diff_approved = False
            st.session_state.running = True
            ref = st.session_state.get("_diff_approved_ref")
            evt = st.session_state.get("_diff_event")
            if ref is not None: ref[0] = False
            if evt: evt.set()
            st.warning("Changes rejected. No PR will be created.")
            st.rerun()

# ── Result banner ─────────────────────────────────────────────────
ctx_result = st.session_state.run_result
if ctx_result is not None:
    st.markdown("---")

    if ctx_result.pr_url:
        st.success(f"✅ **Pipeline complete!** Pull Request created.")
        st.markdown(f"🔗 [View Pull Request on GitHub]({ctx_result.pr_url})", unsafe_allow_html=False)
    elif ctx_result.errors:
        st.error("❌ Pipeline encountered errors. Check logs above.")
        for e in ctx_result.errors:
            st.code(e)
    else:
        st.info("✅ Pipeline complete (dry run or no PR required).")

    # Feature 6: Onboarding Summary
    if st.session_state.onboarding:
        with st.expander("📖 Repo Onboarding Summary (cached for future runs)"):
            st.markdown(st.session_state.onboarding)

    # Feature 8: Cost Report
    if st.session_state.cost_summary:
        st.markdown("---")
        st.subheader("💰 API Cost Estimate")
        summary = st.session_state.cost_summary

        cost_cols = st.columns(3)
        cost_cols[0].metric("Total Tokens",  f"{summary['total_tokens']:,}")
        cost_cols[1].metric("Est. Cost",     f"${summary['total_cost_usd']:.4f}")
        cost_cols[2].metric("Phases Tracked", len(summary["phases"]))

        if summary["phases"]:
            import pandas as pd
            df = pd.DataFrame(summary["phases"])
            df.columns = ["Phase", "Model", "Input Tokens", "Output Tokens", "Cost (USD)"]
            st.dataframe(df, use_container_width=True)
