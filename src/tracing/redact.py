"""Sensitive-key removal and argument summaries for trace events (Requirement 8.3).

Keys are removed, not masked, so a secret value and its key name never reach a trace.
A key is sensitive when its lowercase name contains "key", "authorization", "secret",
"password" or "passwd", or when it has "token" as a whole word (access_token, auth_token),
which keeps names such as max_tokens and prompt_tokens. Bearer credentials in free text
are replaced with a placeholder. scrub_error also removes the configured API key and MYSQL_URL
values from error text before it is stored (task 4.14).
"""

import json
import os
import re
from typing import Any, Iterable, Optional

from src.utils.config_manager import get_config

SUMMARY_LIMIT = 200

_SENSITIVE_SUBSTRINGS = ("key", "authorization", "secret", "password", "passwd")
_BEARER = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+")


def is_sensitive_key(name: str) -> bool:
    lowered = name.lower().replace("-", "_").replace(" ", "_")
    if any(part in lowered for part in _SENSITIVE_SUBSTRINGS):
        return True
    return "token" in lowered.split("_")


def strip_sensitive(value: Any) -> Any:
    """A copy of value with every sensitive key removed, at any depth."""
    if isinstance(value, dict):
        return {
            key: strip_sensitive(item)
            for key, item in value.items()
            if not (isinstance(key, str) and is_sensitive_key(key))
        }
    if isinstance(value, (list, tuple)):
        return [strip_sensitive(item) for item in value]
    return value


def scrub_text(text: str) -> str:
    return _BEARER.sub("Bearer <redacted>", text)


def scrub_values(text: str, secrets: Iterable[str]) -> str:
    """Replace each non-empty secret value found in text. Used when the secret value is known, e.g. a configured API key."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text


def scrub_error(text: str, api_key: Optional[str] = None) -> str:
    """Error text that is safe to store in state, the trace or a report (task 4.14).

    Removes Bearer credentials, the API key value and the MYSQL_URL value. api_key defaults to the
    configured LLM key. MYSQL_URL is read from the environment at call time. Call this before
    truncating: a secret cut in half by a length cap no longer matches, and its first part would leak.
    """
    key = get_config().llm.api_key if api_key is None else api_key
    return scrub_values(scrub_text(text), [key, os.getenv("MYSQL_URL", "")])


def truncate(text: str, limit: int = SUMMARY_LIMIT) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _parse(arguments: Any) -> Any:
    """Parsed JSON for text arguments. Raises json.JSONDecodeError for text that does not parse."""
    if isinstance(arguments, str):
        return json.loads(arguments or "{}")
    return arguments


def _sensitive_names(value: Any) -> set[str]:
    if isinstance(value, dict):
        names = {key for key in value if isinstance(key, str) and is_sensitive_key(key)}
        for item in value.values():
            names |= _sensitive_names(item)
        return names
    if isinstance(value, (list, tuple)):
        return set().union(*(_sensitive_names(item) for item in value)) if value else set()
    return set()


def summarize_arguments(arguments: Any) -> str:
    """A short, safe summary of tool arguments: sensitive keys removed, at most 200 characters.

    Arguments that are not valid JSON are not echoed. Only their length is shown, because
    removing keys from text that does not parse is not reliable.
    """
    try:
        parsed = _parse(arguments)
    except json.JSONDecodeError:
        return f"<unparsed arguments, {len(arguments)} chars>"
    try:
        text = json.dumps(strip_sensitive(parsed), ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return "<unserializable arguments>"
    return truncate(scrub_text(text))


def scrub_message(message: str, arguments: Any) -> str:
    """An error message with the names of sensitive argument keys replaced.

    Validation errors quote the offending field name, so a secret key name could appear in a
    failure message. This replaces each sensitive name found in the arguments.
    """
    try:
        names = _sensitive_names(_parse(arguments))
    except json.JSONDecodeError:
        names = set()
    for name in sorted(names, key=len, reverse=True):
        message = message.replace(name, "<sensitive field>")
    return scrub_text(message)
