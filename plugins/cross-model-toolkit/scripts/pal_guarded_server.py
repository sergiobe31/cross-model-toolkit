#!/usr/bin/env python3
"""Guarded PAL MCP server — audits the effective prompt before any send.

The guard imports the pinned PAL fork in-process and swaps ``TOOLS["chat"]``
for ``GuardedChatTool``. Architecture (plan v2, deliberation 2026-09-30):

- Audit point: the provider funnel ``OpenAICompatibleProvider.generate_content``
  — the ONLY path the final effective prompt traverses in all three branches
  of SimpleTool.execute (new conversation with follow-ups, pre-embedded
  continuation, in-tool reconstruction). ``prepare_prompt`` is NOT the funnel.
- The pre-send check runs the SAME core as the CLI (``run_check`` from
  pal_pre_send_check) on bytes already in memory: the captured context-files
  blob (per-file sha parsed from the BEGIN/END FILE blocks — no re-read), the
  original user input, and the exact ``prompt``/``system_prompt`` kwargs about
  to be sent. A non-zero verdict raises ``GuardReject`` (a BaseException, so
  the fork's generic ``except Exception`` catch-all cannot swallow it) BEFORE
  the original provider call: nothing leaves the machine.
- Fail-closed ledger: a ledger write failure (including a >64KB guard entry)
  is itself a reject.
- Guard mode semantics (documented, CLI stays bit-identical): ``payloads`` is
  the per-round DELTA actually embedded; files carried via conversation
  history are certified through the prompt sha and listed in
  ``history_files``; the mcp-path coverage set is
  ``processed ∪ history_files`` (via ``coverage_extra``); plan-manifest
  exclusions diff the manifest against that same union. A manifest-declared
  file that ends up in ``missing_from_payload`` (e.g. lost to the fork's
  dedup bug) is a hard reject — the claim "declared in the plan bundle" was
  not honored — and the ledger entry says ``verdict:"hard_fail"`` (the guard
  passes ``coverage_fail_hard=True`` so the block is visible in the ledger,
  not only in the sidecar). The loss formula canonizes (realpath) all four
  sets before differencing; ``files_lost_to_dedup_bug`` reports canonical
  paths.
- STRICT mode (default ON in code; ``PAL_GUARD_STRICT=0`` is the documented
  opt-out): a call with ``absolute_file_paths`` must carry a
  ``[guard-session: <slug>]`` marker alone on the FIRST line of the prompt
  and the manifest ``state/manifests/<slug>.json`` must exist. The marker
  anywhere else is ambiguous → reject. Under STRICT, a call with files AND a
  ``continuation_id`` is rejected up front (mechanical enforcement of the
  adjudicated "round with files ⇒ fresh thread" convention — the MCP server
  prepends history to the prompt, so a first-line marker is unreachable);
  under ``PAL_GUARD_STRICT=0`` it passes, audited.
- Sidecar ``state/pal_guard_responses.jsonl`` records response_ok /
  guard_reject / pre_send_failed / post_send_failed per run under the same
  flock as the send ledger. post_send_failed = the httpx request hook fired
  OR the original provider was invoked (``original_called_var``, the
  conservative fallback when the hook could not be installed against the
  real SDK client — assume exposure); anything earlier is pre_send_failed.
  Post-send sidecar failures are fail-open: stderr plus
  ``state/guard_errors.jsonl``; the response is never hidden.
- A request-scoped ContextVar (``guard_ctx``) carries the capture; the fork
  keeps per-request state on ``self`` (inherited bug) — the guard does not.
- Pins (pal_guard_pins.py): the registry file and the fork modules the guard
  relies on are sha-pinned (signature shipped with each release, or a local one);
  startup recomputes and aborts on drift. A
  heartbeat is appended to ``state/guard_sessions.jsonl``.

- Only ``chat`` may send. Every other fork tool that can reach a model is
  removed from ``TOOLS`` at startup (``LOCAL_TOOLS`` lists the ones that stay
  because they never send), and the funnel refuses any call that arrives
  without a guard context. Native Gemini/DIAL keys are dropped from the
  environment: those providers do not go through the funnel.
- Plan-manifest content: for files the manifest declares, the bytes on disk
  must still have the signed sha256 AND the embedded text must be exactly that
  file (``embedded_matches``), which also exposes fork-side truncation.
- Every guard_reject in the sidecar carries its cause (``reason`` +
  ``failures``); secret findings never include the value.
- Spending: PAL_GUARD_MAX_TOKENS / PAL_GUARD_MAX_USD are per-call ceilings (0 or
  unset = none; anything that is not a number refuses to start). The money one is
  checked before sending against an estimate at the dearest provider OpenRouter
  could pick (pal_prices.py), and where the fork forwards
  ``max_tokens`` the answer is also cut at what the ceiling still allows. What was
  really spent comes back with each answer and goes to the sidecar as ``usage``
  (``cost_usd`` as charged by OpenRouter) and ``duration_s``; pal_spend.py adds it up.

Residual (declared in the deliberation): bypassing via the original
``pal_server.sh`` has no mechanical defense (visibility = heartbeat + run_id);
images attached to a chat call are not inspected; fork-side truncation of files
that no manifest declares is recorded (``embedded_matches_disk``) but allowed.
"""

