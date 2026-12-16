"""DeepSeek key lookup from the environment or Streamlit secrets, and the missing-key path (task 10.2).

Validates: Requirement 13.4 (the page explains a missing key, and keys stay out of the repository).

st.secrets is replaced by a fake object, so no secrets file is read and no model is called. The fake
copies its values into os.environ on the first read, as Streamlit's loader does. The HTTP recorder
blocks every httpx request at the transport, so a test fails if any request would leave the process.
"""

import os
import re
import sys
import tomllib
from pathlib import Path

import httpx
import pytest
import streamlit

from src.agent import llm_service as llm_service_module
from src.agent.graph import process_inquiry
from src.agent.llm_service import LLMService
from src.routing.router import TaskType
from src.runtime.model import DeepSeekChatModel, ModelNotConfiguredError
from src.utils import config_manager
from src.utils.config_manager import get_config
from src.utils.key_config import (
    MISSING_KEY_MESSAGE,
    SECRET_NAMES,
    apply_streamlit_secrets,
    missing_key_message,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
# Fake values only. They look like keys so that the no-leak assertions are meaningful.
FAKE_KEY = "sk-test-fake-key-0123456789abcdef"
SECRET_KEY = "sk-test-secret-key-fedcba9876543210"
STANDARD_INQUIRY = "丰田FJ40的车身面板，1978年的，要2套"
# Rules can read this text without the model: make, model, part and the "已改装" keyword.
NONSTANDARD_INQUIRY = "丰田FJ40的车身面板，1978年的，已改装，发动机换成了LS3 V8"


class FakeSecrets:
    """Stands in for st.secrets. The first read copies every value into os.environ, as Streamlit does."""

    def __init__(self, values=None, *, missing_file=False):
        self._values = dict(values or {})
        self._missing_file = missing_file
        self._loaded = False
        self.reads: list[str] = []

    def __getitem__(self, name):
        self.reads.append(name)
        if self._missing_file:
            raise FileNotFoundError("No secrets files found.")
        if not self._loaded:
            self._loaded = True
            for key, value in self._values.items():
                os.environ[key] = value
        if name not in self._values:
            raise KeyError(name)
        return self._values[name]


@pytest.fixture
def clean_key_env(monkeypatch):
    """No key settings, and a fresh config for each test.

    A blank value counts as unset. load_dotenv() does not replace a variable that is already set,
    so a developer's .env cannot bring the key back during a test (the same convention as
    tests/test_tool_backend.py). monkeypatch restores the environment afterwards.
    """
    for name in SECRET_NAMES:
        monkeypatch.setenv(name, "")
    monkeypatch.setattr(config_manager, "_config", None)
    # The workflow's extraction service keeps the config it was built with. Start without one.
    monkeypatch.setattr(llm_service_module, "_llm_service", None)
    return monkeypatch


@pytest.fixture
def secrets(monkeypatch):
    def install(values=None, *, missing_file=False) -> FakeSecrets:
        fake = FakeSecrets(values, missing_file=missing_file)
        monkeypatch.setattr(streamlit, "secrets", fake)
        return fake

    return install


@pytest.fixture
def http_recorder(monkeypatch):
    """Record every request that reaches the httpx transport, and refuse it."""
    attempts: list[str] = []

    def refuse(self, request):
        attempts.append(str(request.url))
        raise ConnectionError("network is disabled in this test")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    return attempts


# ---- lookup order ------------------------------------------------------------------

def test_env_var_is_used_and_secrets_are_not_read_for_it(clean_key_env, secrets):
    clean_key_env.setenv("OPENAI_API_KEY", FAKE_KEY)
    fake = secrets({"OPENAI_API_KEY": SECRET_KEY})

    assert apply_streamlit_secrets() == []
    # The key is not read from st.secrets. The base URL and model are read because they are unset.
    assert fake.reads == ["OPENAI_API_BASE", "OPENAI_MODEL"]
    assert os.environ["OPENAI_API_KEY"] == FAKE_KEY
    assert get_config().llm.api_key == FAKE_KEY


def test_secret_is_applied_to_the_environment_when_the_env_var_is_unset(clean_key_env, secrets):
    secrets({
        "OPENAI_API_KEY": SECRET_KEY,
        "OPENAI_API_BASE": "https://example.invalid/v1",
        "OPENAI_MODEL": "deepseek-chat",
    })

    assert apply_streamlit_secrets() == list(SECRET_NAMES)
    config = get_config().llm
    assert config.api_key == SECRET_KEY
    assert config.base_url == "https://example.invalid/v1"
    assert config.model == "deepseek-chat"


def test_applying_a_secret_never_overwrites_a_variable_already_set(clean_key_env, secrets):
    clean_key_env.setenv("OPENAI_API_KEY", FAKE_KEY)
    # The loader copies OPENAI_API_KEY too when the file is read for OPENAI_API_BASE.
    secrets({"OPENAI_API_KEY": SECRET_KEY, "OPENAI_API_BASE": "https://example.invalid/v1"})

    assert apply_streamlit_secrets() == ["OPENAI_API_BASE"]
    assert os.environ["OPENAI_API_KEY"] == FAKE_KEY
    assert get_config().llm.api_key == FAKE_KEY


def test_blank_env_var_counts_as_unset(clean_key_env, secrets):
    clean_key_env.setenv("OPENAI_API_KEY", "   ")
    secrets({"OPENAI_API_KEY": SECRET_KEY})

    assert apply_streamlit_secrets() == ["OPENAI_API_KEY"]
    assert get_config().llm.api_key == SECRET_KEY


def test_missing_secrets_file_counts_as_not_set(clean_key_env, secrets):
    fake = secrets(missing_file=True)

    assert apply_streamlit_secrets() == []
    # The first missing-file error ends the lookup, so the file is not probed for every name.
    assert fake.reads == ["OPENAI_API_KEY"]
    config = get_config().llm
    assert config.api_key == ""
    assert missing_key_message(config.api_key) == MISSING_KEY_MESSAGE


def test_name_missing_from_an_existing_secrets_file_counts_as_not_set(clean_key_env, secrets):
    secrets({"OPENAI_API_BASE": "https://example.invalid/v1"})

    assert apply_streamlit_secrets() == ["OPENAI_API_BASE"]
    assert get_config().llm.api_key == ""


def test_lookup_works_without_streamlit_installed(clean_key_env, monkeypatch):
    monkeypatch.setitem(sys.modules, "streamlit", None)  # `import streamlit` now raises ImportError

    assert apply_streamlit_secrets() == []
    assert get_config().llm.api_key == ""


# ---- missing key: page message and no request --------------------------------------

def test_missing_key_message_is_shown_only_when_no_key_is_set():
    assert missing_key_message("") == MISSING_KEY_MESSAGE
    assert missing_key_message("   ") == MISSING_KEY_MESSAGE
    assert missing_key_message(None) == MISSING_KEY_MESSAGE
    assert missing_key_message(FAKE_KEY) is None


def test_missing_key_message_text_contains_no_key_value(clean_key_env):
    clean_key_env.setenv("OPENAI_API_KEY", FAKE_KEY)

    message = missing_key_message("")

    assert message == MISSING_KEY_MESSAGE
    assert FAKE_KEY not in message
    assert "sk-" not in message
    assert "OPENAI_API_KEY" in message  # the setting name is shown, its value is not


def test_missing_key_message_is_chinese_and_says_where_to_set_the_key():
    assert "未配置 DeepSeek 密钥" in MISSING_KEY_MESSAGE
    assert "规则降级" in MISSING_KEY_MESSAGE
    assert "技师工单" in MISSING_KEY_MESSAGE
    assert "Streamlit 的 Secrets" in MISSING_KEY_MESSAGE
    assert ".env" in MISSING_KEY_MESSAGE


def test_no_key_model_methods_send_no_request(clean_key_env, secrets, http_recorder):
    """The real methods, without the no_llm_network fixture: the check happens before any request."""
    secrets(missing_file=True)

    outcome = LLMService().extract_with_outcome(STANDARD_INQUIRY)
    assert outcome.mode == "rule"
    assert outcome.failure.error_type == "MissingApiKeyError"
    assert outcome.params["make"] == "toyota"  # the rule fallback still runs

    with pytest.raises(ModelNotConfiguredError):
        DeepSeekChatModel.from_config().complete([{"role": "user", "content": "hi"}], [], timeout_s=5.0)

    assert http_recorder == []


def test_no_key_workflow_degrades_without_a_request(clean_key_env, secrets, http_recorder):
    secrets(missing_file=True)

    standard = process_inquiry(STANDARD_INQUIRY)
    assert standard["status"] != "failed"
    assert "MissingApiKeyError" in [f["error_type"] for f in standard["trace_events"] if f["kind"] == "failure"]

    nonstandard = process_inquiry(NONSTANDARD_INQUIRY)
    assert nonstandard["task_type"] == TaskType.NONSTANDARD_REVIEW.value
    assert nonstandard["route_decision"] == "tech_review"
    # The technician assistant degrades to the work order, and the degrade names the missing-key error.
    assert nonstandard["agent_output"]["status"] == "degraded"
    assert nonstandard["agent_output"]["failure"]["error_type"] == "ModelNotConfigured"

    assert http_recorder == []


def test_page_shows_the_missing_key_message_and_runs_without_a_request(
    clean_key_env, secrets, http_recorder, no_llm_network
):
    """The Streamlit page with no key: the message is shown, and a scenario still runs on rules."""
    from streamlit.testing.v1 import AppTest

    secrets(missing_file=True)

    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=60).run()
    assert not at.exception
    assert [w.value for w in at.warning] == [MISSING_KEY_MESSAGE]

    at.button(key="btn_场景4: 非标改装兼容性").click().run()
    assert not at.exception
    assert "error" not in at.session_state["current_result"]
    assert http_recorder == []


def test_page_has_no_missing_key_message_when_a_key_is_set(clean_key_env, secrets):
    from streamlit.testing.v1 import AppTest

    clean_key_env.setenv("OPENAI_API_KEY", FAKE_KEY)
    secrets(missing_file=True)

    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=60).run()

    assert not at.exception
    assert MISSING_KEY_MESSAGE not in [w.value for w in at.warning]


# ---- repository template -----------------------------------------------------------

def test_secrets_template_is_at_the_project_root_and_holds_only_placeholders():
    template = PROJECT_ROOT / "secrets.toml.example"
    text = template.read_text(encoding="utf-8")
    values = tomllib.loads(text)

    assert set(values) == set(SECRET_NAMES)
    assert values["OPENAI_API_KEY"] == "your-deepseek-key-here"
    assert re.search(r"sk-[A-Za-z0-9]{8,}", text) is None
