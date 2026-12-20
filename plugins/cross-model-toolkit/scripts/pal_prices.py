#!/usr/bin/env python3
"""What a call could cost at worst, for the guard's estimate and money ceiling.

OpenRouter spreads a model's calls among many providers and bills the rate of
whichever one answers. The price on its model list belongs to one of the cheapest:
the first real send through the guard was charged 3.6 times that. So this asks
for every provider's rate (public, no key needed, at most once a day per model)
and takes the dearest one, which is what makes a ceiling mean something. The committed table
(config/pal_price_table.json) holds list prices: it is only the offline fallback.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from pal_pre_send_check import DEFAULT_PRICE_TABLE, table_price

ENDPOINTS_URL = "https://openrouter.ai/api/v1/models/{}/endpoints"
CACHE_SECONDS = 24 * 3600
TIMEOUT_SECONDS = 10
# The other faster-and-dearer tiers can serve a call that did not ask for them
# (openrouter.ai/docs/guides/features/service-tiers); this one never does.
OPT_IN_TIER = "ultrafast"


def _fetch(model):
    """Every rate that can apply, as ``[from_prompt_tokens, usd_in, usd_out]`` per
    million tokens. Empty if the model does not exist or has no price of its own."""
    url = ENDPOINTS_URL.format(urllib.parse.quote(model))
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as resp:
            endpoints = json.load(resp)["data"]["endpoints"]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return []
        raise
    rates = []
    for e in endpoints:
        if OPT_IN_TIER in e.get("tag", "").split("/"):
            continue
        base = e["pricing"]
        # overrides: dearer rates from a given prompt length on
        for p in (base, *(base.get("overrides") or [])):
            usd_in = float(p.get("prompt", base["prompt"]))
            usd_out = float(p.get("completion", base["completion"]))
            if usd_in >= 0 and usd_out >= 0:
                rates.append([p.get("min_prompt_tokens") or 0, usd_in * 1e6, usd_out * 1e6])
    return rates


def _read_cache(path):
    try:
        with open(path, encoding="utf-8") as fh:
            cache = json.load(fh)
        return cache if isinstance(cache, dict) else {}
    except (OSError, ValueError):
        return {}


def lookup(model, state, prompt_tokens=0):
    """``({"input", "output"}, source)`` in USD per million tokens, or
    ``(None, reason)`` when the price is unknown."""
    path = os.path.join(state, "openrouter_prices.json")
    cache = _read_cache(path)
    known = cache.get(model)
    if known is None or time.time() - known["fetched"] > CACHE_SECONDS:
        try:
            known = {"fetched": time.time(), "rates": _fetch(model)}
        except (OSError, ValueError, KeyError, TypeError):
            pass  # offline: an old answer, if there is one, beats nothing
        else:
            cache[model] = known
            try:
                os.makedirs(state, exist_ok=True)
                tmp = f"{path}.{os.getpid()}.tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(cache, fh)
                os.replace(tmp, path)
            except OSError:
                pass  # not cached: it will be asked for again
    if known is None:
        return table_price(model, DEFAULT_PRICE_TABLE)
    rates = [r for r in known["rates"] if r[0] <= prompt_tokens]
    if not rates:
        return None, f"OpenRouter lists no fixed price for {model}"
    day = time.strftime("%Y-%m-%d", time.localtime(known["fetched"]))
    return ({"input": max(r[1] for r in rates), "output": max(r[2] for r in rates)},
            f"dearest OpenRouter provider, {day}")