import contextvars
import datetime
import fcntl
import hashlib
import json
import logging
import os
import re
import sys
import time

from pal_pre_send_check import (
    LedgerWriteError,
    UsageInputError,
    canon,
    embedded_matches,
    est_tokens,
    gen_run_id,
    parse_file_blocks,
    run_check,
    sha256_file,
    state_dir,
)

import pal_guard_pins
import pal_prices
import pal_secret_scan

# Pinned fork imports (stubbed via sys.modules in tests). The whole point of
# the pins is that these come from the checkout pinned in .mcp.json.
import server as pal_server
from mcp.types import TextContent
from providers.openai_compatible import OpenAICompatibleProvider
from tools.chat import ChatTool
from tools.models import ToolOutput
from tools.shared.exceptions import ToolExecutionError

GUARD_VERSION = "1.2.0"
SIDECAR_SCHEMA_VERSION = 1

# Fork tools that never call a model: they reply from local logic. An allow-list
# on purpose — a tool the fork adds later is blocked until someone classifies it.
LOCAL_TOOLS = frozenset({"apilookup", "challenge", "docgen", "listmodels",
                         "planner", "tracer", "version"})

# Their providers implement generate_content on their own, outside the funnel.
UNAUDITED_PROVIDER_KEYS = ("GEMINI_API_KEY", "DIAL_API_KEY")

REJECT_MAX_FAILURES = 50
REJECT_MAX_TEXT = 500

logger = logging.getLogger("pal_guarded_server")

# Request-scoped guard state. The fork keeps per-request state on self
# (inherited bug, deliberation §2.5); the guard uses ContextVars so
# interleaved coroutines cannot cross streams.
guard_ctx = contextvars.ContextVar("pal_guard_ctx", default=None)
request_sent_var = contextvars.ContextVar("pal_guard_request_sent", default=False)
# conservative fallback when the httpx hook could not be installed (the SDK
# object has no event_hooks): set right BEFORE the original provider call, so
# any failure after that point classifies as post_send_failed — deliberate
# direction: assume exposure
original_called_var = contextvars.ContextVar("pal_guard_original_called", default=False)

SLUG_FIRST_LINE_RE = re.compile(r"^\[guard-session: ([A-Za-z0-9._-]+)\]$")
GUARD_TAG = "[guard-session:"

CONVERSATION_HISTORY_MARKER = "=== CONVERSATION HISTORY (CONTINUATION) ==="
HISTORY_SECTION_START = "=== FILES REFERENCED IN THIS CONVERSATION ==="
HISTORY_SECTION_END = "=== END REFERENCED FILES ==="
SKIPPED_BUDGET_START = "--- SKIPPED FILES (TOKEN LIMIT) ---"
SKIPPED_BUDGET_END = "--- END SKIPPED FILES ---"
SKIPPED_THREAD_NOTE = "--- NOTE: Additional files referenced in conversation history ---"
SKIPPED_THREAD_END = "--- END NOTE ---"

_BEGIN_FILE_RE = re.compile(r"^--- BEGIN FILE: (.+?) \(Last modified: .*\) ---$")
_LIST_ITEM_RE = re.compile(r"^\s+- (.+?)\s*$")


class GuardReject(BaseException):
    """Pre-send HARD-FAIL. BaseException on purpose: it must survive the
    fork's generic ``except Exception`` catch-all (SimpleTool.execute)."""

    def __init__(self, message, failures=None):
        super().__init__(message)
        self.message = message
        self.failures = list(failures or [])


class UnauditedSendError(RuntimeError):
    """A tool without guard context tried to reach a model. A plain Exception,
    unlike GuardReject: nothing converts it for those tools, and a
    BaseException would take the server down."""


class _Capture:
    """What was actually embedded THIS round, captured by the
    _prepare_file_content_for_prompt hook (fires only in branches that
    compose the prompt). Empty capture = no files embedded this round —
    valid for branches that reuse history."""

    __slots__ = ("processed", "formatted", "skipped_budget", "per_file")

    def __init__(self):
        self.processed = []
        self.formatted = None
        self.skipped_budget = []
        self.per_file = {}


class _GuardCtx:
    __slots__ = ("run_id", "arguments", "capture", "manifest_path", "strict",
                 "model", "system_prompt_sha256", "history_files", "lost_files",
                 "calls", "usages", "duration_s")

    def __init__(self, run_id, arguments):
        self.run_id = run_id
        self.arguments = arguments
        self.capture = _Capture()
        self.manifest_path = None
        self.strict = True
        self.model = None
        self.system_prompt_sha256 = None
        self.history_files = []
        self.lost_files = []
        self.calls = 0          # model calls made (the fork retries empty answers)
        self.usages = []        # what each answer says it consumed
        self.duration_s = 0.0


