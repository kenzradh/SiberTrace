import json
from types import SimpleNamespace

import pytest

from sibertrace.ai import (
    BaseProvider, DeepSeekProvider, EchoProvider, OllamaProvider,
    get_provider, validate_ai_payload,
)


def payload(**overrides):
    return {"kategori": "judol", "keyakinan": 0.9,
            "alasan": "fixture", "evidence": ["slot gacor"], **overrides}


@pytest.mark.parametrize("raw", [None, [], "json", 1,
    payload(kategori="unknown"), payload(evidence="slot gacor"),
    payload(evidence={"quote": "slot gacor"}), payload(evidence=[1]),
    payload(evidence=[None]), payload(evidence=None),
    payload(kategori=123), payload(alasan=[]),
    payload(evidence=["x" * 200 + " false suffix"]),
    payload(evidence=["quote"] * 9)])
def test_invalid_payload_raises_value_error(raw):
    with pytest.raises(ValueError):
        validate_ai_payload(raw)


def test_valid_payload_keeps_whole_quote():
    quote = "x" * 200
    assert validate_ai_payload(payload(evidence=[quote]))["evidence"] == [quote]


def test_prepare_bounds_title_and_text():
    user, digest = BaseProvider()._prepare("T" * 100, "X" * 100, 8)
    assert "T" * 8 in user and "T" * 9 not in user
    assert "X" * 8 in user and "X" * 9 not in user
    assert len(digest) == 64


@pytest.mark.parametrize("slug", ["ollama", "deepseek"])
@pytest.mark.parametrize("limits", [(2.5, 9), (9, 2.5)])
def test_factory_forwards_limits_and_ignores_proxy_env(monkeypatch, slug, limits):
    settings = SimpleNamespace(
        ollama_url="http://fixture.invalid", ollama_model="fixture",
        deepseek_base_url="http://fixture.invalid", deepseek_model="fixture",
        deepseek_api_key_env="SIBERTRACE_TEST_KEY", ai_max_output_tokens=37,
        timeout_s=limits[0], max_total_seconds=limits[1],
    )
    monkeypatch.setenv("SIBERTRACE_TEST_KEY", "fixture-not-secret")
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        content = json.dumps(payload())
        data = {"message": {"content": content},
                "choices": [{"message": {"content": content}}]}
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: data)

    monkeypatch.setattr("httpx.post", post)
    result = get_provider(slug, settings).classify("title", "slot gacor")
    assert result.status == "sukses"
    assert len(calls) == 1
    kwargs = calls[0][1]
    assert kwargs["timeout"] == 2.5
    assert kwargs["trust_env"] is False
    body = kwargs["json"]
    assert (body["options"]["num_predict"] if slug == "ollama"
            else body["max_tokens"]) == 37


@pytest.mark.parametrize("provider", [OllamaProvider("http://fixture.invalid", "fixture"),
    DeepSeekProvider("http://fixture.invalid", "fixture", "fixture-not-secret")])
def test_constructor_output_default(provider):
    assert provider.max_output_tokens == 256


@pytest.mark.parametrize("slug", ["ollama", "deepseek"])
def test_provider_invalid_model_output_returns_error(monkeypatch, slug):
    def post(*args, **kwargs):
        content = json.dumps(payload(evidence="not a list"))
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "message": {"content": content},
            "choices": [{"message": {"content": content}}],
        })

    monkeypatch.setattr("httpx.post", post)
    provider = (OllamaProvider("http://fixture.invalid", "fixture") if slug == "ollama"
                else DeepSeekProvider("http://fixture.invalid", "fixture", "fixture-not-secret"))
    assert provider.classify("", "").status == "error"


@pytest.mark.parametrize("text", ["Slot Gacor dan Judi Online", "konten netral"])
def test_echo_evidence_is_actual_text_quote(text):
    result = EchoProvider().classify("fixture", text)
    assert all(quote in text for quote in result.evidence)
    if "Slot Gacor" in text:
        assert result.evidence
    else:
        assert result.evidence == []
