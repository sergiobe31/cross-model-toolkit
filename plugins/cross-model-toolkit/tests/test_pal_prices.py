"""pal_prices.py: the dearest rate OpenRouter could apply, cached for a day."""

import io
import json
import time
import urllib.error

import pytest

import pal_prices


def _endpoint(tag, usd_in, usd_out, **extra):
    return {"tag": tag, "pricing": {"prompt": str(usd_in / 1e6),
                                    "completion": str(usd_out / 1e6), **extra}}


ENDPOINTS = {
    "a/model": [
        _endpoint("cheap", 0.04, 0.2),
        _endpoint("usual/fp8", 0.15, 0.5),
        _endpoint("dear-answers", 0.1, 3),
        _endpoint("someone/ultrafast", 90, 90),
    ],
    "a/long": [_endpoint("one", 5, 30, overrides=[
        {"min_prompt_tokens": 272000, "prompt": "0.00001", "completion": "0.000045"}])],
    "a/router": [],
    "a/variable": [_endpoint("x", -1e6, -1e6)],
}


@pytest.fixture()
def network(monkeypatch):
    calls = []

    def urlopen(url, timeout):
        calls.append(url)
        model = url.split("/models/")[1].rsplit("/endpoints", 1)[0]
        if model not in ENDPOINTS:
            raise urllib.error.HTTPError(url, 404, "not found", {}, None)
        return io.BytesIO(json.dumps({"data": {"endpoints": ENDPOINTS[model]}}).encode())
    monkeypatch.setattr(pal_prices.urllib.request, "urlopen", urlopen)
    return calls


@pytest.fixture()
def offline(monkeypatch):
    def urlopen(url, timeout):
        raise OSError("no network")
    monkeypatch.setattr(pal_prices.urllib.request, "urlopen", urlopen)


def test_takes_the_dearest_rate_that_can_apply(network, tmp_path):
    price, _ = pal_prices.lookup("a/model", str(tmp_path))
    assert price == {"input": pytest.approx(0.15), "output": pytest.approx(3)}


def test_long_prompts_use_their_own_rate(network, tmp_path):
    short, _ = pal_prices.lookup("a/long", str(tmp_path), 1000)
    long, _ = pal_prices.lookup("a/long", str(tmp_path), 300_000)
    assert (short["input"], long["input"]) == (pytest.approx(5), pytest.approx(10))
    assert long["output"] == pytest.approx(45)


def test_one_request_a_day_per_model(network, tmp_path):
    for model in ("a/model", "a/long", "a/model", "a/router", "a/router"):
        pal_prices.lookup(model, str(tmp_path))
    assert len(network) == 3


@pytest.mark.parametrize("model", ["a/router", "a/variable", "a/unknown"])
def test_no_fixed_price(network, tmp_path, model):
    price, reason = pal_prices.lookup(model, str(tmp_path))
    assert price is None and model in reason


def _cached(tmp_path, age_seconds):
    (tmp_path / "openrouter_prices.json").write_text(json.dumps(
        {"a/model": {"fetched": time.time() - age_seconds, "rates": [[0, 9, 9]]}}))


def test_old_cache_is_refreshed(network, tmp_path):
    _cached(tmp_path, 2 * 86400)
    assert pal_prices.lookup("a/model", str(tmp_path))[0]["input"] == pytest.approx(0.15)


def test_offline_uses_the_old_answer_then_the_committed_table(offline, tmp_path, monkeypatch):
    monkeypatch.setattr(pal_prices, "table_price", lambda model, path: ("table", path))
    assert pal_prices.lookup("a/model", str(tmp_path))[0] == "table"
    _cached(tmp_path, 9 * 86400)
    assert pal_prices.lookup("a/model", str(tmp_path))[0] == {"input": 9, "output": 9}


def test_unreadable_cache_is_ignored(network, tmp_path):
    (tmp_path / "openrouter_prices.json").write_text("[broken")
    assert pal_prices.lookup("a/model", str(tmp_path))[0]
