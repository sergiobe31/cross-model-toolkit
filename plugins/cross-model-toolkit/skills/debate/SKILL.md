---
name: debate
description: >-
  Pressure-test a decision or claim by pitting your own position against a second model
  from a different training distribution (GLM-5.2 via the PAL MCP), with evidence gates and
  claim-by-claim adjudication, then synthesize a verdict stronger than either side.
  Advisory — it informs a decision, it NEVER executes the work.
  TRIGGER only when the user explicitly wants a decision/claim stress-tested: they run
  `/debate`, or say "debate", "red-team / stress-test / devil's advocate / second opinion /
  poke holes in <decision or claim>", "should I X or Y?". 
  DO NOT TRIGGER for simple factual questions, for short asks, or when the user wants the task
  done (not argued). When unsure, ask before activating.
metadata:
  type: meta
  author: Sergio + Claude
  version: "1.3.0"
---

# Debate — adversarial chamber (Claude ↔ second model)

Take a decision or contestable claim and run a short adversarial loop: you form a position, a
second model (different training distribution) attacks it under an evidence gate, you adjudicate
every point against ground truth, and you synthesize a verdict. Portable engine — works in any
project. The value is that a second vendor's model catches what self-review misses, *and* that
nothing it says is accepted until verified.

## Advisory only — never execute

Your deliverable is a **verdict on the decision/claim**, not the work it concerns. Do not
implement, write code, or perform the task being debated. The debate informs the user's decision;
the user (or a later normal request) acts on it.

## When to use / not use

- **Use:** architecture/library choices, "is this design sound?", "is this finding real?",
  go/no-go calls, any decision where being wrong is expensive and a second perspective helps.
- **Don't use:** simple factual lookups, tasks the user wants executed, or trivial choices with
  an obvious default. A one-line question rarely needs a debate.

## Division of labor & call conventions

Shared mechanics live in **`references/pal-call-conventions.md`** (at the plugin root): you gather
ground truth, the second model — which has no file/web access of its own — reasons over what you
hand it, and you adjudicate. The standard call (`mcp__pal__chat`, session model or default
`z-ai/glm-5.2`, `thinking_mode: high`, `continuation_id`, `absolute_file_paths`) and the canonical
evidence gate are defined there; this skill only adds the adversarial framing.

## The loop

### Phase 0 — Capture context
Read what's relevant in the cwd (`CLAUDE.md`/`AGENTS.md`, files the user named, a memory index)
and gather cheap evidence (grep, a quick web check) so the debate is grounded, not vibes.

**Build the dossier with the checklist** in `references/pal-call-conventions.md` (*Building the
dossier*): target · dependencies · callers · tests · runtime inputs · contract — plus a *Not
included* list. The adversary can only find what you send, so this is where the review's quality
is decided. If it doesn't fit one call: trim → bigger-window model → partition by coupling (same
section).

### Phase 1 — Your position
State a clear position: steelman BOTH sides briefly, then give your recommendation with the
reasoning and your assumptions. This is what the adversary will attack — make it concrete, not
hedged.

**Entry contract (headless-ready):** the position MUST open with two explicit fields —
- **Hypothesis**: a *falsifiable* prediction ("adopting X prevents Y, measurable by Z"). A
  hypothesis like "adopt X" is explicit but not falsifiable — it degrades the field to formality.
- **Objective**: the measurable outcome that closes the debate.

**Enumerate attack axes** at the end of the position. The fixed core applies to every debate —
statistical validity of supporting claims · spec/internal consistency · cost and overhead for a
single user · failure modes of the proposed mechanism itself · order of execution and undeclared
dependencies — and it is a **floor, not a ceiling**. Add an axis beyond the core only when this
debate reveals a class of finding the core does not cover, and record the addition (axis + date)
in the deliberation so the core can absorb it.

### Phase 2 — Adversary round (the second model)
**Which PAL are you calling?** The plugin's own server
(`mcp__plugin_cross-model-toolkit_pal__chat`) and projects whose `.mcp.json` launches
`pal_guarded_server` run the **guard**: it audits every send in-process, so call `chat` directly
and follow *Guarded PAL* below. Only a PAL without the guard needs the CLI check:

**CLI pre-send check (PAL without the guard; hard-fail):** before ANY PAL call that includes files or pasted content,
export the composed prompt to a temp file and run
`python3 <plugin-root>/scripts/pal_pre_send_check.py --payload <files...> --prompt-file <prompt.txt> --model <slug> [--max-tokens N] [--max-usd X]`
Exit 1 = **abort pre-send** — blacklisted filename, secret-pattern hit, pre-committed budget
exceeded, or (in ledger mode, below) an uncovered `--mcp-path` or ledger write failure. This
scans the exact bytes that would leave; it is a script, not a mental grep, because in headless
nobody verifies a mental grep ran.

