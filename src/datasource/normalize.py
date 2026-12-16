"""Key normalization shared by data sources and tools."""

import re

_SEPARATORS = re.compile(r"[\s\-_]+")


def normalize_key(text: str) -> str:
    """Normalize a make, model or part type name.

    Lowercases the text, trims it, and turns runs of spaces, hyphens and
    underscores into a single underscore: "Body Panels" -> "body_panels".
    """
    return _SEPARATORS.sub("_", text.strip().lower()).strip("_")


def normalize_engine(text: str) -> str:
    """Normalize an engine description for substring matching.

    Lowercases the text and collapses whitespace and underscores, so
    "5.0L_V8" and "5.0L V8" both become "5.0l v8".
    """
    return " ".join(text.lower().replace("_", " ").split())
