"""Numeric check for printed report content, shared by the report tests.

A report passes when every standalone number it prints can be traced to a value in the tool output
it was built from. The formats a template may print for a value are allowed (for example 2499.98
printed as "2,499.98", and a float printed with one decimal place).
"""

import re
from typing import Any

# Numbers that stand alone. Digits inside identifiers such as cust_001 or BP-FJ40-78 are skipped.
NUMBER = re.compile(r"(?<![A-Za-z0-9_\-.])\d[\d,]*(?:\.\d+)?(?![A-Za-z0-9_])")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def numbers_in_output(values) -> set[str]:
    """Strings a template may print for the given input values (for example 2499.98 -> "2,499.98")."""
    allowed: set[str] = set()
    for value in values:
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            allowed.add(str(value))
        elif isinstance(value, float):
            allowed.update({f"{value:.2f}", f"{value:.1f}", f"{value * 100:.1f}"})
    return allowed


def leaf_numbers(obj: Any) -> list:
    if isinstance(obj, dict):
        return [n for v in obj.values() for n in leaf_numbers(v)]
    if isinstance(obj, list):
        return [n for v in obj for n in leaf_numbers(v)]
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        return [obj]
    return []


def printed_numbers(content: str) -> set[str]:
    """Standalone numeric tokens in the content, without commas. Dates are skipped."""
    text = DATE.sub("", content)
    return {token.replace(",", "") for token in NUMBER.findall(text)}
