from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


_TOKEN_RE = re.compile(r"[a-z0-9_\-]{3,}", re.IGNORECASE)


@dataclass
class KnowledgeSnippet:
    source_id: str
    title: str
    text: str
    tags: list[str]


class KnowledgePackStore:
    """Loads simple knowledge packs and performs lightweight keyword retrieval."""

    def __init__(self, packs_dir: str | None = None) -> None:
        env_dir = os.getenv("EVE_KB_PACK_DIR")
        self.packs_dir = Path(packs_dir or env_dir or "backend/data/knowledge_packs")
        self._snippets: list[KnowledgeSnippet] = []
        self._loaded = False

    def _tokenize(self, text: str) -> set[str]:
        return {tok.lower() for tok in _TOKEN_RE.findall(text or "")}

    def _build_snippet(self, payload: dict[str, Any], source_id: str, idx: int) -> KnowledgeSnippet | None:
        text = str(payload.get("text") or payload.get("content") or "").strip()
        if not text:
            return None
        title = str(payload.get("title") or f"{Path(source_id).stem} #{idx + 1}").strip()
        tags_raw = payload.get("tags") or []
        if isinstance(tags_raw, list):
            tags = [str(t).strip().lower() for t in tags_raw if str(t).strip()]
        else:
            tags = []
        source = str(payload.get("source_id") or f"{Path(source_id).stem}_{idx + 1}")
        return KnowledgeSnippet(source_id=source, title=title, text=text, tags=tags)

    def _load_json_file(self, path: Path) -> list[KnowledgeSnippet]:
        snippets: list[KnowledgeSnippet] = []
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            snippet = self._build_snippet(data, path.name, 0)
            if snippet:
                snippets.append(snippet)
        elif isinstance(data, list):
            for idx, item in enumerate(data):
                if isinstance(item, dict):
                    snippet = self._build_snippet(item, path.name, idx)
                    if snippet:
                        snippets.append(snippet)
                elif isinstance(item, str) and item.strip():
                    snippets.append(
                        KnowledgeSnippet(
                            source_id=f"{path.stem}_{idx + 1}",
                            title=f"{path.stem} #{idx + 1}",
                            text=item.strip(),
                            tags=[],
                        )
                    )
        return snippets

    def _load_jsonl_file(self, path: Path) -> list[KnowledgeSnippet]:
        snippets: list[KnowledgeSnippet] = []
        with path.open("r", encoding="utf-8") as fh:
            for idx, line in enumerate(fh):
                payload = line.strip()
                if not payload:
                    continue
                try:
                    row = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    snippet = self._build_snippet(row, path.name, idx)
                    if snippet:
                        snippets.append(snippet)
        return snippets

    def _load_text_file(self, path: Path) -> list[KnowledgeSnippet]:
        text = path.read_text(encoding="utf-8").strip()
        if not text:
            return []
        return [
            KnowledgeSnippet(
                source_id=path.stem,
                title=path.stem,
                text=text,
                tags=[],
            )
        ]

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return

        snippets: list[KnowledgeSnippet] = []
        if self.packs_dir.exists():
            for path in sorted(self.packs_dir.iterdir()):
                if not path.is_file():
                    continue
                if path.suffix.lower() == ".json":
                    snippets.extend(self._load_json_file(path))
                elif path.suffix.lower() == ".jsonl":
                    snippets.extend(self._load_jsonl_file(path))
                elif path.suffix.lower() == ".txt":
                    snippets.extend(self._load_text_file(path))

        self._snippets = snippets
        self._loaded = True

    def all(self) -> list[KnowledgeSnippet]:
        self._ensure_loaded()
        return list(self._snippets)

    def search(self, query: str, top_k: int = 5) -> list[KnowledgeSnippet]:
        self._ensure_loaded()
        q_tokens = self._tokenize(query)
        if not q_tokens or not self._snippets:
            return []

        scored: list[tuple[int, KnowledgeSnippet]] = []
        for snip in self._snippets:
            content = f"{snip.title}\n{snip.text}\n{' '.join(snip.tags)}"
            s_tokens = self._tokenize(content)
            overlap = len(q_tokens & s_tokens)
            if overlap <= 0:
                continue
            # Mild bonus for explicit tag overlap.
            tag_bonus = len(q_tokens & set(snip.tags))
            scored.append((overlap + (2 * tag_bonus), snip))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [snip for _, snip in scored[: max(1, top_k)]]


def snippets_to_context(snippets: list[KnowledgeSnippet]) -> tuple[str, list[str]]:
    if not snippets:
        return "", []

    blocks: list[str] = []
    ids: list[str] = []
    for snip in snippets:
        ids.append(snip.source_id)
        blocks.append(f"[{snip.source_id}] {snip.title}\n{snip.text}")
    return "\n\n".join(blocks), ids