def _sha256_text(text):
    if text is None:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_list_section(blob, start_marker, end_marker):
    """Parse ``  - path`` items between two verbatim markers in a blob."""
    if start_marker not in blob:
        return []
    section = blob.split(start_marker, 1)[1].split(end_marker, 1)[0]
    paths = []
    for line in section.splitlines():
        m = _LIST_ITEM_RE.match(line)
        if m and not m.group(1).startswith("... "):
            paths.append(m.group(1))
    return paths


def _parse_skipped_budget(blob):
    return _parse_list_section(blob, SKIPPED_BUDGET_START, SKIPPED_BUDGET_END)


def _parse_skipped_thread(blob):
    return _parse_list_section(blob, SKIPPED_THREAD_NOTE, SKIPPED_THREAD_END)


def _parse_history_files(prompt):
    """Files embedded in the conversation-history section of the EFFECTIVE
    prompt (same BEGIN FILE block format as the context-files blob).

    Anchored to the START of the prompt: every real continuation prompt
    begins with ``=== CONVERSATION HISTORY (CONTINUATION) ===`` (server.py
    composes history first; conversation_memory.py:798). Without the anchor,
    a fresh round whose embedded file CONTENT mentions the FILES REFERENCED
    marker (pal_guarded_server.py itself does) produced false history_files
    in the first live run (2026-10-03, run_id 20261003-172803-4jouol)."""
    if not (prompt or "").startswith(CONVERSATION_HISTORY_MARKER):
        return []
    if HISTORY_SECTION_START not in prompt:
        return []  # history without any referenced files
    section = prompt.split(HISTORY_SECTION_START, 1)[1].split(HISTORY_SECTION_END, 1)[0]
    paths = []
    for line in section.splitlines():
        m = _BEGIN_FILE_RE.match(line)
        if m:
            paths.append(m.group(1))
    return paths


def _build_payload_entries(ctx):
    """Per-round delta actually embedded; sha256 comes from the parsed blob
    (bytes as embedded), never a re-read. Declared fallback: if the blob
    parse missed a processed file, re-read from disk and say so."""
    entries = []
    for path in ctx.capture.processed:
        digest = ctx.capture.per_file.get(path)
        entry = {"path": path, "realpath": canon(path), "sha256": digest}
        if digest is None:
            try:
                entry["sha256"] = sha256_file(path)
                entry["sha256_source"] = "disk_reread"
            except OSError:
                entry["sha256"] = None
                entry["sha256_source"] = "unreadable"
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
            entry["disk_sha256"] = hashlib.sha256(raw).hexdigest()
            entry["embedded_matches_disk"] = embedded_matches(
                ctx.capture.formatted or "", {path, entry["realpath"]}, raw)
        except OSError:
            entry["disk_sha256"] = None
            entry["embedded_matches_disk"] = False
        try:
            st = os.stat(path)
            entry.update(inode=st.st_ino, size=st.st_size, mtime=st.st_mtime)
        except OSError:
            entry.update(inode=None, size=None, mtime=None)
        entries.append(entry)
    return entries


def _build_scan_texts(ctx):
    """DELTA scan: the captured blob (this round's embedding) plus the
    original user input. Conversation history was scanned in its own round."""
    texts = []
    if ctx.capture.formatted:
        texts.append(("<context-files>", ctx.capture.formatted))
    original = ctx.arguments.get("_original_user_prompt")
    if original is None:
        original = ctx.arguments.get("prompt", "")
    texts.append(("<new-user-input>", original))
    return texts


def _compute_derived(ctx, prompt, system_prompt):
    ctx.system_prompt_sha256 = _sha256_text(system_prompt)
    ctx.history_files = _parse_history_files(prompt or "")
    # All four sets canonized (realpath) before the set difference: the fork
    # may embed the realpath of a requested /tmp/... path (observed live,
    # 2026-10-03) — canonizing both sides keeps the loss formula exact
    # instead of reporting a false positive. files_lost_to_dedup_bug reports
    # CANONICAL paths; the report fields below keep the RAW embedded order.
    request_canon = {canon(p) for p in (ctx.arguments.get("absolute_file_paths") or [])}
    processed_canon = {canon(p) for p in ctx.capture.processed}
    skipped_budget_canon = {canon(p) for p in ctx.capture.skipped_budget}
    history_canon = {canon(p) for p in ctx.history_files}
    skipped_thread = _parse_skipped_thread(ctx.capture.formatted or "")
    # F4 formula: requested but neither embedded this round, nor accounted
    # for by the budget skip, nor present in the history section — the fork
    # dedup bug (add_turn before filter + stale history) drops exactly these.
    ctx.lost_files = sorted(
        request_canon - processed_canon - skipped_budget_canon - history_canon)
    processed = ctx.capture.processed
    skipped_budget = ctx.capture.skipped_budget
    extra_fields = {
        "guard": True,
        "strict": ctx.strict,
        "manifest": bool(ctx.manifest_path),
        "history_files": list(ctx.history_files),
        "processed_files_delta": list(processed),
        "files_skipped_by_thread": skipped_thread,
        "files_skipped_by_budget": list(skipped_budget),
        "files_lost_to_dedup_bug": list(ctx.lost_files),
        "system_prompt_sha256": ctx.system_prompt_sha256,
    }
    return extra_fields


