# core/memory.py
# Lightweight ChromaDB-backed memory for storing and retrieving past fixes.
# Enhanced with:
#   Feature 5: Agent Memory Feedback Loop (confirmed merges stored separately)
#   Feature 6: Repo Onboarding Summary storage/retrieval

import os
import hashlib
from typing import List, Optional
from utils.logger import get_logger

log = get_logger("memory")

try:
    import chromadb
    from chromadb.config import Settings as ChromaSettings
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False
    log.warning("ChromaDB not installed — memory disabled. pip install chromadb")


class AgentMemory:
    """
    Stores and retrieves:
      - Successful fix patterns (collection: agent_fixes)
      - Confirmed merged fixes (collection: confirmed_fixes)   ← Feature 5
      - Repo onboarding summaries (collection: repo_onboarding) ← Feature 6
    Falls back to in-memory dict if ChromaDB is unavailable.
    """

    def __init__(self, db_path: str = "./chroma_db"):
        self.db_path = db_path
        self._fallback: List[dict] = []
        self.client = None
        self.collection = None
        self.confirmed_collection = None
        self.onboarding_collection = None

        if CHROMA_AVAILABLE:
            try:
                os.makedirs(db_path, exist_ok=True)
                self.client = chromadb.PersistentClient(path=db_path)

                # Primary fixes collection (all pipeline runs that were approved)
                self.collection = self.client.get_or_create_collection(
                    name="agent_fixes",
                    metadata={"hnsw:space": "cosine"}
                )

                # Feature 5: Confirmed fixes (PR was actually merged on GitHub)
                self.confirmed_collection = self.client.get_or_create_collection(
                    name="confirmed_fixes",
                    metadata={"hnsw:space": "cosine"}
                )

                # Feature 6: Per-repo onboarding summaries
                self.onboarding_collection = self.client.get_or_create_collection(
                    name="repo_onboarding",
                    metadata={"hnsw:space": "cosine"}
                )

                log.info("ChromaDB initialized", extra={"path": db_path})
            except Exception as e:
                log.warning(f"ChromaDB init failed, using fallback: {e}")

    # ──────────────────────────────────────────────────────────────
    # Fix storage & retrieval (existing functionality, unchanged)
    # ──────────────────────────────────────────────────────────────

    def store_fix(self, repo_url: str, task: str, fix_summary: str):
        """Store a successful (reviewed/approved) fix for future retrieval."""
        doc_id = hashlib.md5(f"{repo_url}:{task}".encode()).hexdigest()
        document = f"REPO: {repo_url}\nTASK: {task}\nFIX: {fix_summary}"

        if self.collection:
            try:
                self.collection.upsert(
                    ids=[doc_id],
                    documents=[document],
                    metadatas=[{"repo": repo_url, "task": task}]
                )
                log.info("Fix stored in ChromaDB", extra={"id": doc_id})
            except Exception as e:
                log.error(f"ChromaDB store failed: {e}")
                self._fallback.append({"id": doc_id, "doc": document})
        else:
            self._fallback.append({"id": doc_id, "doc": document})

    def retrieve_similar_fixes(self, query: str, n_results: int = 3) -> List[str]:
        """Retrieve semantically similar past fixes. Confirmed fixes are boosted."""
        results = []

        # Prefer confirmed fixes first (Feature 5)
        if self.confirmed_collection and self.confirmed_collection.count() > 0:
            try:
                res = self.confirmed_collection.query(
                    query_texts=[query],
                    n_results=min(2, self.confirmed_collection.count()),
                )
                confirmed = res.get("documents", [[]])[0]
                results.extend([f"[CONFIRMED MERGE] {d}" for d in confirmed])
            except Exception as e:
                log.warning(f"Confirmed fixes query failed: {e}")

        # Then regular fixes
        if self.collection and self.collection.count() > 0:
            try:
                res = self.collection.query(
                    query_texts=[query],
                    n_results=min(n_results, self.collection.count()),
                )
                results.extend(res.get("documents", [[]])[0])
            except Exception as e:
                log.warning(f"ChromaDB query failed: {e}")

        if not results:
            return [item["doc"] for item in self._fallback[:n_results]]

        return results[:n_results]

    def get_repo_conventions(self, repo_url: str) -> List[str]:
        """Get coding conventions learned for a specific repo."""
        if self.collection and self.collection.count() > 0:
            try:
                query_kwargs: dict = {
                    "query_texts": [f"conventions for {repo_url}"],
                    "n_results": 3,
                    "where": {"repo": repo_url},
                }
                results = self.collection.query(**query_kwargs)
                return results.get("documents", [[]])[0]
            except Exception:
                pass
        return []

    # ──────────────────────────────────────────────────────────────
    # Feature 5: Agent Memory Feedback Loop
    # ──────────────────────────────────────────────────────────────

    def store_confirmed_fix(self, repo_url: str, task: str, pr_url: str, fix_summary: str):
        """
        Store a fix that was CONFIRMED merged on GitHub.
        These are the highest-quality patterns to learn from.
        """
        doc_id = hashlib.md5(f"confirmed:{repo_url}:{task}".encode()).hexdigest()
        document = (
            f"[CONFIRMED MERGED FIX]\n"
            f"REPO: {repo_url}\n"
            f"PR: {pr_url}\n"
            f"TASK: {task}\n"
            f"FIX: {fix_summary}"
        )
        if self.confirmed_collection:
            try:
                self.confirmed_collection.upsert(
                    ids=[doc_id],
                    documents=[document],
                    metadatas=[{"repo": repo_url, "task": task, "pr_url": pr_url}]
                )
                log.info("Confirmed fix stored", extra={"pr": pr_url})
            except Exception as e:
                log.error(f"Confirmed fix store error: {e}")
        else:
            self._fallback.append({"id": doc_id, "doc": document})

    def check_and_store_merged(
        self,
        repo_url: str,
        task: str,
        pr_url: str,
        fix_summary: str,
        github_token: str,
    ) -> bool:
        """
        Poll GitHub API to check if a PR was merged.
        If merged, store it as a confirmed fix.
        Returns True if merged, False otherwise.
        """
        try:
            from github import Github, Auth as GithubAuth
            import re

            gh = Github(auth=GithubAuth.Token(github_token)) if github_token else Github()
            match = re.search(r'github\.com/([^/]+)/([^/]+)/pull/(\d+)', pr_url)
            if not match:
                return False

            repo_path = f"{match.group(1)}/{match.group(2)}"
            pr_num = int(match.group(3))
            repo = gh.get_repo(repo_path)
            pr = repo.get_pull(pr_num)

            if pr.merged:
                log.info(f"PR #{pr_num} confirmed merged — storing as confirmed fix")
                self.store_confirmed_fix(repo_url, task, pr_url, fix_summary)
                return True
            else:
                log.info(f"PR #{pr_num} not yet merged (state: {pr.state})")
                return False
        except Exception as e:
            log.warning(f"PR merge check failed (non-fatal): {e}")
            return False

    # ──────────────────────────────────────────────────────────────
    # Feature 6: Repo Onboarding Summary
    # ──────────────────────────────────────────────────────────────

    def store_onboarding(self, repo_url: str, summary: str):
        """Store a generated repo onboarding summary."""
        doc_id = hashlib.md5(f"onboarding:{repo_url}".encode()).hexdigest()
        if self.onboarding_collection:
            try:
                self.onboarding_collection.upsert(
                    ids=[doc_id],
                    documents=[summary],
                    metadatas=[{"repo": repo_url}]
                )
                log.info("Onboarding summary stored", extra={"repo": repo_url})
            except Exception as e:
                log.error(f"Onboarding store error: {e}")

    def get_onboarding(self, repo_url: str) -> Optional[str]:
        """Retrieve a stored onboarding summary for a repo."""
        if not self.onboarding_collection or self.onboarding_collection.count() == 0:
            return None
        doc_id = hashlib.md5(f"onboarding:{repo_url}".encode()).hexdigest()
        try:
            result = self.onboarding_collection.get(ids=[doc_id])
            docs = result.get("documents", [])
            return docs[0] if docs else None
        except Exception:
            return None


# Singleton keyed by db_path so different paths return distinct instances
_memory_instances: dict = {}


def get_memory(db_path: str = "./chroma_db") -> AgentMemory:
    global _memory_instances
    if db_path not in _memory_instances:
        _memory_instances[db_path] = AgentMemory(db_path=db_path)
    return _memory_instances[db_path]
