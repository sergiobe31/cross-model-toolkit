# Credits & Attribution

This toolkit stands on other people's work. This file separates — as honestly as I can — **what was
already built (and by whom)** from **what is original to this project**. If you only read one thing,
read the TL;DR.

## TL;DR

- The second-model **engine** — the PAL MCP server and *all* of its tools — is **not mine**. It's
  [`BeehiveInnovations/pal-mcp-server`](https://github.com/BeehiveInnovations/pal-mcp-server), run via
  `uvx` from a **minimal fork** of mine that adds one patch (section 1 below). This is the single
  biggest functional piece of the toolkit.
- The **`/interceptor` skeleton** and its SKILL conventions came from
  [`affaan-m/ECC`](https://github.com/affaan-m/ECC) (MIT).
- **`/debate`'s loop design** was adapted (ideas, not code) from
  [`Alex-R-A/llm-argumentation-protocol`](https://github.com/Alex-R-A/llm-argumentation-protocol).
- The **"modify, don't execute" guard** is a pattern from
  [`linshenkx/prompt-optimizer`](https://github.com/linshenkx/prompt-optimizer) (no code copied).
- **What is original here:** the *packaging* into a native Claude Code plugin, the *GLM 1M-context
  fix*, the *OpenRouter reasoning fix* (the patch in that fork), the *pre-send guard* (secret check,
  ceilings, spending log), the *claim-by-claim cross-model adjudication discipline*, and the *skills
  as written* plus the *documentation* — authored by **Sergio together with Claude** (Anthropic's
  Claude Code).

---

## What comes from other repositories (NOT original to this project)

### 1. The second model itself — `BeehiveInnovations/pal-mcp-server` — *the biggest piece*

Everything that actually talks to the second model (GLM-5.2 by default) — every `mcp__…_pal__*` tool (`chat`, `consensus`,
`challenge`, `thinkdeep`, `planner`, `codereview`, `precommit`, `secaudit`, `testgen`, `refactor`,
`debug`, `tracer`, `docgen`, `analyze`, `listmodels`, `apilookup`, `version`) — is the **PAL MCP
server** — authored by **BeehiveInnovations**. Essentially all of that code is theirs, not mine.

This plugin runs a **minimal fork** of PAL with exactly **one** functional change: a ~50-line patch
to `providers/openai_compatible.py` that maps PAL's per-call `thinking_mode` onto OpenRouter's
`reasoning` request-body field — so reasoning-capable OpenRouter models actually reason — and
surfaces the returned reasoning trace. It is gated on the OpenRouter provider **and** the registry's
`supports_extended_thinking` flag, so it is byte-identical to upstream for every other model and for
non-OpenRouter providers. The fork's only other edits are to its packaging: `mcp` capped below 2.0
(2.0 removed an API the server uses) in `pyproject.toml` and `requirements.txt`, and the version
number. Everything else in PAL is upstream's, unmodified.

At run time this plugin's own **guard** (`scripts/pal_guarded_server.py`, original work) starts that
server inside its process, checks every `chat` call and removes the tools it cannot check. That code
lives here, not in the fork.

- Upstream source: https://github.com/BeehiveInnovations/pal-mcp-server (commit `7afc7c1`, v9.8.2)
- Our fork: https://github.com/sergiobe31/pal-mcp-server (branch `openrouter-reasoning`), pinned by
  SHA in `plugins/cross-model-toolkit/.mcp.json`. `git diff 7afc7c1..<fork-sha>` shows exactly the
  reasoning patch and those packaging lines — nothing else.
- License: Apache 2.0, per the upstream repo — the fork preserves it; upstream's terms apply.

### 2. `/interceptor` skeleton & SKILL conventions — `affaan-m/ECC` (MIT)

The structure/scaffolding of the `interceptor` skill and the SKILL.md conventions are **adapted from
ECC**. The pipeline, rubric and guards *as written* were reworked for this toolkit (by Sergio +
Claude), but the bones come from ECC and the credit belongs there. The shared
`references/adjudication-protocol.md` convention — a skill pointing to one canonical reference doc
instead of restating it — also follows ECC's `references/`-schema pattern (e.g. its `brand-voice` skill).

- Source: https://github.com/affaan-m/ECC
- License: **MIT** — its copyright/permission notice should travel with any substantial reuse.

### 3. "Modify, don't execute" guard — `linshenkx/prompt-optimizer` (copyleft)

The discipline that the prompt-building skill **produces a prompt and never obeys it** is a *pattern*
borrowed from prompt-optimizer. **Idea only — no code was copied**, so the copyleft terms attach to
their code, not to this repo.

- Source: https://github.com/linshenkx/prompt-optimizer
- License: copyleft — relevant only if you copy their **code** (this project doesn't).

### 4. `/debate` loop design — `Alex-R-A/llm-argumentation-protocol` (no license)

The debate loop adapts the **evidence-gate / decision-framing / deliberation-persistence** ideas from
this protocol (skills-based cross-vendor debate). **Design inspiration only — no code copied.** Note
the upstream repo states **no license** (i.e. all rights reserved), so do not copy its code without
permission; ideas/design are what was reused here.

- Source: https://github.com/Alex-R-A/llm-argumentation-protocol

### External reference (not a dependency)

- **arXiv 2505.19477** — the basis for `/debate`'s 2–3 round cap (debate amplifies shared bias after
  round 1). Cited, not incorporated.

---

## What IS original to this project (Sergio, with Claude)

These are the parts written for this toolkit. They were authored by **Sergio in pairing with Claude**
(Anthropic's Claude Code) — the SKILL files already record this as `author: Sergio + Claude`.

1. **Packaging as a native Claude Code plugin.** Assembling the PAL server + the two skills + the
   model config into one versioned, installable unit, with the secret handled natively:
   - `.claude-plugin/marketplace.json` — the marketplace catalog.
   - `plugins/cross-model-toolkit/.claude-plugin/plugin.json` — the manifest + the `userConfig`
     `openrouter_api_key` marked `sensitive` (→ system keychain, never in the repo).
   - `plugins/cross-model-toolkit/.mcp.json` — the wiring: `${user_config.openrouter_api_key}`,
     `DEFAULT_MODEL=auto`, `OPENROUTER_MODELS_CONFIG_PATH` (the superset registry, item 2), and `uvx`
     pinned by SHA to the reasoning fork (item 6).
   - *This is what makes "bring your own key, never share mine" work by design.*

2. **The GLM-5.2 1M-context fix** — `plugins/cross-model-toolkit/config/pal_openrouter_models.json`.
   Diagnosed that PAL falls back to a generic 32K window for models it doesn't know
   (`providers/openrouter.py:_lookup_capabilities`), which was silently capping GLM. Declared
   `z-ai/glm-5.2` with its real **1,048,576**-token window so the registry hit bypasses the fallback.
   This is original troubleshooting + fix, not borrowed. *Now wired by **default**: the registry is a
   generated **superset** (PAL's 27 bundled models at the pinned SHA + a curated overlay of added
   entries, incl. GLM @ 1M, plus intentional reasoning-flag overrides on 11 base models — built by
   `scripts/build_registry.py`), so GLM gets its full window while every other model keeps the correct
   one — no opt-in needed. Per-call file budget
   for GLM goes from ~3.5K to ~268K tokens.*

3. **The cross-model adjudication discipline** — the rule that GLM's output is a *proposal, never
   truth*, until verified claim-by-claim against ground truth (`file:line` / source / trace) and
   tagged **REAL / SMELL / FALSE-POSITIVE / HALLUCINATION**, plus the division of labor (Claude
   gathers ground truth and has the tools; GLM reasons over what it's given; Claude adjudicates). This
   methodology — not any single line of code — is what turns a generic second-model bridge into
   something safe to rely on.

4. **The skills as written** — `skills/interceptor/SKILL.md` and `skills/debate/SKILL.md`, built
   on the upstream bones credited above, but the actual phases, rubric, guards, evidence gate,
   round-cap and adjudication wiring as they stand here are this project's. `skills/spend/SKILL.md`
   is original.

5. **The documentation** — `README.md`, `CLAUDE.md`, this `CREDITS.md`, and the *brief* behind
   `cross_model_collab.html` (the visual map: Claude wrote & verified the factual content, GLM-5.2 did the
   visual design — a collaboration artifact, labeled as such).

6. **The OpenRouter reasoning fix** — a minimal, SHA-pinned fork of PAL
   ([`sergiobe31/pal-mcp-server`](https://github.com/sergiobe31/pal-mcp-server), branch
   `openrouter-reasoning`) whose patch maps PAL's per-call `thinking_mode` onto OpenRouter's
   `reasoning` request field and surfaces the returned trace — so GLM-5.2 actually reasons (xhigh by
   default). Gated on `supports_extended_thinking` + the OpenRouter provider: only the models the
   shipped registry flags reason (list in the README, *Reasoning*) and the fork is
   byte-identical to upstream for every non-flagged model. Diagnosed against upstream source, verified
   live, and reported back
   to upstream ([issue #462](https://github.com/BeehiveInnovations/pal-mcp-server/issues/462)). Original
   work (Sergio + Claude); the fork preserves upstream's license.

7. **The pre-send guard** — `scripts/pal_guarded_server.py` and the scripts around it: secret and
   forbidden-file checks, per-call ceilings, signed versions, send ledger and spending log. The secret
   rules themselves are mostly **[gitleaks](https://github.com/gitleaks/gitleaks)**' (MIT, not mine):
   the guard downloads its official binary, verifies it and runs it; a few extra rules are ours.

---

## Honest scale check

It would be wrong to read this repo as "I built a second-model collaboration engine." The heavy
lifting of *actually talking to a second model* belongs to **pal-mcp-server**, and the two skills grew
from other people's skeletons and designs. My contribution is the **integration, the 1M-context fix,
the OpenRouter reasoning fix, the pre-send guard, the adjudication discipline, and the documentation** — the layer that
turns a generic MCP bridge into a disciplined, installable Claude + GLM workflow where the second
model is verified rather than trusted. That layer is real and is mine (with Claude); the engine
underneath is theirs. Credit to all of the above.

---

## Licenses at a glance

| Project | Role here | License | Obligation when you share this repo |
|---|---|---|---|
| **This toolkit** | the plugin + config + skills + docs | **MIT** (see [LICENSE](LICENSE)) | keep the MIT notice |
| `pal-mcp-server` | the second-model engine (run via `uvx` from a minimal fork) | **Apache 2.0** | not redistributed here — the fork carries its license |
| `gitleaks` | secret detection in the guard (downloaded at first use) | **MIT** | not redistributed here — see its repo |
| `affaan-m/ECC` | `/interceptor` skeleton | **MIT** | preserve ECC's copyright/permission notice on substantial reuse |
| `prompt-optimizer` | "modify-don't-execute" pattern | copyleft | none — pattern only, no code copied |
| `llm-argumentation-protocol` | `/debate` loop design | **none stated** (all rights reserved) | don't copy its code; ideas/design only were reused |

The MIT `LICENSE` covers **only this project's own original parts** (the plugin packaging, the
1M-context config, the guard, the cross-model adjudication discipline, the skills as written, and the docs).
It does **not** relicense the third-party work above — each upstream keeps its own terms.

If you build on this toolkit, keep this file and the `LICENSE` intact, and respect each upstream
project's own terms.
