"""Keyword retrieval over public Midnight Mansion case files."""

from __future__ import annotations

import re
from pathlib import Path

from mystery import case

_STOPWORDS = {
    "the",
    "and",
    "for",
    "was",
    "were",
    "with",
    "that",
    "this",
    "from",
    "have",
    "has",
    "had",
    "about",
    "into",
    "what",
    "when",
    "where",
    "who",
    "why",
    "how",
    "did",
    "are",
    "but",
    "not",
    "any",
    "all",
    "she",
    "his",
    "her",
    "him",
}

_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_QUERY_TERMS = {"gloves": "glove"}


def _tokenize(text: str) -> set[str]:
    return {
        _QUERY_TERMS.get(tok, tok)
        for tok in _TOKEN_RE.findall(text.lower())
        if tok not in _STOPWORDS
    }


def load_passages(files_dir: Path | None = None) -> list[dict[str, str]]:
    """Load markdown sections split by '##' headings from mystery/data/case_files/."""
    root = files_dir or (case.DATA / "case_files")
    passages: list[dict[str, str]] = []
    if not root.is_dir():
        return passages

    for md_path in sorted(root.glob("*.md")):
        raw = md_path.read_text(encoding="utf-8")
        current_heading = md_path.stem
        buf: list[str] = []
        for line in raw.splitlines():
            if line.startswith("## "):
                if buf:
                    text = "\n".join(buf).strip()
                    if text:
                        passages.append(
                            {"source": md_path.name, "heading": current_heading, "text": text}
                        )
                    buf = []
                current_heading = line[3:].strip()
            else:
                buf.append(line)
        if buf:
            text = "\n".join(buf).strip()
            if text:
                passages.append(
                    {"source": md_path.name, "heading": current_heading, "text": text}
                )
    return passages


def search(query: str, top_k: int = 3, files_dir: Path | None = None) -> list[dict[str, str]]:
    """Return top matching case-file passages by keyword overlap, or [] if none match."""
    q_tokens = _tokenize(query or "")
    if not q_tokens:
        return []

    scored: list[tuple[int, dict[str, str]]] = []
    for passage in load_passages(files_dir):
        p_tokens = _tokenize(f"{passage['heading']} {passage['text']}")
        overlap = len(q_tokens & p_tokens)
        if overlap > 0:
            scored.append((overlap, passage))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["source"], pair[1]["heading"]))
    return [item for _, item in scored[:top_k]]
