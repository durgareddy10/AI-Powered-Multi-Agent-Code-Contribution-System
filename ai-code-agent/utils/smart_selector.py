# utils/smart_selector.py
# Feature 2: Smart File Selector
# Uses ChromaDB embeddings to semantically rank files for a task.
# Falls back to keyword matching (original indexer behaviour) if ChromaDB unavailable.

import os
import hashlib
from typing import List, Dict
from utils.logger import get_logger

log = get_logger("smart_selector")

try:
    import chromadb
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False

# Max chars to embed per file (to stay inside ChromaDB limits)
_EMBED_CHARS = 2000
_COLLECTION = "repo_file_index"


class SmartFileSelector:
    """
    Indexes repository files into ChromaDB once, then queries them
    semantically for every task instead of counting keyword hits.
    """

    def __init__(self, db_path: str = "./chroma_db"):
        self.db_path = db_path
        self.client = None
        self.collection = None

        if CHROMA_AVAILABLE:
            try:
                os.makedirs(db_path, exist_ok=True)
                self.client = chromadb.PersistentClient(path=db_path)
                self.collection = self.client.get_or_create_collection(
                    name=_COLLECTION,
                    metadata={"hnsw:space": "cosine"},
                )
                log.info("SmartFileSelector: ChromaDB collection ready")
            except Exception as e:
                log.warning(f"SmartFileSelector: ChromaDB init failed — {e}")

    # ──────────────────────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────────────────────

    def index_repo(self, repo_url: str, repo_dir: str, file_map: List[str]) -> None:
        """
        Upsert all repo files into ChromaDB under a namespace keyed by repo_url.
        Safe to call on every run — upsert is idempotent.
        """
        if not self.collection:
            return

        ids, docs, metas = [], [], []
        for rel_path in file_map:
            abs_path = os.path.join(repo_dir, rel_path)
            try:
                with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read(_EMBED_CHARS)
            except Exception:
                content = rel_path  # at minimum embed the path name

            doc_id = hashlib.md5(f"{repo_url}:{rel_path}".encode()).hexdigest()
            ids.append(doc_id)
            docs.append(f"FILE: {rel_path}\n\n{content}")
            metas.append({"repo": repo_url, "path": rel_path})

        if not ids:
            return

        # ChromaDB upsert in batches of 100
        for i in range(0, len(ids), 100):
            try:
                self.collection.upsert(
                    ids=ids[i:i + 100],
                    documents=docs[i:i + 100],
                    metadatas=metas[i:i + 100],
                )
            except Exception as e:
                log.warning(f"SmartFileSelector upsert batch {i}: {e}")

        log.info("SmartFileSelector: repo indexed", extra={"files": len(ids)})

    def get_relevant_files(
        self,
        repo_url: str,
        repo_dir: str,
        task: str,
        max_files: int = 10,
    ) -> List[Dict[str, str]]:
        """
        Return [{path, content}] of the most semantically relevant files.
        Falls back to empty list (caller then uses keyword ranking).
        """
        if not self.collection or self.collection.count() == 0:
            return []

        try:
            results = self.collection.query(
                query_texts=[task],
                n_results=min(max_files, self.collection.count()),
                where={"repo": repo_url},
            )
            paths = [m["path"] for m in results["metadatas"][0]]
            snippets = []
            for rel_path in paths:
                abs_path = os.path.join(repo_dir, rel_path)
                try:
                    with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                        content = f.read(3000)
                except Exception:
                    content = ""
                snippets.append({"path": rel_path, "content": content})

            log.info(
                "SmartFileSelector: semantic search complete",
                extra={"task_chars": len(task), "files_found": len(snippets)},
            )
            return snippets
        except Exception as e:
            log.warning(f"SmartFileSelector query failed: {e}")
            return []


# Module-level singleton keyed by db_path
_instances: dict = {}


def get_smart_selector(db_path: str = "./chroma_db") -> SmartFileSelector:
    global _instances
    if db_path not in _instances:
        _instances[db_path] = SmartFileSelector(db_path=db_path)
    return _instances[db_path]
