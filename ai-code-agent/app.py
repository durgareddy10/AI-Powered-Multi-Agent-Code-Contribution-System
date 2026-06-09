"""
app.py — Flask Web UI for AI Multi-Agent GitHub Auto-Fix PR System
Serves the UI and streams real-time pipeline logs via Server-Sent Events.
"""

import os
import sys
import json
import queue
import threading
import subprocess
from datetime import datetime
from flask import Flask, render_template, request, jsonify, Response, stream_with_context

app = Flask(__name__)
app.secret_key = os.urandom(24)

# Store active pipeline jobs: job_id -> queue of log messages
_jobs: dict = {}


def _run_pipeline(job_id: str, repo: str, task: str, dry_run: bool, no_tests: bool, openrouter_api_key: str = ""):
    """Run main.py in a subprocess and stream its output into the job queue."""
    q = _jobs[job_id]

    def emit(event: str, data: dict):
        q.put({"event": event, "data": data})

    emit("status", {"phase": "Starting", "message": f"🚀 Launching pipeline for {repo}..."})

    cmd = [
        sys.executable, "-X", "utf8", "main.py",
        "--repo", repo,
        "--task", task,
    ]
    if dry_run:
        cmd.append("--dry-run")
    if no_tests:
        cmd.append("--no-tests")

    # Inject OpenRouter key as env override if provided via UI
    import copy
    env = copy.copy(os.environ)
    if openrouter_api_key:
        env["OPENROUTER_API_KEY"] = openrouter_api_key

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=os.path.dirname(os.path.abspath(__file__)),
            env=env,
        )

        phase_keywords = {
            "PROMPT OPTIMIZER": "⚡ Phase 0: Prompt Optimizer",
            "INTAKE":           "📥 Phase 1: Intake",
            "INDEXER":          "📂 Phase 2: Indexing",
            "MEMORY":           "🧠 Phase 3: Memory Lookup",
            "PLANNER":          "📋 Phase 4: Planning",
            "CODING":           "💻 Phase 5: Coding",
            "SYNTAX":           "✅ Phase 6: Syntax Check",
            "TEST":             "🧪 Phase 7: Running Tests",
            "SECURITY":         "🔒 Phase 8: Security Scan",
            "REVIEWER":         "🔍 Phase 9: Code Review",
            "MEMORY SAVE":      "💾 Phase 10: Saving Memory",
            "PR":               "🔗 Phase 11: Creating PR",
        }

        pr_url = None
        optimized_data = None
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue

            # Detect current phase
            for kw, label in phase_keywords.items():
                if kw in line.upper():
                    emit("phase", {"label": label})
                    break

            # Detect PR URL
            if "github.com" in line and "/pull/" in line:
                parts = line.split()
                for p in parts:
                    if "github.com" in p and "/pull/" in p:
                        pr_url = p.strip()

            # ── Detect PromptOptimizer machine-readable result ─────────────
            # The agent writes: [OPTIMIZER_RESULT] {"optimized_task": ...}
            if "[OPTIMIZER_RESULT]" in line:
                try:
                    json_str = line.split("[OPTIMIZER_RESULT]", 1)[1].strip()
                    optimized_data = json.loads(json_str)
                    emit("optimized", optimized_data)   # ← dedicated SSE event
                    # Don't emit this line to the log — it's machine data
                    continue
                except Exception:
                    pass  # Fall through and emit as a normal log line

            emit("log", {"line": line})

        proc.wait()

        if proc.returncode == 0:
            emit("done", {
                "success": True,
                "message": "✅ Pipeline completed successfully!",
                "pr_url": pr_url,
            })
        else:
            emit("done", {
                "success": False,
                "message": f"❌ Pipeline failed (exit code {proc.returncode})",
                "pr_url": None,
            })

    except Exception as e:
        emit("done", {"success": False, "message": f"❌ Error: {e}", "pr_url": None})

    finally:
        q.put(None)  # Sentinel to close the stream


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/run", methods=["POST"])
def api_run():
    data = request.get_json()
    repo              = (data.get("repo") or "").strip()
    task              = (data.get("task") or "").strip()
    dry_run           = bool(data.get("dry_run", False))
    no_tests          = bool(data.get("no_tests", False))
    openrouter_key    = (data.get("openrouter_api_key") or "").strip()

    if not repo or not task:
        return jsonify({"error": "Both repo URL and task are required."}), 400

    job_id = datetime.now().strftime("%Y%m%d%H%M%S%f")
    _jobs[job_id] = queue.Queue()

    thread = threading.Thread(
        target=_run_pipeline,
        args=(job_id, repo, task, dry_run, no_tests, openrouter_key),
        daemon=True,
    )
    thread.start()

    return jsonify({"job_id": job_id})


@app.route("/api/stream/<job_id>")
def api_stream(job_id: str):
    if job_id not in _jobs:
        return Response("Job not found", status=404)

    q = _jobs[job_id]

    def generate():
        while True:
            item = q.get()
            if item is None:
                yield "data: __DONE__\n\n"
                break
            yield f"data: {json.dumps(item)}\n\n"

        # Cleanup after stream ends
        _jobs.pop(job_id, None)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        }
    )


if __name__ == "__main__":
    print("\n[AI Code Agent] UI starting...")
    print("[*] Open your browser at: http://localhost:5000\n")
    app.run(debug=False, host="0.0.0.0", port=5000, threaded=True)