**Ledger mode — mandatory in Guardrail context:** when this debate runs inside the Guardrail
workflow (project `AGENTS.md`), the call ALWAYS carries `--ledger`, `--plan-manifest
<manifest.json>`, and one `--mcp-path <path>` per path that goes into `absolute_file_paths` of
the PAL call. `--stdin` is forbidden in ledger mode — the prompt always goes via `--prompt-file`.
Each run appends one JSONL record to `<plugin-root>/state/pal_send_ledger.jsonl` (prompt copies
in `<plugin-root>/state/prompts/`): it carries the run_id (printed as `[pal-pre-send] run-id: …`),
sha256 of prompt and payloads, the mcp_paths, and `exclusions` derived by diffing the payloads
against the manifest. In Guardrail the manifest is created in planning, BEFORE the first review
round:
`python3 <plugin-root>/scripts/pal_plan_manifest.py --file <plan.md> [--file ...] --out <manifest.json>`
— keep its `aggregate` line with the plan. In ad-hoc debates outside the Guardrail, `--ledger`
is opt-in. Full contract: `references/pal-call-conventions.md`.

**Guarded PAL.** No CLI step. What changes for you:
- **"Round with files ⇒ fresh thread" is MANDATORY** — never pass `absolute_file_paths` on a
  `continuation_id` round (fork bug: duplicated turn + nested history, and file loss occurred with
  larger payloads; inline the files in the prompt with sha256 if the thread must be kept, watching
  the 60k prompt limit).
- **A rejected send says why and what to do** (secret, forbidden file, ceiling, no known price,
  manifest). Fix the cause; never rephrase to get around it. If a ceiling stops the call, tell the
  user the estimate and let them decide: ceilings are theirs to change (`/plugin`).
- **Signed file list (STRICT).** Off in the plugin, on in projects that set `PAL_GUARD_STRICT=1`
  (e.g. rule_extraction). When on, the prompt opens with `[guard-session: <slug>]` ALONE on its
  FIRST line (slug = debate/plan name) and the manifest is created in planning with
  `pal_plan_manifest.py --file <plan.md> --slug <slug>`. If the guard cannot find it, its reject
  message carries the exact command, state folder included.
- **Trace.** The guard ledgerizes `guard:true` with `payloads`=delta + `history_files`, and records
  the response hash, real cost and duration in `pal_guard_responses.jsonl`;
  `pal_guard_verify.py --run-id <id> --response-json <raw>` closes the deliberation↔sidecar loop —
  in Guardrail context record the run_id in the deliberation header. Keep the CLI contract
  (`--ledger --plan-manifest --mcp-path`) for deployments WITHOUT the guard. Full contract:
  `references/pal-call-conventions.md` (section "Guard server").

Hand your position + the context to the second model via the standard call (see
`references/pal-call-conventions.md`), framed to **attack**: find missing constraints, errors,
omissions, failure modes; steelman the opposite; flag what it lacks context on. Apply the canonical
**evidence gate** from that file — claims that are bare assertion get discounted. Reuse the
`continuation_id` across rounds so the adversary keeps full context.

**Adversary output contract:** every finding numbered `[H1..Hn]` with (a) proposed severity
(blocking/high/medium/low), (b) concrete failure mechanism ("if X then Y"), (c) evidence
(file:line / §dossier / reproducible reasoning), (d) one-line prescription — closed by two
paragraphs, "what the plan has right" and "what you cannot evaluate from your position", and by
**context requests** `[C1..Cn]` (at most 5): a concrete file / symbol / section + the finding it
would settle.
**Non-conformance:** if the output lacks the structure or citations, retry ONCE restating the
contract verbatim; if it fails again, mark the round NON-ADJUDICABLE and move it to the pending
appendix (do not silently accept an unstructured attack).

### Phase 3 — Adjudicate (never pass raw)
Apply the shared **Adjudication Protocol** (`references/adjudication-protocol.md`, at the plugin root)
to every adversary point: tag each **REAL** / **SMELL** / **FALSE-POSITIVE** / **HALLUCINATION**
against ground truth, verify line numbers and claims yourself, and report the tally honestly
(hallucinations included). Verification cuts both ways — it rescues a real point you'd have dismissed
and kills a plausible one.

Then handle each context request (*Context requests* in the conventions): check it exists, verify
it yourself first, grant or deny with a reason. A finding hanging on an unserved request stays
SMELL.

### Phase 4 — Refine (optional, capped)
If the adjudication changed your position — or granted context requests could change a blocking
finding — refine it and run ONE more adversary round. **Cap the total at 3 rounds** (partition
passes over the same material count as one; a round served only for context requests counts).
Debate amplifies shared bias after the first round (arXiv 2505.19477); the cross-vendor pairing (Claude + GLM share little training) mitigates this
but doesn't remove it — so stop early and flag if the two models start agreeing for agreement's
sake (convergence can be groupthink, not truth).

