# main.py
# CLI entry point for the AI Multi-Agent GitHub Auto-Fix PR System.
# Usage: python main.py --repo <github_url> --task "<description>"

import argparse
import sys
import os

# Add project root to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils.logger import configure_logging, get_logger


def parse_args():
    parser = argparse.ArgumentParser(
        prog="ai-code-agent",
        description="🤖 AI Multi-Agent GitHub Auto-Fix PR System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py --repo https://github.com/user/project --task "Fix failing authentication tests"
  python main.py --repo https://github.com/user/api --task "Add /health endpoint" --dry-run
  python main.py --repo https://github.com/user/app --task "Fix bug" --no-tests --log-level DEBUG
        """
    )
    parser.add_argument(
        "--repo", "-r",
        required=True,
        help="GitHub repository URL (e.g. https://github.com/user/project)"
    )
    parser.add_argument(
        "--task", "-t",
        required=True,
        help="Task or fix description (e.g. 'Fix failing authentication tests')"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run all agents but skip PR creation"
    )
    parser.add_argument(
        "--no-tests",
        action="store_true",
        help="Skip test execution (faster, for debugging)"
    )
    parser.add_argument(
        "--no-security",
        action="store_true",
        help="Skip security scan"
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=None,
        help="Override max retry attempts (default: from .env)"
    )
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default=None,
        help="Override log level"
    )
    parser.add_argument(
        "--log-format",
        choices=["pretty", "json"],
        default=None,
        help="Override log format"
    )
    return parser.parse_args()


def print_banner():
    banner = """
╔══════════════════════════════════════════════════════════════╗
║     🤖  AI Multi-Agent GitHub Auto-Fix PR System            ║
║     Intake → Plan → Code → Debug → Review → PR              ║
╚══════════════════════════════════════════════════════════════╝
"""
    print(banner)


def main():
    args = parse_args()
    print_banner()

    # Load settings FIRST (before importing anything that uses it)
    try:
        from core.config import settings
    except Exception as e:
        print(f"\n❌ Configuration Error: {e}")
        print("\nPlease ensure you have a .env file with required keys:")
        print("  GEMINI_API_KEY=your_key")
        print("  GROQ_API_KEY=your_key")
        print("  GITHUB_TOKEN=your_token")
        print("  GITHUB_USERNAME=your_username")
        print("\nCopy .env.example to .env and fill in your values.\n")
        sys.exit(1)

    # Apply CLI overrides
    log_level = args.log_level or settings.log_level
    log_format = args.log_format or settings.log_format
    configure_logging(level=log_level, fmt=log_format)

    log = get_logger("main")

    # Apply CLI overrides BEFORE creating ctx so they take effect
    if args.max_retries is not None:
        settings.max_retries = args.max_retries
    if args.no_security:
        settings.enable_bandit = False
        settings.enable_semgrep = False

    log.info(f"Configuration loaded", extra={"log_level": log_level, "log_format": log_format})
    log.info(f"Repo: {args.repo}")
    log.info(f"Task: {args.task}")

    if args.dry_run:
        log.info("🔍 DRY RUN MODE — PR will not be created")

    # Create context
    from core.context import Context
    ctx = Context(
        feature_request=args.task,
        repo_url=args.repo,
    )
    ctx.retry_strategy.max_attempts = settings.max_retries

    # Run orchestrator
    from orchestrator import Orchestrator

    try:
        orchestrator = Orchestrator(settings)

        if args.dry_run:
            # Monkey-patch PR agent to be a no-op
            orchestrator.pr_agent.run = lambda ctx: ctx
            log.info("PR agent disabled for dry run")

        final_ctx = orchestrator.run(ctx)

    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted by user")
        sys.exit(130)
    except Exception as e:
        log.error(f"Pipeline crashed: {e}", exc_info=True)
        sys.exit(1)

    # Exit code
    if final_ctx.pr_url:
        print(f"\n✅ SUCCESS! Pull Request: {final_ctx.pr_url}\n")
        sys.exit(0)
    elif args.dry_run and final_ctx.diffs:
        print(f"\n✅ Dry run complete — {len(final_ctx.diffs)} file(s) would be changed\n")
        sys.exit(0)
    elif final_ctx.errors:
        print(f"\n❌ Pipeline completed with {len(final_ctx.errors)} error(s)\n")
        sys.exit(1)
    else:
        print("\n⚠️  Pipeline completed but no PR was created\n")
        sys.exit(0)


if __name__ == "__main__":
    main()