# --- sidecar ----------------------------------------------------------------

def append_sidecar(state, entry):
    """Append one record to state/pal_guard_responses.jsonl under the SAME
    lock as the send ledger. Fail-open post-send: a sidecar failure is logged
    to stderr + state/guard_errors.jsonl and never hides a response."""
    record = {"schema_version": SIDECAR_SCHEMA_VERSION,
              "ts": datetime.datetime.now().isoformat(timespec="seconds")}
    record.update(entry)
    try:
        os.makedirs(state, exist_ok=True)
        line = (json.dumps(record, separators=(",", ":")) + "\n").encode("utf-8")
        lock_fd = os.open(os.path.join(state, "ledger.lock"),
                          os.O_WRONLY | os.O_CREAT, 0o644)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            fd = os.open(os.path.join(state, "pal_guard_responses.jsonl"),
                         os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)
        finally:
            os.close(lock_fd)
    except OSError as exc:
        print(f"[pal-guard] sidecar write failed: {exc}", file=sys.stderr)
        try:
            with open(os.path.join(state, "guard_errors.jsonl"), "a",
                      encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": record["ts"], "error": str(exc),
                                     "entry": record}) + "\n")
        except OSError:
            pass


def _sidecar_base(ctx):
    base = {"run_id": ctx.run_id, "model": ctx.model}
    if ctx.calls:  # whatever happened next, this may have been billed
        base.update(usage=_usage_totals(ctx), duration_s=round(ctx.duration_s, 2))
    return base


def _failure_dicts(failures):
    return [{"kind": k, "where": w, "label": l, "detail": d}
            for k, w, l, d in failures]


def _reject_cause(message, failures):
    """Why a send was rejected. Preflight rejects never reach the ledger, so
    without this the sidecar is the only trace and it says nothing."""
    return {"reason": message[:REJECT_MAX_TEXT],
            "failures_total": len(failures),
            "failures": [{k: str(v)[:REJECT_MAX_TEXT] for k, v in f.items()}
                         for f in _failure_dicts(failures[:REJECT_MAX_FAILURES])]}


# --- spending -----------------------------------------------------------------

def read_caps():
    """``(max_tokens, max_usd)`` per call; None = no ceiling. Raises ValueError:
    a mistyped ceiling must not end up meaning "no ceiling"."""
    caps = []
    for name in ("PAL_GUARD_MAX_TOKENS", "PAL_GUARD_MAX_USD"):
        raw = (os.environ.get(name) or "").strip() or "0"
        try:
            value = float(raw)
        except ValueError:
            value = -1.0
        if not 0 <= value < float("inf"):
            raise ValueError(f"{name}={raw!r} is not a number >= 0 (0 = no ceiling)")
        caps.append(value or None)
    max_tokens, max_usd = caps
    return max_tokens and int(max_tokens), max_usd


def _read_usage(response):
    """What one answer says it consumed. Never raises: this runs after the send,
    where a failure here would hide an answer that has already been paid for."""
    try:
        usage = response.usage
        raw = usage.model_dump() if hasattr(usage, "model_dump") else dict(usage or {})
        details = (raw.get("completion_tokens_details")
                   or raw.get("output_tokens_details") or {})
        return {
            # second name: the Responses API
            "input_tokens": raw.get("prompt_tokens", raw.get("input_tokens")),
            "output_tokens": raw.get("completion_tokens", raw.get("output_tokens")),
            "reasoning_tokens": details.get("reasoning_tokens"),
            "cost_usd": raw.get("cost"),
            "byok": bool(raw.get("is_byok")),
        }
    except Exception as exc:
        print(f"[pal-guard] usage not readable: {type(exc).__name__}", file=sys.stderr)
        return {}


def _usage_totals(ctx):
    """Totals over every model call of the run. A figure is None as soon as one
    call did not report it: an unknown cost must not look like a small one."""
    totals = {"model_calls": ctx.calls}
    for key in ("input_tokens", "output_tokens", "reasoning_tokens", "cost_usd"):
        values = [u.get(key) for u in ctx.usages]
        complete = len(values) >= ctx.calls and None not in values
        totals[key] = sum(values) if complete else None
    if any(u.get("byok") for u in ctx.usages):
        totals["byok"] = True  # the provider bills the user's own key separately
    return totals


