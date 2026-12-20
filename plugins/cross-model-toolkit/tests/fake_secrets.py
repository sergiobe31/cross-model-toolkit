"""INVENTED credentials for the tests: random characters from a fixed seed behind
each vendor's public prefix. Built at run time so no key-shaped literal is ever
committed (and no push-protection scanner trips on this repo)."""

import random
import string

_RNG = random.Random(20261220)
_ALNUM = string.ascii_letters + string.digits
_HEX = "0123456789abcdef"


def _r(n, alphabet=_ALNUM):
    return "".join(_RNG.choice(alphabet) for _ in range(n))


OPAQUE = _r(40)

# The formats the old regex list missed (issue 2 of the 2026-12-20 review).
MISSED_BEFORE = {
    "openai project key": "sk-proj-" + _r(48),
    "google api key": "AIza" + _r(35),
    "github oauth token": "gho_" + _r(36),
    "huggingface token": "hf_" + _r(34, string.ascii_letters),
    "stripe live key": "sk_" + "live_" + _r(24),
    "env assignment": "OPENAI_API_KEY=" + OPAQUE,
    "json field": '"api_key": "' + OPAQUE + '"',
}

# Caught by the in-process list; used as ordinary examples in the tests.
OPENROUTER = "sk-or-" + "v1-" + _r(64, _HEX)
GITHUB_PAT = "ghp_" + _r(36)
# Same shape as DeepSeek's keys: gitleaks has no rule for it.
GENERIC_SK = "sk-" + _r(32, _HEX)
