# Changelog

All notable changes to this project are documented here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions are the `version` field of
`plugins/cross-model-toolkit/.claude-plugin/plugin.json`. Dates from git history.

## [2.0.0] — 2026-12-20

The guard now ships with the plugin: whoever installs it gets every send checked, capped and logged.

**Breaking.** The plugin's PAL keeps only `chat` plus the tools that never call a model; `consensus`,
`codereview` and eight more are gone from it, because the guard cannot check them. Windows needs WSL.
Project launchers that already ran the guard keep working unchanged, with the same signature.

### Added
- **`.mcp.json` starts the guard**, with no launcher script and no absolute paths. Log and spending
  data live in `${CLAUDE_PLUGIN_DATA}`, so they survive updates. The signed file list is off here
  (`PAL_GUARD_STRICT=1` turns it on).
- **Signature shipped with each release** (`config/pal_guard_pins.json`, checked in CI): a fresh
  install has nothing to sign. A local signature, if there is one, still wins.
- **The secret scanner installs itself** on the first send.
- **Ceilings per call**: `max_usd_per_call` (default $1) and `max_tokens_per_call` (off).
- **Real cost, tokens and duration** of every send, from what OpenRouter reports, plus the
  `/cross-model-toolkit:spend` skill to read them.
- **Current prices**, asked to OpenRouter at most once a day per model: of 375 guarded sends, 227 had
  no estimate because the committed table did not know their price. The guard takes the **dearest
  provider** that could serve the call, not the list price, which belongs to one of the cheapest: the
  first real send was charged 3.6 times it.

### Fixed
- **Token estimate in the guard** counted attached files twice (1.98x in 333 real sends) and left the
  system prompt out.
- `pal_pre_send_check.py --max-usd` let a send through when the model had no known price; now it blocks.
- `pal_plan_manifest.py --slug` works without `--out`, as the docs already said, and takes `--state`.
- README and CREDITS: PAL does run from a fork (the README said "not forked"), what that fork changes,
  and a single list of reasoning models (the README also said 12 and 7, and CREDITS 5; it is 13).

## [1.7.0] — 2026-12-20

Closes the gaps found in a review of what leaves the machine towards other models.

**After updating:** run `python3 <plugin-root>/scripts/pal_secret_scan.py --install` (without it every
send is blocked) and, where the guard server is used, re-sign the pins and reconnect PAL.

### Security
- **Secret filter backed by gitleaks 8.30.1.** The 10-regex list missed `sk-proj-…`, `AIza…`, `gho_…`,
  `hf_…`, `sk_live_…`, `OPENAI_API_KEY=…` and `"api_key": "…"`. Chosen over extending the list by hand
  (caught 0 of 8 providers nobody had listed, gitleaks 7) and over detect-secrets (17 of 28 invented
  cases, gitleaks plus our two rules 28). The old list stays as a first layer: it catches `sk-` + 32
  hex, which gitleaks does not. Pinned by sha256, checked before every scan, and fail-closed.
- **Findings no longer quote the secret.** They used to copy the offending line into the ledger,
  stdout and the error returned to the agent.
- **A plan edited after its manifest is now blocked** (`changed-since-manifest`), in the CLI and in the
  guard. Only paths used to be compared: one past send did carry a file edited after signing. The
  guard also blocks a declared file whose embedded text is not the file (`embedded-differs`).
- **Under the guard only `chat` can send.** `consensus`, `codereview` and eight more are removed at
  startup, and the funnel refuses any unaudited call. Decision: block rather than audit, since the
  transcripts show no use of them. Native Gemini/DIAL keys are ignored (they bypass the funnel).

### Added
- **Every rejected send records why** (`reason` + `failures` in `pal_guard_responses.jsonl`); 54 of the
  first 70 rejects had left no trace of their cause.
- **CI runs the tests**, including the guard inside the real pinned PAL fork. It only validated JSON
  and the registry before.