def install_usage_hook():
    """Keep each answer's usage, cost included: the fork reads the token counts in
    ``_extract_usage`` and drops the cost. Idempotent."""
    cls = OpenAICompatibleProvider
    if getattr(cls, "_pal_guard_usage_hook", False):
        return
    original = cls._extract_usage

    def recording_extract_usage(provider_self, response):
        ctx = guard_ctx.get(None)
        if ctx is not None:
            ctx.usages.append(_read_usage(response))
        return original(provider_self, response)

    cls._extract_usage = recording_extract_usage
    cls._pal_guard_usage_hook = True


def _cut_answer_at_ceiling(provider_self, ctx, kwargs, max_usd, price, input_tokens):
    """The check before sending only guesses how long the answer will be. If the
    model's longest answer would break the ceiling, ask for a shorter maximum.
    (The fork does not forward it for models without temperature.)"""
    if not max_usd or not price or not price["output"]:
        return
    left = max_usd - input_tokens / 1e6 * price["input"]
    affordable = max(1, int(left / price["output"] * 1e6))
    longest = getattr(provider_self.get_capabilities(ctx.model),
                      "max_output_tokens", None)
    if not longest or affordable < longest:
        kwargs["max_output_tokens"] = affordable


# --- generate_content funnel guard -------------------------------------------

def install_generate_content_guard():
    """Wrap the provider funnel: the exact prompt/system_prompt kwargs are
    audited (scan + sha) and ledgered BEFORE the original call. Idempotent."""
    cls = OpenAICompatibleProvider
    if getattr(cls, "_pal_guard_wrapped", False):
        return
    original = cls.generate_content

    def guarded_generate_content(provider_self, *args, **kwargs):
        ctx = guard_ctx.get(None)
        if ctx is None:
            # Second lock behind block_unaudited_tools(): only GuardedChatTool
            # sets a context, so nothing else may get through.
            message = ("PAL guard blocked an unaudited send: only the chat tool "
                       "may reach a model. Nothing was transmitted.")
            append_sidecar(state_dir(), {
                "run_id": gen_run_id(), "model": kwargs.get("model_name"),
                "phase": "guard_reject",
                **_reject_cause(message, [("tool", "generate_content",
                                           "unaudited-send", message)])})
            raise UnauditedSendError(message)
        prompt = kwargs.get("prompt", args[0] if args else "")
        system_prompt = kwargs.get("system_prompt")
        # canonical slug, not the alias the caller typed: prices go by slug
        ctx.model = provider_self._resolve_model_name(kwargs.get("model_name"))
        extra_fields = _compute_derived(ctx, prompt, system_prompt)
        max_tokens, max_usd = read_caps()
        if max_usd:
            # the fork repeats a call whose answer came back empty, and both are
            # billed. Never 0: to run_check that means "no ceiling".
            spent = sum(u.get("cost_usd") or 0 for u in ctx.usages)
            max_usd = max(max_usd - spent, 1e-9)
        token_texts = [prompt or "", system_prompt or ""]
        price = pal_prices.lookup(ctx.model, state_dir(),
                                  sum(est_tokens(t) for t in token_texts))
        try:
            exit_code, entry, failures, _out = run_check(
                ledger_mode=True,
                run_id=ctx.run_id,
                payload_entries=_build_payload_entries(ctx),
                scan_texts=_build_scan_texts(ctx),
                prompt_content=prompt,
                prompt_sha256=_sha256_text(prompt),
                model=ctx.model,
                plan_manifest=ctx.manifest_path,
                coverage_fail_hard=True,
                mcp_paths=sorted(set(ctx.capture.processed) | set(ctx.history_files)),
                coverage_extra=ctx.history_files,
                extra_entry_fields=extra_fields,
                max_tokens=max_tokens,
                max_usd=max_usd,
                price=price,
                token_texts=token_texts,
                state=state_dir(),
            )
        except (UsageInputError, LedgerWriteError) as exc:
            # Fail-closed includes a >64KB guard entry: nothing is sent.
            raise GuardReject(f"ledger fail-closed: {exc}") from exc
        if exit_code != 0:
            # includes the plan-manifest coverage hard-fail (C13): with
            # coverage_fail_hard=True the missing_from_payload paths are
            # already failures in the ledgered entry (verdict hard_fail)
            raise GuardReject("pre-send check HARD-FAIL", failures=failures)
        _cut_answer_at_ceiling(provider_self, ctx, kwargs, max_usd, price[0],
                               entry["est_tokens"])
        original_called_var.set(True)
        ctx.calls += 1
        started = time.monotonic()
        try:
            return original(provider_self, *args, **kwargs)
        finally:
            ctx.duration_s += time.monotonic() - started

    cls.generate_content = guarded_generate_content
    cls._pal_guard_wrapped = True


# --- HTTP request hook --------------------------------------------------------

