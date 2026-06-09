# test_connections.py
# Run this to verify NVIDIA NIM (Planner + Coder), Groq, and GitHub are all working
# Usage: python -X utf8 test_connections.py

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def load_env():
    """Load .env file manually."""
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(env_path):
        print("ERROR: .env file not found!")
        print("Run: copy .env.example .env  then fill in your keys")
        sys.exit(1)
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, val = line.partition("=")
                os.environ.setdefault(key.strip(), val.strip())

load_env()

print("\n" + "="*55)
print("  AI Agent — Connection Test")
print("="*55)

# ─── TEST 1: GEMINI (SKIPPED — replaced by NVIDIA) ──────────
print("\n[1/4] Testing NVIDIA NIM (Planner + Reviewer)...")
try:
    from openai import OpenAI as _OAINV
    api_key  = os.environ.get("NVIDIA_PLANNER_API_KEY", "")
    model    = os.environ.get("NVIDIA_PLANNER_MODEL", "meta/llama-3.3-70b-instruct")
    base_url = "https://integrate.api.nvidia.com/v1"

    if not api_key:
        print("  SKIP - NVIDIA_PLANNER_API_KEY not set in .env")
    else:
        client = _OAINV(base_url=base_url, api_key=api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Reply with exactly: NVIDIA_PLANNER_OK"}],
            max_tokens=20,
            temperature=0.1,
            stream=False,
        )
        text = resp.choices[0].message.content.strip()
        print(f"  PASS - NVIDIA Planner ({model}) replied: '{text}'")
except Exception as e:
    print(f"  FAIL - {type(e).__name__}: {e}")

# ─── TEST 2: GROQ ─────────────────────────────────────────
print("\n[2/3] Testing GROQ...")
try:
    from groq import Groq
    api_key = os.environ.get("GROQ_API_KEY", "")
    if not api_key or api_key == "your_groq_api_key_here":
        print("  SKIP - GROQ_API_KEY not set in .env")
    else:
        client = Groq(api_key=api_key)
        response = client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": "Reply with exactly: GROQ_OK"}],
            max_tokens=10,
        )
        text = response.choices[0].message.content.strip()
        print(f"  PASS - Groq replied: '{text}'")
except ImportError:
    print("  FAIL - groq not installed. Run: pip install groq")
except Exception as e:
    print(f"  FAIL - {type(e).__name__}: {e}")

# ─── TEST 3: NVIDIA NIM (Coder) ──────────────────────────
print("\n[3/3] Testing NVIDIA NIM (Coder)...")
try:
    import requests as _req
    api_key  = os.environ.get("NVIDIA_API_KEY", "")
    model    = os.environ.get("NVIDIA_MODEL", "moonshotai/kimi-k2.6")
    base_url = os.environ.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")

    if not api_key or api_key == "your_nvidia_api_key_here":
        print("  SKIP - NVIDIA_API_KEY not set in .env")
    else:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "Reply with exactly: NVIDIA_OK"}],
            "max_tokens": 20,
            "temperature": 0.1,
            "stream": False,
        }
        resp = _req.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=60)
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"].strip()
        print(f"  PASS - NVIDIA NIM ({model}) replied: '{text}'")
except Exception as e:
    print(f"  FAIL - {type(e).__name__}: {e}")

# ─── TEST 4: GITHUB TOKEN ─────────────────────────────────
print("\n[4/4] Testing GITHUB TOKEN...")
try:
    from github import Github, Auth as GithubAuth
    token = os.environ.get("GITHUB_TOKEN", "")
    username = os.environ.get("GITHUB_USERNAME", "")
    if not token or token == "your_github_personal_access_token_here":
        print("  SKIP - GITHUB_TOKEN not set in .env")
    else:
        gh = Github(auth=GithubAuth.Token(token))
        user = gh.get_user()
        print(f"  PASS - GitHub connected as: @{user.login}")
        if username and user.login != username:
            print(f"  WARN - GITHUB_USERNAME in .env is '{username}' but token belongs to '{user.login}'")
            print(f"         Update GITHUB_USERNAME={user.login} in .env")
except ImportError:
    print("  FAIL - PyGithub not installed. Run: pip install PyGithub")
except Exception as e:
    print(f"  FAIL - {type(e).__name__}: {e}")

print("\n" + "="*55)
print("  All done! Fix any FAIL items above, then run:")
print("  python -X utf8 main.py --repo <url> --task \"<task>\"")
print("="*55 + "\n")
