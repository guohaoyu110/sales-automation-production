"""manual_search: TF-IDF retrieval over the manuals in mock_data/manuals.

Each manual is split into sections at "## " headings. A section is the unit of
retrieval, and its indexed text includes the document title. Tokens are lowercase
Latin/digit words, plus adjacent pairs of CJK characters. Inside a run of two or
more CJK characters, single characters are not indexed, because they match
unrelated words. The standard library is enough for four short documents, so no
vector store or tokenizer package is used.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from src.tools.schemas import ManualHit, ManualSearchInput, ManualSearchOutput

MANUAL_DIR = Path(__file__).resolve().parents[2] / "mock_data" / "manuals"
SYNTHETIC_LABEL = "合成内容"
SNIPPET_MAX_CHARS = 160

_LATIN_TOKEN = re.compile(r"[a-z0-9]+")
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")


def tokenize(text: str) -> list[str]:
    lowered = text.lower()
    tokens = _LATIN_TOKEN.findall(lowered)
    for run in _CJK_RUN.findall(lowered):
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


@dataclass(frozen=True)
class ManualSection:
    document: str
    section: str
    lines: tuple[str, ...]


def parse_manual(text: str, fallback_title: str) -> tuple[str, list[ManualSection]]:
    """Split one manual into its title and sections. Text before the first "## " is not indexed."""
    title = fallback_title
    sections: list[ManualSection] = []
    current_heading: str | None = None
    current_lines: list[str] = []

    def close_section() -> None:
        if current_heading is not None:
            sections.append(
                ManualSection(document=title, section=current_heading, lines=tuple(current_lines))
            )

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("# ") and current_heading is None:
            title = line[2:].strip()
        elif line.startswith("## "):
            close_section()
            current_heading = line[3:].strip()
            current_lines = []
        elif current_heading is not None and line:
            current_lines.append(line)
    close_section()
    return title, sections


class ManualIndex:
    """TF-IDF index over manual sections."""

    def __init__(self, sections: list[ManualSection]) -> None:
        if not sections:
            raise ValueError("manual index needs at least one section")
        self._sections = sections
        count = len(sections)

        section_counts: list[Counter[str]] = []
        document_frequency: Counter[str] = Counter()
        for section in sections:
            indexed_text = "\n".join([section.document, section.section, *section.lines])
            counts = Counter(tokenize(indexed_text))
            section_counts.append(counts)
            document_frequency.update(counts.keys())

        self._idf = {
            term: math.log((1 + count) / (1 + df)) + 1.0 for term, df in document_frequency.items()
        }
        self._vectors = [self._weights(counts) for counts in section_counts]

    @classmethod
    def from_dir(cls, directory: Path | str = MANUAL_DIR) -> "ManualIndex":
        """Build an index from every .md file in a directory.

        Each file must carry the synthetic-content label, so a real manual cannot
        be indexed by mistake.
        """
        paths = sorted(Path(directory).glob("*.md"))
        if not paths:
            raise ValueError(f"no manuals found in {directory}")
        sections: list[ManualSection] = []
        for path in paths:
            text = path.read_text(encoding="utf-8")
            if SYNTHETIC_LABEL not in text:
                raise ValueError(f"{path.name} lacks the '{SYNTHETIC_LABEL}' label")
            _, parsed = parse_manual(text, fallback_title=path.stem)
            sections.extend(parsed)
        return cls(sections)

    def _weights(self, counts: Counter[str]) -> dict[str, float]:
        """TF-IDF weights, L2-normalized. Terms outside the index are skipped."""
        total = sum(counts.values())
        if total == 0:
            return {}
        weights = {
            term: (count / total) * self._idf[term]
            for term, count in counts.items()
            if term in self._idf
        }
        norm = math.sqrt(sum(w * w for w in weights.values()))
        if norm == 0.0:
            return {}
        return {term: w / norm for term, w in weights.items()}

    def search(self, query: str, top_k: int) -> list[ManualHit]:
        query_counts = Counter(tokenize(query))
        query_vector = self._weights(query_counts)
        if not query_vector:
            return []

        scored: list[tuple[float, int]] = []
        for index, vector in enumerate(self._vectors):
            score = sum(weight * vector.get(term, 0.0) for term, weight in query_vector.items())
            if score > 0.0:
                scored.append((score, index))
        scored.sort(key=lambda item: (-item[0], item[1]))

        hits: list[ManualHit] = []
        query_terms = set(query_counts)
        for score, index in scored[:top_k]:
            section = self._sections[index]
            hits.append(
                ManualHit(
                    document=section.document,
                    section=section.section,
                    snippet=_best_snippet(section.lines, query_terms),
                    score=round(score, 6),
                    source_label=SYNTHETIC_LABEL,
                )
            )
        return hits


def _best_snippet(lines: tuple[str, ...], query_terms: set[str]) -> str:
    """Return the line that shares the most terms with the query, truncated to SNIPPET_MAX_CHARS."""
    best_line = lines[0] if lines else ""
    best_overlap = 0
    for line in lines:
        overlap = len(set(tokenize(line)) & query_terms)
        if overlap > best_overlap:
            best_line, best_overlap = line, overlap
    if len(best_line) > SNIPPET_MAX_CHARS:
        return best_line[:SNIPPET_MAX_CHARS] + "…"
    return best_line


@lru_cache(maxsize=1)
def default_manual_index() -> ManualIndex:
    return ManualIndex.from_dir(MANUAL_DIR)


def manual_search(request: ManualSearchInput, index: ManualIndex | None = None) -> ManualSearchOutput:
    active = index if index is not None else default_manual_index()
    return ManualSearchOutput(query=request.query, hits=active.search(request.query, request.top_k))