def _sanitize_request_dump(request):
    headers = {}
    try:
        for k, v in request.headers.items():
            if k.lower() == "authorization":
                continue
            headers[k] = v
    except Exception:
        headers = {}
    body = None
    try:
        if hasattr(request, "read"):
            content = request.read()
        else:
            content = getattr(request, "content", None)
        body = content.decode("utf-8", errors="replace") if isinstance(content, bytes) else content
    except Exception:
        body = None
    return {"method": getattr(request, "method", None),
            "url": str(getattr(request, "url", "")),
            "headers": headers, "body": body}


def _http_request_hook(request):
    # An httpx event hook runs at every request: the send definitely happened
    # (drives the pre_send_failed vs post_send_failed sidecar phase).
    request_sent_var.set(True)
    dump_path = os.environ.get("PAL_REQ_DUMP")
    if dump_path:
        try:
            with open(dump_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(_sanitize_request_dump(request),
                                    ensure_ascii=False) + "\n")
        except OSError as exc:
            print(f"[pal-guard] request dump failed: {exc}", file=sys.stderr)


def install_http_hook():
    """Wrap the provider's lazy ``client`` property to append a ``request``
    event hook (httpx reads event_hooks per request, so appending post-build
    works). Idempotent per provider instance."""
    cls = OpenAICompatibleProvider
    if getattr(cls, "_pal_guard_http_hook", False):
        return
    original_fget = cls.client.fget

    def guarded_client(provider_self):
        client = original_fget(provider_self)
        if client is not None and not getattr(provider_self, "_pal_guard_http_hook_installed", False):
            # (a) stubs/tests expose event_hooks on the client itself;
            # (b) the real SDK `OpenAI` object keeps the httpx.Client with
            #     event_hooks under `._client` (openai_compatible.py:~312)
            for target in (client, getattr(client, "_client", None)):
                if target is None:
                    continue
                try:
                    target.event_hooks["request"].append(_http_request_hook)
                    provider_self._pal_guard_http_hook_installed = True
                    break
                except (AttributeError, KeyError, TypeError) as exc:
                    logger.debug("http hook not installable on %r: %s",
                                 type(target).__name__, exc)
        return client

    cls.client = property(guarded_client)
    cls._pal_guard_http_hook = True


# --- secret scanner -----------------------------------------------------------

def ensure_scanner():
    """First send on this machine: fetch the pinned gitleaks (sha256-checked). If
    that fails, the scan itself blocks the send and says why."""
    if os.path.exists(pal_secret_scan.binary_path()):
        return
    try:
        pal_secret_scan.install()
    except (pal_secret_scan.ScannerError, OSError) as exc:
        print(f"[pal-guard] secret scanner not installed: {exc}", file=sys.stderr)


# --- guarded chat tool --------------------------------------------------------

