import pytest
import tiktoken

from webai_bridge.core import context


@pytest.fixture(autouse=True)
def _offline_tiktoken(monkeypatch):
    def _fail(*args, **kwargs):
        raise OSError("network disabled in tests")

    context._encoding.cache_clear()
    monkeypatch.setattr(tiktoken, "get_encoding", _fail)
    yield
    context._encoding.cache_clear()
