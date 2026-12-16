"""DeepSeek key and LLM settings from the environment or Streamlit secrets (task 10.2, Requirement 13.4).

Lookup order for each name in SECRET_NAMES (OPENAI_API_KEY, OPENAI_API_BASE, OPENAI_MODEL):

1. The environment variable. This includes values that python-dotenv loaded from .env, and shell
   variables. A variable that is set and not blank is used, and st.secrets is not read for that name.
2. st.secrets[name], when the secrets file defines it. On Streamlit Community Cloud the values from the
   app's Secrets settings are read this way. A missing secrets file, a missing name, or Streamlit not
   being installed all mean "not set".
3. Not set. The caller decides what that means. The page shows MISSING_KEY_MESSAGE, and the model
   classes raise before sending any request, so the rule-based fallback and the degrade paths run.

Streamlit side effect: when the secrets file is first parsed, Streamlit copies every string value into
os.environ, even when the variable is already set. apply_streamlit_secrets() puts back the values that
were set before it read the secrets, so an existing variable is never replaced.

No function here prints a secret value. The only output is the list of names that were applied.
"""

import os
from typing import Dict, List, Optional

SECRET_NAMES = ("OPENAI_API_KEY", "OPENAI_API_BASE", "OPENAI_MODEL")

MISSING_KEY_MESSAGE = (
    "未配置 DeepSeek 密钥：参数提取将使用规则降级，非标改装复核会降级为技师工单。"
    "请在 Streamlit 的 Secrets 或本地 .env 中设置 OPENAI_API_KEY。"
)


class MissingApiKeyError(RuntimeError):
    """No DeepSeek key is configured. Raised before a request is built, so nothing is sent."""


def has_api_key(api_key: Optional[str]) -> bool:
    """True when the key is a non-blank string. Blank and None count as not configured."""
    return api_key is not None and api_key.strip() != ""


def _read_streamlit_secrets(names: List[str]) -> Dict[str, str]:
    """String values of the named secrets that the secrets file defines. Returns only the names found."""
    try:
        import streamlit as st
    except ImportError:
        return {}

    found: Dict[str, str] = {}
    for name in names:
        try:
            value = st.secrets[name]
        except KeyError:
            continue
        except FileNotFoundError:
            # No secrets file exists, so no other name can be read either.
            break
        except Exception as exc:  # a malformed secrets file; report the exception type only
            print(f"⚠️  无法读取 Streamlit secrets（{type(exc).__name__}），已忽略")
            break
        if isinstance(value, str) and has_api_key(value):
            found[name] = value
    return found


def apply_streamlit_secrets() -> List[str]:
    """Copy st.secrets values into os.environ for the names that are not already set.

    Returns the names that were applied, never their values. Safe to call more than once.
    """
    preset = {name: os.environ[name] for name in SECRET_NAMES if has_api_key(os.environ.get(name))}
    pending = [name for name in SECRET_NAMES if name not in preset]
    if not pending:
        return []

    found = _read_streamlit_secrets(pending)
    # Reading the secrets file can overwrite variables that were already set (see the module docstring).
    os.environ.update(preset)
    for name, value in found.items():
        os.environ[name] = value
    return list(found)


def missing_key_message(api_key: Optional[str]) -> Optional[str]:
    """The page message when no DeepSeek key is configured, or None when a key is set.

    The message is a fixed text. It never includes the key value.
    """
    return None if has_api_key(api_key) else MISSING_KEY_MESSAGE