def build_guarded_chat_tool(ChatTool, ToolOutput, ToolExecutionError, TextContent):
    """Build GuardedChatTool against the given (real or stub) dependencies —
    the factory exists so tests can inject fakes without importing the fork."""

    class GuardedChatTool(ChatTool):
        async def execute(self, arguments):
            run_id = gen_run_id()
            ctx = _GuardCtx(run_id=run_id, arguments=dict(arguments))
            token = guard_ctx.set(ctx)
            request_sent_var.set(False)
            original_called_var.set(False)
            try:
                try:
                    self._guard_preflight(ctx)
                    result = await super().execute(arguments)
                except GuardReject as exc:
                    append_sidecar(state_dir(), {
                        **_sidecar_base(ctx), "phase": "guard_reject",
                        **_reject_cause(exc.message, exc.failures)})
                    raise self._guard_reject_error(ctx, exc) from exc
                except Exception as exc:
                    # post_send = the httpx hook fired OR the original provider
                    # was invoked (original_called_var, conservative fallback
                    # for when the hook could not be installed); anything
                    # earlier is pre_send
                    phase = ("post_send_failed"
                             if (request_sent_var.get(False)
                                 or original_called_var.get(False))
                             else "pre_send_failed")
                    # the fork's catch-all wraps the original failure in a
                    # ToolExecutionError (`raise ... from e`) before the guard
                    # sees it — unwrap to record the true cause type
                    cause = exc.__cause__ or exc
                    append_sidecar(state_dir(), {**_sidecar_base(ctx),
                                                 "phase": phase,
                                                 "cause_type": type(cause).__name__})
                    raise
            finally:
                guard_ctx.reset(token)
            append_sidecar(state_dir(), self._response_ok_entry(ctx, result))
            return result  # INALTERADO — parity with the unguarded tool

        def _guard_preflight(self, ctx):
            ctx.strict = os.environ.get("PAL_GUARD_STRICT", "1") != "0"
            prompt = ctx.arguments.get("prompt", "") or ""
            files = list(ctx.arguments.get("absolute_file_paths") or [])
            if ctx.strict and files and ctx.arguments.get("continuation_id"):
                # Mechanical enforcement of the adjudicated convention
                # "round with files ⇒ fresh thread": in the real MCP path the
                # continuation arrives with arguments["prompt"] ALREADY
                # replaced by history (server.py:775), so a first-line
                # [guard-session:] marker is unreachable and the reject would
                # otherwise surface as the misleading "ambiguous marker".
                detail = (
                    "rounds with absolute_file_paths must run on a FRESH "
                    "thread (no continuation_id): the PAL server prepends "
                    "conversation history to the prompt, so a first-line "
                    "[guard-session:] marker is unreachable. Drop "
                    "continuation_id and retry; the manifest/slug contract "
                    "is unchanged."
                )
                raise GuardReject(detail, failures=[
                    ("continuation", "arguments", "continuation-with-files",
                     detail)])
            first_line = prompt.split("\n", 1)[0]
            slug = None
            m = SLUG_FIRST_LINE_RE.match(first_line)
            if m:
                slug = m.group(1)
            elif GUARD_TAG in prompt:
                raise GuardReject(
                    "ambiguous [guard-session: ...] marker: it must appear "
                    "ALONE on the FIRST line of the prompt",
                    failures=[("slug", "prompt", "ambiguous-marker",
                               "[guard-session: ...] found outside line 1")])
            if slug:
                candidate = os.path.join(state_dir(), "manifests", slug + ".json")
                if os.path.exists(candidate):
                    ctx.manifest_path = candidate
            if ctx.strict and files and ctx.manifest_path is None:
                script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "pal_plan_manifest.py")
                detail = (
                    "STRICT guard: a call with absolute_file_paths must start "
                    "line 1 of the prompt with '[guard-session: <slug>]' and "
                    "state/manifests/<slug>.json must exist. Create it with: "
                    f"python3 \"{script}\" --file <file> [--file ...] "
                    f"--slug <slug> --state \"{os.path.abspath(state_dir())}\". "
                    "Without a manifest the plan-bundle coverage check cannot "
                    "run. Set PAL_GUARD_STRICT=0 only as a documented opt-out."
                )
                raise GuardReject(detail, failures=[
                    ("manifest", "prompt", "strict-manifest-required", detail)])
            ensure_scanner()

        def _guard_reject_error(self, ctx, exc):
            failures = _failure_dicts(exc.failures)
            remediation = (
                f"PAL guard rejected this send (run_id={ctx.run_id}): {exc.message}\n"
                "Nothing was transmitted. Fix the finding (secret, scanner, "
                "blacklist, budget, manifest/slug, plan content, coverage or "
                "thread rule) and retry; "
                "every attempt is recorded in pal_guard_responses.jsonl (and in "
                "pal_send_ledger.jsonl when the send reached the audit), in "
                f"{os.path.abspath(state_dir())}."
            )
            output = ToolOutput(
                status="error",
                content=remediation,
                content_type="text",
                metadata={"guard": "pal_pre_send_check", "run_id": ctx.run_id,
                          "failures": failures},
            )
            return ToolExecutionError(output.model_dump_json())

        def _response_ok_entry(self, ctx, result):
            canonical = "\n".join(c.text for c in result)
            continuation_id = None
            try:
                data = json.loads(result[0].text)
                offer = data.get("continuation_offer") or {}
                continuation_id = offer.get("continuation_id")
            except (ValueError, IndexError, AttributeError):
                continuation_id = None
            return {**_sidecar_base(ctx), "phase": "response_ok",
                    "response_sha256": _sha256_text(canonical),
                    "continuation_id": continuation_id}

        def _prepare_file_content_for_prompt(self, *args, **kwargs):
            formatted, processed = super()._prepare_file_content_for_prompt(*args, **kwargs)
            ctx = guard_ctx.get(None)
            if ctx is not None:
                capture = _Capture()
                capture.processed = list(processed or [])
                capture.formatted = formatted or None
                capture.skipped_budget = _parse_skipped_budget(capture.formatted or "")
                capture.per_file = parse_file_blocks(capture.formatted or "")
                ctx.capture = capture
            return formatted, processed

    GuardedChatTool.__name__ = "GuardedChatTool"
    return GuardedChatTool


GuardedChatTool = build_guarded_chat_tool(ChatTool, ToolOutput,
                                          ToolExecutionError, TextContent)


# --- unaudited paths ----------------------------------------------------------

def block_unaudited_tools(registry):
    """Remove every tool that could send without being audited. Returns the
    removed names."""
    blocked = sorted(set(registry) - LOCAL_TOOLS - {"chat"})
    for name in blocked:
        del registry[name]
    return blocked


def drop_unaudited_provider_keys():
    """Must run before configure_providers(): no key, no provider."""
    for key in UNAUDITED_PROVIDER_KEYS:
        if os.environ.pop(key, None):
            print(f"[pal-guard] ignoring {key}: that provider bypasses the "
                  "audit; use the model through OpenRouter", file=sys.stderr)


# --- pins verification + heartbeat -------------------------------------------