- `deepseek/deepseek-v4.1-flash-1214` (2026-12-15; dated snapshot, `deepseek-v4.1-flash-1017` stays): 1M context,
  text+image, reasoning with granular effort (max/high/low/none), all capability flags on; verified against OpenRouter
  `/api/v1/models`. Now **13** models are flagged `supports_extended_thinking`. Guard pins re-signed.

### Changed
- Docs: `challenge` never calls a second model (it was described as a one-shot red-team).
- `config/pal_price_table.json` re-verified against OpenRouter on 2026-12-15 (prices had dropped since 2026-09-17)
  and extended with `deepseek/deepseek-v4.1-flash-1214` and `z-ai/glm-5.3-flash`.

## [1.6.0] — 2026-10-24

### Changed
- **Dossier discipline for review calls** — new *Building the dossier* section in
  `references/pal-call-conventions.md`. The second model can only find problems in what it is
  sent, so the dossier follows a six-item checklist (target · dependencies · callers · tests ·
  runtime inputs · contract) and closes with a declared *Not included* list. When it doesn't fit
  one call: trim → bigger-window model → partition by coupling, each partition on a fresh thread
  with an interface summary of the others and, under the guard, its own manifest
  (`--slug <slug>-pN`, since a manifest file missing from a round is a hard reject).
- **Context requests** — the adversary closes with up to 5 concrete requests `[C1..Cn]` (file /
  symbol / section + the finding it would settle). Claude checks each exists (a nonexistent one is
  a HALLUCINATION), verifies it itself first, then grants or denies with a reason; granted files
  go out in the next round and show as `extra_in_payload` under a plan manifest. A finding hanging
  on an unserved request stays SMELL. This closes the loop on "what you cannot evaluate", which
  used to be a dead end.
- `debate` skill v1.2.0 wires both in: dossier checklist in Phase 0, context requests in the
  adversary contract and the adjudication, round accounting (partition passes = one round; a
  round served only for context requests counts toward the cap of 3), the dossier boundary as
  category (e) of "what this debate does NOT evaluate", and both recorded in the persisted
  deliberation.

## [1.5.1] — 2026-10-24

### Security
- **PAL's `clink` tool disabled** (`DISABLED_TOOLS=clink` in `.mcp.json`). The pinned fork exposed
  it by default (18 tools, docs listed 17): it spawns external agent CLIs with permissive presets
  (`claude --permission-mode acceptEdits`, `codex --dangerously-bypass-approvals-and-sandbox`,
  `gemini --yolo`) and bypasses the pre-send guard, which only wraps `chat`. No skill used it; the
  second model advises and never acts on files. Kimi Code launchers get the same setting (it is a
  pinned value — re-sign the guard pins after changing it).

## [1.5.0] — 2026-10-24

### Added
- **Send ledger** for the pre-send guard (Guardrail iteration 1): `pal_pre_send_check.py --ledger`
  (env `PAL_LEDGER`, default OFF; CLI output bit-identical without it) writes one JSONL entry per
  check with an `ok` / `hard_fail` verdict, a mechanical `--mcp-path` ⊆ payload coverage check,
  and a persisted prompt copy — rotation + append under a side lockfile, fail-closed on write
  errors. Companion `scripts/pal_plan_manifest.py` registers a paths+sha256 plan bundle at
  planning time (order-invariant aggregate; `--slug` writes `state/manifests/<slug>.json`);
  `--plan-manifest` derives exclusions by diff.
- **Guard server** (Guardrail iteration 2, opt-in per project — the plugin's `.mcp.json` still
  starts plain PAL): `scripts/pal_guarded_server.py` runs the SHA-pinned PAL fork in-process and
  audits the *effective* prompt right before `generate_content`, fail-closed. STRICT by default
  (`PAL_GUARD_STRICT=0` opts out): file sends need a slug/manifest, and files + `continuation_id`
  is rejected (`continuation-with-files`) to enforce fresh threads. Post-send sidecar
  `pal_guard_responses.jsonl`, registry + fork-module pins (`scripts/pal_guard_pins.py`), and
  `scripts/pal_guard_verify.py` to check a deliberation transcript against the sidecar by
  canonical hash. `run_check()` is now importable from `pal_pre_send_check.py`.