### Phase 5 — Synthesis
Deliver a **tri-valued verdict**: `APROBADO` / `APROBADO-CON-CONDICIONES` / `RECHAZADO`.
- A **REAL blocking finding the adversary does not withdraw when the cap is reached forces
  `RECHAZADO`** — never APROBADO-CON-CONDICIONES with a blocker parked in the appendix.
- Residual non-blocking disagreements go to an appendix marked
  `PENDIENTE-ADJUDICACIÓN-SERGIO` — async escalation, not an interruption; each appendix item
  carries claim, evidence, the adjudicator's tentative position, and the specific decision the
  user must make.
- **Scope of bindingness:** inside the Guardrail workflow (project `AGENTS.md`, step 2) the
  verdict is a **gate** — RECHAZADO means the task is not defined, binding until the user
  overrides (the appendix states the override path). Outside it, advisory — the verdict informs
  the user's decision.

Deliver a verdict that is stronger than either opening position: what survived, what each side
**conceded**, the decisive evidence, and the open dissents. Make the recommendation explicit.
For decisions better served by a multi-model vote than a single adversary, consider
`mcp__pal__consensus` as the synthesis engine (see `references/pal-call-conventions.md`) — its
output is adjudicated like any other. The guard (the plugin's own server included) blocks it: ask
each model with `chat`.

## Guards
- Advisory-only (informs, doesn't execute).
- Evidence gate (mechanism/file:line/source or discounted).
- Round cap 2–3 (bias amplification).
- Adjudication discipline (the second model's output is never accepted unverified).
- Flag model convergence as a possible artifact, not proof.
- **Cross-vendor check:** the value rests on a *different-vendor* second model (GLM by default). If the
  configured/chosen model is the **same vendor** as you (e.g. an `anthropic/*` model via OpenRouter),
  say so up front — the different-distribution benefit is largely lost and it degrades toward a
  self-adversarial pass. Prefer a non-Anthropic model for a real debate.
- If PAL is unavailable, run a **self-adversarial** pass (you argue the opposite side as hard as
  you can) and say explicitly that no second model was used.
- **User-copy preflight:** if this skill is read from a copy under `~/.kimi-code/skills/`, verify
  it is a symlink resolving into the canonical plugin repo (`readlink -f ~/.kimi-code/skills/debate`
  must land inside it). A dangling link or a plain-file copy means the rules may be stale — say so
  and re-deploy before debating.

## Output (present in this structure)
1. **Position** — recommendation + hypothesis (falsifiable) + objective (measurable) + enumerated
   attack axes.
2. **Adversary's strongest points — adjudicated** — each tagged REAL/SMELL/FP/HALLUCINATION with
   the verification.
3. **Verdict** — tri-valued; what each side conceded, decisive evidence, open dissents; appendix
   `PENDIENTE-ADJUDICACIÓN-SERGIO` if residual disagreements remain.
4. **What this debate does NOT evaluate** — required categories: (a) implementability in the
   current repo, (b) interaction with existing skills/workflows, (c) accuracy of any cost
   estimate, (d) items that require human judgment, (e) the dossier boundary — the *Not included*
   list, context requests denied or unserved, and cross-partition interactions if it was
   partitioned.
5. **Footer** — `> Want another round, a different framing, or a normal request to act on this?`

Respond in the user's language.

## Persist the deliberation (mandatory in Guardrail context)
In **Guardrail context** (project `AGENTS.md` workflow) persisting is not optional: write the
debate to `.kimi-code/deliberations/<slug>.md` with:
- a header carrying the pre-send **run_id** (from the ledger output) + the sha256 of the payload
  sent;
- the **verbatim raw transcript of EVERY adversary round** — with that round's `continuation_id`,
  timestamp, and the sha256 of that round's raw output — recorded BEFORE the adjudication;
- the dossier sent (files + *Not included* list) and every context request with its grant/deny
  decision;
- the adjudication, citing the round id of each finding.

Outside the Guardrail context, persisting stays optional — same format recommended. Useful for
auditability and for resuming a decision later. (The old `.claude/deliberations/` path is retired;
if you find a deliberation there, move it to `.kimi-code/deliberations/`.)

## Provenance (design notes)
Loop structure adapts the evidence-gate / decision-framing / deliberation-persistence ideas from
`Alex-R-A/llm-argumentation-protocol` (skills-based cross-vendor debate). The claim-by-claim
adjudication is the project's own cross-model discipline (memory `feedback_cross_model_adjudication`).
Round-cap rationale: arXiv 2505.19477 (debate amplifies bias after round 1). Runs over the PAL MCP
(`mcp__pal__*`), the same second-model channel as the `interceptor` skill.