def verify_pins(state=None):
    """Recompute pins and compare with the signature in force. Abort on drift."""
    path = pal_guard_pins.active_pins_file(state)
    if not os.path.exists(path):
        print(f"[pal-guard] no signed pins: {path} not found — run: "
              "python scripts/pal_guard_pins.py --update", file=sys.stderr)
        sys.exit(2)
    with open(path, encoding="utf-8") as fh:
        stored = json.load(fh)
    current = pal_guard_pins.compute_pins()
    mismatches = [(k, stored.get(k, "<missing>"), current[k])
                  for k in sorted(current) if stored.get(k) != current[k]]
    if mismatches:
        for key, pinned, now in mismatches:
            print(f"[pal-guard] PIN MISMATCH {key}:\n"
                  f"  pinned : {pinned}\n"
                  f"  current: {now}", file=sys.stderr)
        print(f"[pal-guard] fork or registry drifted from the pins in {path} — "
              "refusing to serve. Re-pin only after review: "
              "pal_guard_pins.py --update", file=sys.stderr)
        sys.exit(1)


def write_heartbeat(state=None):
    if state is None:
        state = state_dir()
    try:
        with open(pal_guard_pins.active_pins_file(), "rb") as fh:
            pins_sha = hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        pins_sha = None
    entry = {"pid": os.getpid(),
             "ts": datetime.datetime.now().isoformat(timespec="seconds"),
             "pins_sha256": pins_sha,
             "guard_version": GUARD_VERSION}
    try:
        os.makedirs(state, exist_ok=True)
        line = (json.dumps(entry, separators=(",", ":")) + "\n").encode("utf-8")
        lock_fd = os.open(os.path.join(state, "ledger.lock"),
                          os.O_WRONLY | os.O_CREAT, 0o644)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            fd = os.open(os.path.join(state, "guard_sessions.jsonl"),
                         os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)
        finally:
            os.close(lock_fd)
    except OSError as exc:
        print(f"[pal-guard] heartbeat write failed: {exc}", file=sys.stderr)


# --- main ----------------------------------------------------------------------

async def _guarded_main():
    """Replica of the fork's server.py main() (lines ~1449-1513): same
    logging, same handshake instructions, same InitializationOptions."""
    from config import DEFAULT_MODEL, IS_AUTO_MODE, DEFAULT_THINKING_MODE_THINKDEEP
    from mcp.server.models import InitializationOptions
    from mcp.server.stdio import stdio_server
    from mcp.types import (PromptsCapability, ServerCapabilities,
                           ToolsCapability)

    logger.info("PAL Guarded MCP Server starting up...")
    if IS_AUTO_MODE:
        logger.info("Model mode: AUTO (CLI will select the best model for each task)")
    else:
        logger.info("Model mode: Fixed model '%s'", DEFAULT_MODEL)
    logger.info("Default thinking mode (ThinkDeep): %s", DEFAULT_THINKING_MODE_THINKDEEP)
    logger.info("Available tools: %s", list(pal_server.TOOLS.keys()))
    logger.info("Server ready - waiting for tool requests...")

    if IS_AUTO_MODE:
        handshake_instructions = (
            "When the user names a specific model (e.g. 'use chat with gpt5'), send that exact model in the tool call. "
            "When no model is mentioned, first use the `listmodels` tool from PAL to obtain available models to choose the best one from."
        )
    else:
        handshake_instructions = (
            "When the user names a specific model (e.g. 'use chat with gpt5'), send that exact model in the tool call. "
            f"When no model is mentioned, default to '{DEFAULT_MODEL}'."
        )

    async with stdio_server() as (read_stream, write_stream):
        await pal_server.server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="PAL",
                server_version=pal_server.__version__,
                instructions=handshake_instructions,
                capabilities=ServerCapabilities(
                    tools=ToolsCapability(),
                    prompts=PromptsCapability(),
                ),
            ),
        )


def main():
    disabled = {t.strip().lower()
                for t in (os.environ.get("DISABLED_TOOLS") or "").split(",")
                if t.strip()}
    if "chat" in disabled:
        print("[pal-guard] DISABLED_TOOLS contains 'chat' — a disabled tool "
              "cannot be audited; refusing to start.", file=sys.stderr)
        return 1
    try:
        read_caps()
    except ValueError as exc:
        print(f"[pal-guard] {exc} — refusing to start.", file=sys.stderr)
        return 1
    pal_server.TOOLS["chat"] = GuardedChatTool()
    blocked = block_unaudited_tools(pal_server.TOOLS)
    logger.info("Tools blocked by the guard (they send unaudited): %s", blocked)
    drop_unaudited_provider_keys()
    pal_server.configure_providers()
    install_generate_content_guard()
    install_usage_hook()
    install_http_hook()
    verify_pins()
    write_heartbeat()
    import asyncio
    asyncio.run(_guarded_main())
    return 0


if __name__ == "__main__":
    sys.exit(main())