- 4 models to the registry, all verified against OpenRouter `/api/v1/models` on the date added and
  untested with the plugin at add time: `xiaomi/mimo-v2.6-flash` (1M, $0.14/M in, $0.28/M out),
  `qwen/qwen3.8-flash` (1M, $0.15/$0.47), `z-ai/glm-5.3-flash` (1M, $0.15/$0.50) and
  `deepseek/deepseek-v4.1-flash-1017` (dated snapshot; `deepseek-v4.1-flash` stays). Now **12
  curated entries, all flagged for reasoning**.

### Changed
- `debate` and `interceptor` skills: ledger contract (`--ledger` + `--plan-manifest` +
  `--mcp-path` mandatory in a Guardrail context) and, when the PAL server is the guard, the
  fresh-thread rule + `[guard-session: <slug>]` prompt header. New *Send ledger* and *Guard
  server* sections in `references/pal-call-conventions.md`.

### Fixed
- Findings from two adversarial code reviews by glm-5.3 (R1–R8 on the ledger, H1–H13 on the guard
  server), incl. a lockfile closing a rotation TOCTOU, `missing_from_payload` now a hard fail, and
  two bugs observed in the guard's own first real run (realpath on lost files, history parse
  anchored to its start marker). Suite: 84 passed + 1 opt-in integration test.
- Docs model counts (README, Kimi Code variant): they said 7 curated / 7 flagged; `z-ai/glm-5.3`
  shipped in 1.4.0 without being counted.

## [1.4.0] — 2026-09-17

### Added
- **Pre-send secrets guard** (`scripts/pal_pre_send_check.py` + `config/pal_price_table.json`):
  scans the exact outgoing payload (files + composed prompt) against a filename blacklist and 10
  secret regexes, hard-fails (exit 1) before the send, and prints token/cost estimates (input +
  2x output allowance) from a committed, dated price table — `warn` when the table is >90 days
  old, `skip` per-model when no price is recorded. Optional `--max-tokens` / `--max-usd` enforce
  pre-committed dossier/cost ceilings (the headless substitute for "may I attach this?"). Both
  skills invoke it automatically.
- `deepseek/deepseek-v4.1-flash` to the registry: 1M context, 384K output, multimodal, granular
  reasoning, all capability flags on ($0.30/M in, $1.20/M out). First live use (fresh-eyes gap
  review at thinking max) returned 16 findings with zero citation hallucinations.

### Changed
- **`debate` skill v1.1.0 (hardened):** entry contract requires a *falsifiable* hypothesis + a
  measurable objective; fixed core of attack axes is a floor-not-ceiling with a recorded
  extension rule; adversary output contract ([H1..Hn] with severity / failure mechanism /
  evidence / prescription) with a single retry on non-conformance; verdict is **tri-valued** —
  an unresolved blocking REAL at the round cap forces `RECHAZADO`; residual disagreements go to
  a `PENDIENTE-ADJUDICACIÓN-SERGIO` appendix (async escalation); explicit gate-vs-advisory
  scope; mandatory closing section "what this debate does not evaluate" (4 required categories);
  user-copy preflight.
- `interceptor` skill v1.1.0: pre-send check is mandatory before its PAL call.
- Kimi Code variant deploys user-scope skills as **symlinks** to this repo (they were manual
  copies that silently diverged); drift-check flow kept as fallback.

## [1.3.0] — 2026-09-02

### Changed
- **Renamed the project `claude-glm-toolkit` → `cross-model-toolkit`.** The old name misdescribed
  the toolkit twice: it is not GLM-only (any OpenRouter model works per call) and not Claude-only
  (the same engine runs under Kimi Code CLI). Plugin directory, manifest, marketplace entry, docs
  and `glm_collab.html` → `cross_model_collab.html` renamed accordingly. The GitHub repo rename
  redirects the old URL.

