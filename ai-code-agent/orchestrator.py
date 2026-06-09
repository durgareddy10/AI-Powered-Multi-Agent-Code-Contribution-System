# orchestrator.py
# Pipeline controller — integrates all 8 new features while preserving
# the original 11-phase architecture.
#
# New integrations:
#   Phase 0.5 — Feature 1: Issue Auto-Triage
#   Phase 1.5 — Feature 6: Repo Onboarding Summary
#   Phase 2   — Feature 2: Smart File Selector (semantic)
#   Phase 4   — Feature 3: Multi-file Context Awareness
#   Phase 5-7 — Feature 4: Partial Retry (only failed files)
#   Phase 11  — Feature 5: Memory Feedback Loop (post-PR merge check)
#   All phases — Feature 8: Cost Estimator

import os
import sys
from core.context import Context, ValidationReport, SecurityReport
from core.retry_mgr import RetryManager
from core.memory import get_memory
from utils.logger import get_logger, Timer
from utils.indexer import build_ast_summary
from utils.validator import validate_diff
from utils.test_runner import run_tests
from utils.security import run_security_scan
from utils.cost_tracker import CostTracker

log = get_logger("orchestrator")


class Orchestrator:
    """
    Executes the full AI multi-agent pipeline.
    Creates and wires up all agents, manages the retry loop.
    """

    def __init__(self, settings):
        self.settings = settings
        self._init_agents()

    def _init_agents(self):
        """Lazy-initialize all agents."""
        from agents.intake import IntakeAgent
        from agents.planner import PlannerAgent
        from agents.coder import CoderAgent
        from agents.debugger import DebuggerAgent
        from agents.reviewer import ReviewerAgent
        from agents.pr_agent import PRAgent
        from agents.prompt_optimizer import PromptOptimizerAgent
        from utils.smart_selector import get_smart_selector
        from openai import OpenAI

        self.intake   = IntakeAgent()
        self.planner  = PlannerAgent(api_key=self.settings.nvidia_planner_api_key)
        self.coder    = CoderAgent(
            api_key=self.settings.nvidia_api_key,
            model=self.settings.nvidia_model,
            base_url=self.settings.nvidia_base_url,
        )
        self.debugger = DebuggerAgent(api_key=self.settings.groq_api_key)
        self.reviewer = ReviewerAgent(api_key=self.settings.nvidia_planner_api_key)
        self.pr_agent = PRAgent(
            github_token=self.settings.github_token,
            github_username=self.settings.github_username,
            gemini_api_key=self.settings.nvidia_planner_api_key,
        )
        self.memory = get_memory(self.settings.chroma_db_path)

        # Feature 2: Smart file selector (ChromaDB semantic search)
        self.smart_selector = get_smart_selector(self.settings.chroma_db_path)

        # Shared NVIDIA NIM client for onboarding (Feature 6)
        self._nvidia_client = None
        if self.settings.nvidia_planner_api_key:
            self._nvidia_client = OpenAI(
                base_url="https://integrate.api.nvidia.com/v1",
                api_key=self.settings.nvidia_planner_api_key,
            )

        # Prompt Optimizer (optional)
        if self.settings.openrouter_api_key:
            self.prompt_optimizer = PromptOptimizerAgent(
                api_key=self.settings.openrouter_api_key,
            )
            log.info("PromptOptimizerAgent initialized (OpenRouter)")
        else:
            self.prompt_optimizer = None
            log.info("PromptOptimizerAgent skipped (OPENROUTER_API_KEY not set)")

        log.info("All agents initialized")

    # ──────────────────────────────────────────────────────────────
    # Main pipeline
    # ──────────────────────────────────────────────────────────────

    def run(self, ctx: Context) -> Context:
        """Execute the full pipeline."""
        retry_mgr = RetryManager(ctx)

        # Feature 8: Attach cost tracker
        ctx.cost_tracker = CostTracker()

        log.info("=" * 60)
        log.info("🚀 AI MULTI-AGENT PIPELINE STARTING")
        log.info("=" * 60)
        log.info(f"Repo: {ctx.repo_url}")
        log.info(f"Task: {ctx.feature_request}")
        log.info("=" * 60)

        # ── FEATURE 1: ISSUE AUTO-TRIAGE ──────────────────────────
        ctx = self._phase_issue_triage(ctx)

        # ── PHASE 0: PROMPT OPTIMIZER ─────────────────────────────
        if self.prompt_optimizer is not None:
            log.info("\n⚡ PHASE 0: PROMPT OPTIMIZER")
            with Timer() as t:
                try:
                    ctx = self.prompt_optimizer.run(ctx)
                except Exception as e:
                    log.warning(f"Prompt optimizer error (non-fatal): {e}")
                    ctx.errors.append(f"PromptOptimizer warning: {e}")
            log.info(
                "Prompt optimization complete",
                extra={"duration_ms": t.elapsed_ms, "optimized": bool(ctx.optimized_prompt)},
            )
        else:
            log.info("\n⚡ PHASE 0: PROMPT OPTIMIZER skipped (no API key)")

        # ── PHASE 1: INTAKE ───────────────────────────────────────
        with Timer() as t:
            log.info("\n📥 PHASE 1: INTAKE")
            try:
                ctx = self.intake.run(ctx)
            except Exception as e:
                log.error(f"Intake failed: {e}", exc_info=True)
                ctx.errors.append(f"Intake failed: {e}")
                return ctx
        log.info(f"Intake complete", extra={"duration_ms": t.elapsed_ms})

        # ── FEATURE 6: REPO ONBOARDING ────────────────────────────
        ctx = self._phase_onboarding(ctx)

        # ── PHASE 2: INDEX REPOSITORY ─────────────────────────────
        log.info("\n🗂️  PHASE 2: INDEX REPOSITORY")
        with Timer() as t:
            ast_summary = build_ast_summary(ctx.repo.working_dir, ctx.repo.file_map)
            ctx.code_index.ast_summary = ast_summary

            # Feature 2: Index repo into ChromaDB for semantic search
            try:
                self.smart_selector.index_repo(
                    ctx.repo_url, ctx.repo.working_dir, ctx.repo.file_map
                )
            except Exception as e:
                log.warning(f"Smart selector indexing failed (non-fatal): {e}")

        log.info(f"Indexing complete", extra={"duration_ms": t.elapsed_ms, "python_files": len(ast_summary)})

        # ── PHASE 3: MEMORY LOOKUP ────────────────────────────────
        log.info("\n🧠 PHASE 3: MEMORY LOOKUP")
        try:
            past_fixes = self.memory.retrieve_similar_fixes(ctx.feature_request)
            ctx.memory.past_fixes = past_fixes
            conventions = self.memory.get_repo_conventions(ctx.repo_url)
            ctx.memory.repo_conventions = conventions
            log.info(f"Memory lookup done", extra={"past_fixes": len(past_fixes), "conventions": len(conventions)})
        except Exception as e:
            log.warning(f"Memory lookup failed (non-fatal): {e}")

        # ── PHASE 4: PLAN ─────────────────────────────────────────
        log.info("\n📋 PHASE 4: PLANNING")
        with Timer() as t:
            try:
                # Feature 2: Use semantic file selector for planning context
                task_query = ctx.feature_request
                semantic_files = self.smart_selector.get_relevant_files(
                    ctx.repo_url, ctx.repo.working_dir, task_query, max_files=8
                )
                if semantic_files:
                    ctx.code_index.relevant_snippets = semantic_files
                    log.info(f"Semantic file selection: {len(semantic_files)} files")

                ctx = self.planner.run(ctx)
            except Exception as e:
                log.error(f"Planner failed: {e}", exc_info=True)
                ctx.errors.append(f"Planner failed: {e}")
                return ctx
        log.info(f"Planning complete", extra={"duration_ms": t.elapsed_ms, "tasks": len(ctx.plan)})

        if not ctx.plan:
            log.error("No plan generated — aborting")
            ctx.errors.append("Planner produced empty plan")
            return ctx

        # ── FEATURE 3: MULTI-FILE CONTEXT ─────────────────────────
        ctx = self._phase_rich_context(ctx)

        # ── MAIN RETRY LOOP ───────────────────────────────────────
        log.info("\n🔄 ENTERING MAIN EXECUTION LOOP")

        while not retry_mgr.is_exhausted():
            attempt = ctx.retry_strategy.current_attempt
            log.info(f"\n--- Attempt {attempt + 1} / {ctx.retry_strategy.max_attempts} ---")

            route = ctx.retry_strategy.route_to

            if route == "coder":
                # ── PHASE 5: CODE ────────────────────────────────
                log.info(f"\n💻 PHASE 5: CODING (attempt {attempt + 1})")
                with Timer() as t:
                    try:
                        ctx = self.coder.run(ctx)
                    except Exception as e:
                        log.error(f"Coder failed: {e}", exc_info=True)
                        ctx.errors.append(f"Coder error: {e}")
                        retry_mgr.record_failure("coder_crash")
                        continue
                log.info(f"Coding complete", extra={"duration_ms": t.elapsed_ms, "diffs": len(ctx.diffs)})

            elif route == "debugger":
                # ── DEBUG → RECODE ────────────────────────────────
                log.info("\n🐛 RUNNING DEBUGGER THEN RECODING")
                try:
                    with Timer() as t:
                        ctx = self.debugger.run(ctx)
                    log.info(f"Debug analysis done", extra={"duration_ms": t.elapsed_ms})

                    ctx.retry_strategy.route_to = "coder"
                    with Timer() as t:
                        ctx = self.coder.run(ctx)
                    log.info(f"Recodings complete", extra={"duration_ms": t.elapsed_ms})
                except Exception as e:
                    log.error(f"Debugger/recode cycle failed: {e}", exc_info=True)
                    ctx.errors.append(f"Debugger error: {e}")
                    retry_mgr.record_failure("debugger_crash")
                    continue

            # ── PHASE 6: VALIDATE ─────────────────────────────────
            log.info("\n✅ PHASE 6: SYNTAX VALIDATION")
            valid, errors = validate_diff(ctx.diffs)
            ctx.diff_validation = ValidationReport(is_valid=valid, syntax_errors=errors)

            if not valid:
                log.warning(f"Syntax errors found: {errors}")
                # Feature 4: Partial retry — mark which files failed
                ctx.retry_strategy.failed_files = [
                    d.file_path for d in ctx.diffs
                    if any(d.file_path in e for e in errors)
                ]
                retry_mgr.record_failure("syntax")
                if retry_mgr.is_exhausted():
                    break
                continue

            log.info("Syntax validation passed ✓")

            # ── PHASE 7: TEST ─────────────────────────────────────
            log.info("\n🧪 PHASE 7: RUNNING TESTS")
            with Timer() as t:
                test_result = run_tests(ctx.repo.working_dir, ctx.repo.test_command)
                ctx.test_result = test_result
            log.info(
                f"Tests complete",
                extra={
                    "passed": test_result.passed,
                    "duration_ms": t.elapsed_ms,
                    "failed_count": len(test_result.failed_tests),
                }
            )

            if not test_result.passed:
                log.warning(f"Tests failed: {test_result.failed_tests}")
                # Feature 4: Partial retry — identify which files to recode
                ctx.retry_strategy.failed_files = self._infer_failed_files(
                    test_result.failed_tests, ctx
                )
                if ctx.retry_strategy.failed_files:
                    log.info(
                        f"Partial retry: targeting {len(ctx.retry_strategy.failed_files)} failed file(s): "
                        + ", ".join(ctx.retry_strategy.failed_files)
                    )
                retry_mgr.record_failure("test")
                if retry_mgr.is_exhausted():
                    break
                continue

            log.info("Tests passed ✓")
            ctx.retry_strategy.failed_files = []  # Clear on success
            break

        # ── PHASE 8: SECURITY SCAN ────────────────────────────────
        log.info("\n🔒 PHASE 8: SECURITY SCAN")
        if ctx.repo.language == "python" and self.settings.enable_bandit:
            is_safe, issues = run_security_scan(ctx.repo.working_dir, ctx.diffs, enable_bandit=True)
            ctx.security_report = SecurityReport(is_safe=is_safe, vulnerabilities=issues)
            if not is_safe:
                log.warning(f"Security issues found: {len(issues)}")
            else:
                log.info("Security scan passed ✓")
        else:
            log.info("Security scan skipped (non-Python or disabled)")

        # ── PHASE 9: REVIEW ───────────────────────────────────────
        log.info("\n👁️  PHASE 9: CODE REVIEW")
        with Timer() as t:
            try:
                ctx = self.reviewer.run(ctx)
            except Exception as e:
                log.error(f"Reviewer error (non-fatal): {e}")
                ctx.errors.append(f"Reviewer error: {e}")
        log.info(
            f"Review complete",
            extra={
                "approved": ctx.review_report.approved,
                "score": ctx.review_report.score,
                "duration_ms": t.elapsed_ms,
            }
        )

        # ── PHASE 10: MEMORY SAVE ─────────────────────────────────
        log.info("\n💾 PHASE 10: SAVING TO MEMORY")
        fix_summary = ""
        if ctx.diffs and ctx.review_report.approved:
            try:
                fix_summary = f"Fixed: {ctx.feature_request}\nFiles: {', '.join(d.file_path for d in ctx.diffs)}"
                self.memory.store_fix(ctx.repo_url, ctx.feature_request, fix_summary)
                log.info("Fix saved to memory ✓")
            except Exception as e:
                log.warning(f"Memory save failed (non-fatal): {e}")

        # ── PHASE 11: CREATE PR ───────────────────────────────────
        log.info("\n🔀 PHASE 11: CREATING PULL REQUEST")
        tests_ok  = ctx.test_result is not None and ctx.test_result.passed
        review_ok = ctx.review_report.approved
        syntax_ok = ctx.diff_validation.is_valid

        if not syntax_ok:
            log.error("❌ Syntax errors present — PR creation skipped")
        elif not ctx.diffs:
            log.warning("⚠️ No code changes to commit")
        else:
            if not tests_ok:
                log.warning("⚠️ Creating PR despite test failures (hackathon mode)")
            if not review_ok:
                log.warning("⚠️ Creating PR despite review rejection (hackathon mode)")

            with Timer() as t:
                try:
                    ctx = self.pr_agent.run(ctx)
                except Exception as e:
                    log.error(f"PR creation failed: {e}", exc_info=True)
                    ctx.errors.append(f"PR error: {e}")
            log.info(f"PR phase complete", extra={"duration_ms": t.elapsed_ms, "url": ctx.pr_url})

        # ── FEATURE 5: MEMORY FEEDBACK LOOP ──────────────────────
        if ctx.pr_url and fix_summary and self.settings.github_token:
            log.info("\n🔁 FEATURE 5: CHECKING PR MERGE STATUS (async — non-blocking)")
            try:
                merged = self.memory.check_and_store_merged(
                    repo_url=ctx.repo_url,
                    task=ctx.feature_request,
                    pr_url=ctx.pr_url,
                    fix_summary=fix_summary,
                    github_token=self.settings.github_token,
                )
                if merged:
                    log.info("✅ PR confirmed merged — stored as high-confidence fix")
                else:
                    log.info("PR not yet merged — will be checked on next run")
            except Exception as e:
                log.warning(f"Feedback loop check failed (non-fatal): {e}")

        # ── FINAL SUMMARY ─────────────────────────────────────────
        self._print_summary(ctx)
        return ctx

    # ──────────────────────────────────────────────────────────────
    # Feature sub-phases
    # ──────────────────────────────────────────────────────────────

    def _phase_issue_triage(self, ctx: Context) -> Context:
        """Feature 1: If task looks like a GitHub Issue URL, auto-triage it."""
        from utils.issue_reader import is_github_issue_url, extract_task_from_issue

        task = ctx.feature_request.strip()
        if not is_github_issue_url(task):
            return ctx

        log.info("\n🎫 FEATURE 1: ISSUE AUTO-TRIAGE")
        extracted = extract_task_from_issue(task, self.settings.github_token)
        if extracted:
            ctx.feature_request = extracted
            log.info("Issue auto-triaged ✓", extra={"chars": len(extracted)})
        else:
            log.warning("Issue triage failed — using original task text")
        return ctx

    def _phase_onboarding(self, ctx: Context) -> Context:
        """Feature 6: Generate / retrieve repo onboarding summary."""
        from utils.repo_onboarding import get_or_create_onboarding

        log.info("\n📖 FEATURE 6: REPO ONBOARDING SUMMARY")
        try:
            summary = get_or_create_onboarding(
                repo_url=ctx.repo_url,
                repo_dir=ctx.repo.working_dir,
                language=ctx.repo.language,
                file_map=ctx.repo.file_map,
                memory_client=self.memory,
                nvidia_client=self._nvidia_client,
            )
            if summary:
                ctx.repo_onboarding = summary
                log.info("Onboarding summary ready ✓", extra={"chars": len(summary)})
            else:
                log.info("Onboarding summary unavailable (skipped)")
        except Exception as e:
            log.warning(f"Onboarding phase error (non-fatal): {e}")
        return ctx

    def _phase_rich_context(self, ctx: Context) -> Context:
        """Feature 3: Load related files (imports, tests, configs) for Coder context."""
        from utils.context_builder import build_rich_context

        log.info("\n🔗 FEATURE 3: MULTI-FILE CONTEXT")
        target_files = [task.target_file for task in ctx.plan]
        try:
            related = build_rich_context(
                repo_dir=ctx.repo.working_dir,
                file_map=ctx.repo.file_map,
                target_files=target_files,
                max_related=6,
            )
            ctx.code_index.related_snippets = related
            log.info(
                f"Rich context loaded ✓",
                extra={"targets": len(target_files), "related": len(related)},
            )
        except Exception as e:
            log.warning(f"Rich context build failed (non-fatal): {e}")
        return ctx

    def _infer_failed_files(self, failed_tests: list, ctx: Context) -> list:
        """
        Feature 4: Map failing test names back to source files that were changed.
        Returns a list of relative file paths that should be recoded.
        """
        if not failed_tests or not ctx.diffs:
            return []

        failed_lower = [t.lower() for t in failed_tests]
        failed_files = []

        for diff in ctx.diffs:
            base = os.path.splitext(os.path.basename(diff.file_path))[0].lower()
            # If any failing test name mentions this file's module name, mark it
            if any(base in ft or ft in base for ft in failed_lower):
                failed_files.append(diff.file_path)

        # Fallback: if we can't narrow it down, return all changed files
        return failed_files if failed_files else [d.file_path for d in ctx.diffs]

    # ──────────────────────────────────────────────────────────────
    # Summary
    # ──────────────────────────────────────────────────────────────

    def _print_summary(self, ctx: Context):
        """Print a final pipeline summary including cost."""
        log.info("\n" + "=" * 60)
        log.info("📊 PIPELINE SUMMARY")
        log.info("=" * 60)
        log.info(f"Repo:      {ctx.repo_url}")
        log.info(f"Task:      {ctx.feature_request[:80]}")
        log.info(f"Language:  {ctx.repo.language if ctx.repo else 'N/A'}")
        log.info(f"Tasks:     {len(ctx.plan)}")
        log.info(f"Diffs:     {len(ctx.diffs)}")
        log.info(f"Tests:     {'✅ PASSED' if ctx.test_result and ctx.test_result.passed else '❌ FAILED/SKIPPED'}")
        log.info(f"Security:  {'✅ SAFE' if ctx.security_report.is_safe else '⚠️ ISSUES FOUND'}")
        log.info(f"Review:    {'✅ APPROVED' if ctx.review_report.approved else '⚠️ NEEDS WORK'} (score: {ctx.review_report.score}/10)")
        log.info(f"Attempts:  {ctx.retry_strategy.current_attempt + 1}")
        if ctx.pr_url:
            log.info(f"PR URL:    {ctx.pr_url}")

        # Feature 8: Cost summary
        if ctx.cost_tracker:
            log.info("\n" + ctx.cost_tracker.pretty_print())

        if ctx.errors:
            log.warning(f"Errors:    {len(ctx.errors)}")
            for err in ctx.errors:
                log.warning(f"  - {err}")
        log.info("=" * 60)
