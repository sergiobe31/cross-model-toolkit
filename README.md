# cross-model-toolkit

> **Renamed 2026-09-02** — this repo was `claude-glm-toolkit`. The old name misdescribed it twice:
> it is not GLM-only (any OpenRouter model works) and not Claude-only (the same engine runs under
> Kimi Code — see [docs/kimi-code-variant.md](docs/kimi-code-variant.md)). GitHub redirects the old
> URL, so existing clones and marketplace entries keep working.

A **Claude Code plugin** that gives your agent a *second model* — **any OpenRouter model** (GLM-5.2
by default) — plus three skills, so it can collaborate with a model from a **different training
distribution**. The second model catches what self-review misses; the discipline below keeps it
honest.

> **Official source, free.** This plugin's only official home is
> [github.com/sergiobe31/cross-model-toolkit](https://github.com/sergiobe31/cross-model-toolkit),
> where it is free and maintained. I don't sell it or list it on any paid skills store — if you paid
> for a copy, you were charged for free software; get the current version here.

> **This README is documentation for humans** (and for any agent you explicitly point at it).
> Claude does **not** read it at startup. What Claude auto-loads when the plugin is enabled is the
> **skills** (their `SKILL.md`) and the **`.mcp.json`** (which starts the PAL server). This file
> exists to record *what this is* and *how to run/verify it*.

---

## What it gives you (the tools — no more, no less)

**1. A second model via the bundled "PAL" MCP server** (any OpenRouter model; GLM-5.2 by default). Exposed as tools named
`mcp__plugin_cross-model-toolkit_pal__*`:

| Tool | What it does | Sends anything out? |
|---|---|---|
| `chat` | free-form second opinion, with files if you want | **yes** — the only one, and every send is checked first |
| `challenge` | returns your claim wrapped in critical-thinking instructions, for Claude itself | no |
| `planner`, `tracer`, `docgen` | step-by-step scaffolds for Claude itself | no |
| `listmodels`, `apilookup`, `version` | utilities | no |

PAL has ten more tools (`consensus`, `codereview`, `thinkdeep`, `precommit`, `secaudit`, `testgen`,
`refactor`, `debug`, `analyze`, `clink`). They are **removed on purpose**: they would send your code
without passing the check, and `clink` also starts other agents with permission to edit files. Ask
through `chat` instead.

**2. Three skills** (namespaced under the plugin):

- **`/cross-model-toolkit:interceptor <idea>`** — turns a rough idea into a complete, ready-to-paste
  prompt: captures project context, diagnoses gaps, optionally has the second model draft/red-team
  the prompt, returns it for review. Advisory — it never executes the task.
- **`/cross-model-toolkit:debate <decision>`** — Claude forms a position, the second model attacks
  it under an *evidence gate*, Claude adjudicates claim-by-claim, then synthesizes a tri-valued
  verdict (`APROBADO` / `APROBADO-CON-CONDICIONES` / `RECHAZADO`), capped at 3 rounds (debate
  amplifies shared bias after round 1).
- **`/cross-model-toolkit:spend`** — what the second model has really cost: USD, tokens and time, per
  model.

**3. A guard in front of every send.** Before `chat` transmits anything, the guard:

- **looks for secrets** in the prompt and the attached files, with a pinned
  [gitleaks](https://github.com/gitleaks/gitleaks) plus a few rules of our own, and refuses files that
  should never leave (`.env`, keys, credentials…);
- **applies your ceilings** — $1 per call by default; see *What it costs*;
- **writes it down**: what went out, what it cost and how long it took.

If any check fails, or cannot be completed, nothing is sent. The log stays on your machine, in
`~/.claude/plugins/data/cross-model-toolkit-sergio-tools/`. It survives updates, and Claude Code
deletes it if you uninstall the plugin. **It includes a copy of every prompt, rejected ones too**
(`prompts/`), so treat that folder as private. What the guard does not inspect: images, and short
human passwords written in prose.

---

## How the cross-model interaction actually works (the mechanism)

1. The plugin bundles an **MCP server** ("PAL", run via `uvx`) that connects to **OpenRouter**
   (GLM-5.2 by default; **any** OpenRouter model works — see *Choosing the second model*) and exposes
   it as the tools above. PAL is other people's work; it runs from a **minimal fork**
   (`sergiobe31/pal-mcp-server`, pinned by SHA) whose only functional change is a patch enabling
   OpenRouter reasoning — see *Reasoning* below and **[CREDITS.md](CREDITS.md)**. When the plugin is
   enabled, Claude Code starts the guard, which runs PAL inside it and checks its sends, and the tools
   become callable by the main agent.
2. **Division of labor:** the **main agent orchestrates and gathers ground truth** — it has file,
   web, and repo access. **The second model reasons/critiques over what the main agent passes it**
   (in the prompt, or as attached file paths). It has **no web/file browsing of its own**.
3. **The discipline (non-negotiable):** the second model's output is a *proposal*, never truth,
   until the main agent **verifies it claim-by-claim** against ground truth (`file:line` / source /
   trace) and tags each as **REAL / SMELL / FALSE-POSITIVE / HALLUCINATION**. This is what turns a
   second model from a liability into an asset.
4. The `interceptor` and `debate` **skills are pre-built choreographies** of this loop — interceptor for prompt
   drafting/red-teaming, debate for an adversarial decision check.

So "interaction between models" = the main agent calling the PAL tools, then **adjudicating** the
result. Never a blind hand-off.

### Reasoning

Flagged models run with **OpenRouter reasoning enabled** — the fork maps PAL's per-call
`thinking_mode` (minimal/low/medium/high/max) onto OpenRouter's `reasoning` effort, and prepends the
model's `<reasoning>` trace to its answer. The skills call the second model at **xhigh**
(`thinking_mode: max`) by default and dial down for trivial tasks.

It's **generalizable but opt-in per model**: only models with `supports_extended_thinking: true` in
`config/pal_openrouter_models.json` get reasoning. By default **13 models** are flagged —
`z-ai/glm-5.2`, `z-ai/glm-5.3`, `z-ai/glm-5.3-flash`, `deepseek/deepseek-v4-pro`,
`deepseek/deepseek-v4.1-flash`, `deepseek/deepseek-v4.1-flash-1017`, `deepseek/deepseek-v4.1-flash-1214`, `moonshotai/kimi-k3`,
`minimax/minimax-m3`, `tencent/hy3`, `openai/gpt-5.6-sol-pro`, `xiaomi/mimo-v2.6-flash` and
`qwen/qwen3.8-flash` — every other model is byte-identical to upstream
PAL. To change which models reason, see *Registry maintenance* in the notes.

---

## Install / start

> **Bring your own key.** This plugin ships *no* API key. Each user supplies their **own** OpenRouter
> key at install time; it's stored in *their* system keychain, never in the repo. So sharing this repo
> never exposes anyone's key. Who built what is spelled out in **[CREDITS.md](CREDITS.md)**.

**You need:** macOS or Linux (on Windows, use WSL), [`uv`](https://docs.astral.sh/uv/) (it provides
`uvx`, which runs the server), `python3`, and an **OpenRouter account** with a little credit.

**1. Download the server once.** The first download can take a minute, longer than Claude Code may
wait for a server to start:
```
uvx --from git+https://github.com/sergiobe31/pal-mcp-server.git@e4ffd3609b56882510ccdca27883eea15d85b68a python -c "print('PAL ready')"
```

**2. Install the plugin**, from a terminal:
```
claude plugin marketplace add https://github.com/sergiobe31/cross-model-toolkit
claude plugin install cross-model-toolkit@sergio-tools --config openrouter_api_key=YOUR_KEY
```
The key lands in your system **keychain**, never in the repo. To keep it out of your shell history,
leave `--config …` out and enter it inside Claude Code with
`/plugin configure cross-model-toolkit@sergio-tools`.

**3. Restart Claude Code.** There is nothing to sign or switch on: the guard is active from the first
start, and it installs its secret scanner (verified by checksum) on your first send.

> Maintainer / local dev: `marketplace add` also accepts a local path, e.g.
> `/plugin marketplace add /path/to/cross-model-toolkit`.

**Not on Claude Code?** The same engine runs under **Kimi Code CLI** (and any MCP-capable agent)
via a small bootstrapper script — same pinned fork, same registry, key from `.env`, skills at user
scope. See **[docs/kimi-code-variant.md](docs/kimi-code-variant.md)**.

## Verify it's live

In a terminal, inside a folder you have already opened with Claude Code:
```
claude mcp list        → plugin:cross-model-toolkit:pal … pal_guarded_server.py - ✔ Connected
```
`pal_guarded_server.py` in that line means the guard is on. Then, inside Claude Code, make a first
send (it costs a fraction of a cent) and look at what it cost:
```
Ask z-ai/glm-5.3-flash through PAL to reply "ok"
/cross-model-toolkit:spend
```
**Not connected?** Repeat step 1 of the install, then restart. If it still fails, `claude --debug`
shows the guard's own message (lines starting with `[pal-guard]`).

## What it costs

You pay OpenRouter for each call, at the price of the model you choose.

- **What you have spent:** `/cross-model-toolkit:spend` (or ask "how much has the second model cost
  this month?"). It adds up what OpenRouter reported charging for each answer, not an estimate. Calls
  that failed without an answer are listed apart, because their cost is unknown.
- **Ceiling per call:** **$1 by default**. Change it with
  `/plugin configure cross-model-toolkit@sergio-tools`, or at install time with
  `--config max_usd_per_call=0.25`. There is also `max_tokens_per_call`, off by default. `0` means no
  ceiling.
- **How the ceiling is checked:** OpenRouter spreads calls among providers with different prices, and
  nobody knows beforehand how long an answer will be. So the guard assumes the worst: the dearest
  provider for that model, and an answer twice as long as the prompt. Most calls end up costing far
  less, and a big one may be refused although it would have fitted; raise the ceiling if so.
- **Where it can fall short:** token counts are approximate. The guard also asks the model to stop at
  what the ceiling allows, but a few models (`openai/gpt-5.6-sol-pro`, `gpt-5.2-pro`, the `o3`/`o4`
  family) do not take that limit, so one long answer from them can cost more than your ceiling.
- **It is per call, not per month.** For a hard monthly limit, set a credit limit on your key at
  openrouter.ai.
- Models without a fixed price (routers such as `openrouter/auto`) are refused while there is a money
  ceiling.

## Use it day-to-day
- Stress-test a decision → `/cross-model-toolkit:debate <the decision>`
- Polish a rough idea into a prompt → `/cross-model-toolkit:interceptor <the idea>`
- Or just ask: *"get GLM's second opinion on X"* / *"have **gpt-5** red-team Y"* — the agent calls
  the PAL tools, with the model you name, and adjudicates the answer.

---

## Choosing the second model

This toolkit is **not locked to GLM** — PAL runs with `DEFAULT_MODEL=auto`, which means *you name the
model per call* and **any OpenRouter model works**:

- **Name it in the request:** *"get **openai/gpt-5**'s opinion on X"*, *"have
  **deepseek/deepseek-v4-pro** red-team Y"*. The skills default to `z-ai/glm-5.2` if you don't name one.
- **Why it just works:** PAL's bundled registry already knows many common models (`openai/gpt-5`,
  `anthropic/claude-*`, `deepseek/*`, …) with their real context windows. A model PAL doesn't know **still works** — it just uses a generic ~32K window
  (verified: `providers/openrouter.py:_lookup_capabilities`).
- **Cost:** any model is allowed, including expensive ones; the ceiling per call is what protects you
  (see *What it costs*). To allow only some models, set `OPENROUTER_ALLOWED_MODELS=your/model` in the
  environment Claude Code starts from.
- **GLM at 1M + reasoning (default):** `config/pal_openrouter_models.json` is a **superset** registry
  wired by default (`OPENROUTER_MODELS_CONFIG_PATH`), so GLM-5.2 runs at its full **1M** window while
  every other model keeps its correct one. Reasoning is on for the flagged models (see *Reasoning*).
- **`/debate` caveat:** its value comes from a *different-vendor* model. Point it at a model from the
  same vendor as your main agent and it becomes self-adversarial — the different-distribution
  benefit is largely lost.

---

## Structure
```
cross-model-toolkit/
├── README.md                                  # this file (humans)
├── CHANGELOG.md                               # version history (reconstructed from git)
├── CREDITS.md                                 # who built what — borrowed vs original
├── LICENSE                                    # MIT (covers the original parts; see CREDITS.md)
├── CLAUDE.md                                  # what Claude auto-loads here (incl. cross_model_collab.html upkeep rule)
├── cross_model_collab.html                    # visual map of the collaboration (offline; see CLAUDE.md)
├── docs/kimi-code-variant.md                  # running the same engine under Kimi Code CLI (bootstrapper + user-scope skills)
├── .claude-plugin/marketplace.json            # the marketplace catalog ("sergio-tools")
└── plugins/cross-model-toolkit/               # the self-contained plugin
    ├── .claude-plugin/plugin.json             # manifest + userConfig (openrouter_api_key, sensitive)
    ├── .mcp.json                              # starts the guard inside the pinned PAL fork; settings come from userConfig
    ├── references/adjudication-protocol.md    # the verify-don't-trust protocol the skills share
    ├── references/pal-call-conventions.md     # shared PAL mechanics: division of labor, standard call, guard, evidence gate
    ├── skills/{interceptor,debate,spend}/SKILL.md
    ├── scripts/pal_guarded_server.py          # the guard: audits each chat call, applies ceilings, records cost and time
    ├── scripts/pal_pre_send_check.py          # the checks themselves (also a CLI, for a PAL without the guard)
    ├── scripts/pal_secret_scan.py             # gitleaks 8.30.1, pinned by sha256: --install / --check, fail-closed
    ├── scripts/pal_prices.py                  # dearest rate OpenRouter could apply to a model, cached for a day
    ├── scripts/pal_spend.py                   # what was really charged, per model
    ├── scripts/pal_guard_pins.py              # signs the versions the guard accepts (--update local, --release maintainer)
    ├── scripts/pal_plan_manifest.py           # signed file list for strict projects
    ├── scripts/pal_guard_verify.py            # checks a saved answer against the log
    ├── scripts/build_registry.py              # registry builder: upstream base @ pinned SHA + overlay (--check for CI, --diff for external copies)
    ├── config/pal_guard_pins.json             # the signature shipped with each release
    ├── config/pal_gitleaks.toml               # secret rules: all of gitleaks' + OpenRouter/OpenAI formats + one exception
    ├── config/pal_registry_overlay.json       # the only hand-edited registry file (added models + flag overrides)
    ├── config/pal_price_table.json            # dated prices: CLI source, and the guard's offline fallback
    └── config/pal_openrouter_models.json      # GENERATED registry (upstream's 27 + the overlay, incl. GLM @ 1M); wired by default
```

## How it's built (record of decisions)
- Packaged as a **native Claude Code plugin**, not a hand-rolled repo + symlinks + install script.
  This was decided via a `/debate` session cross-checked against the official Claude Code docs: a
  plugin bundles skills + the MCP server + config as **one versioned, installable unit**, the MCP
  **auto-registers** on install, and the secret is handled natively.
- **Secret:** the OpenRouter key is a `userConfig` field with `"sensitive": true` → stored in the
  keychain, referenced in `.mcp.json` as `${user_config.openrouter_api_key}`. Never committed.
- **Model choice:** PAL runs with `DEFAULT_MODEL=auto` and **no** `OPENROUTER_ALLOWED_MODELS`, so the
  caller names the model per call and **any** OpenRouter model works. This was decided via a GLM
  consult adjudicated against PAL's own source (the engine, not memory) — see *Choosing the second
  model*.
- **Config:** `config/pal_openrouter_models.json` is a **generated superset** registry — built by
  `scripts/build_registry.py` from PAL's 27 bundled models (fetched at the SHA pinned in `.mcp.json`)
  plus the curated overlay `config/pal_registry_overlay.json` (13 added entries, the ones listed in
  *Reasoning*; plus intentional `supports_extended_thinking:false` overrides on 11 base models upstream ships as true). Wired by
  default via `OPENROUTER_MODELS_CONFIG_PATH`, so GLM gets 1M while every other model keeps its
  correct window.
- **Reasoning:** PAL is pinned by SHA to a minimal fork (`sergiobe31/pal-mcp-server`) that maps
  `thinking_mode` onto OpenRouter's `reasoning` field. Only models flagged `supports_extended_thinking`
  reason (the list is in *Reasoning*); everything else is byte-identical to upstream. See CREDITS /
  issue #462.
- **The guard ships inside the plugin (v2.0.0).** It used to run only in the maintainer's own projects,
  through a launcher with absolute paths. State goes to the plugin's data folder so it survives
  updates, and each release carries its own signature so nobody has to sign anything to start.
- **The signed file list is off by default.** With it on, a call with files is refused until a list of
  them has been signed, which breaks a newcomer's first attempt. Set `PAL_GUARD_STRICT=1` in your
  environment to require it.

## Credits & license

This toolkit is built on other people's work, and it matters to be clear about which parts.
**Full, honest breakdown in [CREDITS.md](CREDITS.md).** The short version:

**Already built by others (not original here):**
- `BeehiveInnovations/pal-mcp-server` (Apache 2.0) — the entire second-model **engine** (all the `pal`
  tools). *This is the biggest piece, and it isn't mine.* It runs via `uvx` from a **minimal fork** of
  mine: their code plus one patch (the reasoning fix below) and a version cap on one dependency.
- `gitleaks/gitleaks` (MIT) — the secret detection inside the guard, run as its official binary.
- `affaan-m/ECC` (MIT) — the `/interceptor` **skeleton** + SKILL conventions.
- `linshenkx/prompt-optimizer` (copyleft) — the "modify-don't-execute" guard, *as a pattern* (no code copied).
- `Alex-R-A/llm-argumentation-protocol` (no license) — `/debate`'s loop **design**, *as inspiration* (no code copied).

**Original to this project (Sergio, with Claude):**
- The **packaging** as a native Claude Code plugin (marketplace + manifest + keychain-backed key + MCP wiring).
- The GLM-5.2 **1M-context fix** (`config/pal_openrouter_models.json`, a superset registry) — diagnosed and declared so PAL stops falling back to 32K; **wired by default**.
- The **OpenRouter reasoning fix** — the patch in that fork: it maps `thinking_mode` onto OpenRouter's `reasoning` field (flagged models reason at xhigh by default); see CREDITS / issue #462.
- The **guard** — the checks, ceilings, signatures and spending log around each send.
- The **claim-by-claim adjudication discipline** (REAL / SMELL / FALSE-POSITIVE / HALLUCINATION) that makes the second model safe to rely on.
- The **skills as written** and all the **docs** (README, CLAUDE.md, the `cross_model_collab.html` brief).

Licensed **MIT** — see [LICENSE](LICENSE). MIT lets anyone reuse, modify or redistribute this code
(even commercially) **only if the copyright notice and license text are kept**; copies that strip
them are not licensed. The official, free source is
[github.com/sergiobe31/cross-model-toolkit](https://github.com/sergiobe31/cross-model-toolkit).

## Possible extensions (not built)
- **Project-map bootstrapper** — a skill that scans the repo and writes `.claude/interceptor.md` (the
  component map / invariants that `/interceptor` Phase 0 already reads). Deferred on purpose: it mainly
  pays off on large or team repos; for small projects `/interceptor`'s inline Phase-0 scan is enough.
  Modeled on ECC's `brand-voice` producer→schema→consumer pattern if anyone wants to build it.

## Notes / recovery
- Editing a `SKILL.md` takes effect immediately; changes to `.mcp.json` / `plugin.json` need
  `/reload-plugins` or a restart.
- **Registry maintenance** (models, context windows, reasoning flags): `config/pal_openrouter_models.json` is **generated** — never edit it by hand.
  Edit `config/pal_registry_overlay.json` (the only hand-maintained file) and run
  `python3 plugins/cross-model-toolkit/scripts/build_registry.py`; `--check` exits 1 if the committed
  file differs from a fresh build (for CI). Re-run it after any PAL SHA bump in `.mcp.json`. Then sign
  again, or the guard refuses to start: the registry no longer matches the release's signature. With
  the same variables `.mcp.json` sets, run `scripts/pal_guard_pins.py` inside the fork
  (`uvx --from <the fork in .mcp.json> python …`): `--release` if you are publishing a version,
  `--update` for this machine only.
- Reach for the second model for heavy reading, a second training distribution, or red-teaming, not for
  trivial things you can do inline.
- Reasoning calls at `thinking_mode: max` can take minutes — give the PAL server a generous tool
  timeout in your client (the Kimi Code variant uses `toolTimeoutMs: 1200000`; Claude Code's default
  MCP timeout may need raising too if you see timeouts on heavy calls).
- Moonshot rate-limits the shared OpenRouter tier for `kimi-k3` (transient 429s,
  `retry_after` ~20-26s). For heavy/debate use, bring your own Moonshot key at
  openrouter.ai/settings/integrations (BYOK) and the 429s disappear.
- This plugin **replaced an earlier scattered setup** (loose skills + a user-scope PAL server), now
  consolidated into one versioned, installable unit.