### Added
- `openai/gpt-5.6-sol-pro` to the curated registry overlay: 1.05M context, 128K output, multimodal,
  configurable reasoning (verified against OpenRouter `/api/v1/models` on 2026-08-09). Now **6
  models** flagged `supports_extended_thinking`.
- `docs/kimi-code-variant.md` — how to run the same engine under Kimi Code CLI (bootstrapper
  script, key from `.env`, user-scope skills), including the maintenance rule for keeping both
  setups in sync.
- CI workflow (`.github/workflows/ci.yml`): validates all JSON manifests and runs
  `build_registry.py --check` so a stale generated registry fails the build.
- `build_registry.py --diff PATH` — sync check that compares a fresh build's `models` array against
  an external registry copy (e.g. the Kimi Code variant's), with field-level drift reporting.
- Fork-side smoke tests (`pal-mcp-server@0081c16`, branch `openrouter-reasoning`): 6 mocked unit
  tests for the reasoning patch in the default suite plus a live test runnable via the manual
  `smoke-openrouter-reasoning` workflow. Finding from that work, now fixed: `tencent/hy3:free` left the
  OpenRouter free tier (404 as of 2026-09-02) — the overlay entry was updated to the paid slug
  `tencent/hy3` (262K ctx, 128K output, $0.132/M in, $0.528/M out, re-verified against
  `/api/v1/models` on 2026-09-02).

## [1.2.7] — 2026-07-29

### Added
- Graph-grounding section in the shared references for graphify-mapped codebases.

## [1.2.6] — 2026-07-29

### Changed
- The OpenRouter registry is now a **generated artifact**: `scripts/build_registry.py` builds
  `config/pal_openrouter_models.json` from the upstream bundled registry (at the PAL SHA pinned in
  `.mcp.json`) plus the hand-maintained `config/pal_registry_overlay.json`. `--check` mode for CI.

## [1.2.5] — 2026-07-29

### Changed
- Shared PAL call conventions extracted from the skills into `references/`; documented
  `challenge`/`consensus` usage.

## [1.2.4] — 2026-07-29

### Fixed
- Re-pinned the PAL fork to `e4ffd36` — pins `mcp<2.0.0` (SDK 2.0 removed the low-level
  `Server.list_tools` decorator and broke the server).

## [1.2.0] — 2026-07-11

### Added
- `tencent/hy3:free` (262K, free tier, reasoning) to the registry — later same-day flag fix
  (`json_mode` / `function_calling` had been mis-set from a truncated `supported_parameters`).
- `minimax/minimax-m3` (1M, multimodal, reasoning) — 2026-07-11.
- `moonshotai/kimi-k3` (1M, reasoning-mandatory) — 2026-07-17.
- `deepseek/deepseek-v4-pro` (1M, reasoning) — 2026-07-10; fork re-pinned to include
  `include_reasoning`.

## [1.0.0] — 2026-06-25

### Added
- Initial release: native Claude Code plugin bundling the PAL MCP server (any OpenRouter model,
  GLM-5.2 by default) + `/interceptor` (idea→prompt) + `/debate` (adversarial chamber), with
  keychain-backed `openrouter_api_key` and the claim-by-claim adjudication discipline.
- 2026-06-29: made model-agnostic (`DEFAULT_MODEL=auto`, no allowlist), generic English landing
  page, MIT license + CREDITS for public sharing.
- 2026-06-30: **GLM-5.2 at its full 1M context, wired by default** via the superset registry
  (`OPENROUTER_MODELS_CONFIG_PATH`) — PAL no longer falls back to its generic 32K window.
- 2026-06-30: **OpenRouter reasoning** via a minimal SHA-pinned PAL fork mapping `thinking_mode`
  onto OpenRouter's `reasoning` field (xhigh by default for GLM).
