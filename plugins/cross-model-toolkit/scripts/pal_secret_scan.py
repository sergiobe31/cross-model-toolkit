#!/usr/bin/env python3
"""Secret scan for PAL hand-offs, backed by a pinned gitleaks binary.

gitleaks is an external program, so it is treated as untrusted until proven
otherwise: the version is fixed, both the release archive and the extracted
binary are checked against sha256 values committed here, and the binary is
re-checked before EVERY scan. Missing, altered, crashing or timing out all
raise ScannerError, which callers must turn into "do not send".

The text goes in through stdin and gitleaks runs fully redacted: no temp file
is written and no secret value ever comes back, only rule id and line number.
Three ways a scanned project could switch the scan off are closed: inline
`gitleaks:allow` comments, a `.gitleaksignore` in the working directory, and
GITLEAKS_CONFIG* environment variables.

The binary lives in <plugin>/state/bin (git-ignored) and deliberately does NOT
follow PAL_STATE_DIR or any other override.

Usage:
  pal_secret_scan.py --install   download, verify and install the binary
  pal_secret_scan.py --check     verify the installed binary

Exit codes: 0 = OK, 1 = missing/altered/failed download.
"""

import argparse
import hashlib
import io
import json
import os
import platform
import subprocess
import sys
import tarfile
import urllib.request

GITLEAKS_VERSION = "8.30.1"
# (sha256 of the release .tar.gz as published in checksums.txt,
#  sha256 of the `gitleaks` binary inside it)
GITLEAKS_SHA256 = {
    "darwin_arm64": ("b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5",
                     "ba52fb1bfabbcde42f032afad3d6e0b19dff8ed105229a16e7caa338bbc0e84f"),
    "darwin_x64": ("dfe101a4db2255fc85120ac7f3d25e4342c3c20cf749f2c20a18081af1952709",
                   "cee01fea7173f1b779dff188e1c26ecbcb4027d394acc573b23aaf0be260e291"),
    "linux_x64": ("551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
                  "88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509"),
    "linux_arm64": ("e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080",
                    "00e91bbe655bd7c47753e8cfe61cb76ea1a5d7e7702fe161ee40102b46b3823b"),
}
SCAN_TIMEOUT_SECONDS = 60
LEAKS_EXIT_CODE = 9  # distinct from gitleaks' own error exit (1)

_PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(_PLUGIN_ROOT, "config", "pal_gitleaks.toml")


class ScannerError(Exception):
    """The scan could not be completed: nothing may be sent."""


def platform_key():
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64",
            "x86_64": "x64", "amd64": "x64"}.get(machine, machine)
    return f"{system}_{arch}"


def binary_path():
    return os.path.join(_PLUGIN_ROOT, "state", "bin", f"gitleaks-{GITLEAKS_VERSION}")


def _install_hint():
    return f"install it with: python3 {os.path.abspath(__file__)} --install"


def _expected_sha256():
    key = platform_key()
    if key not in GITLEAKS_SHA256:
        raise ScannerError(f"no pinned gitleaks build for platform {key}")
    return GITLEAKS_SHA256[key]


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verified_binary():
    """Path to the binary, only if it is byte-for-byte the pinned one."""
    expected = _expected_sha256()[1]
    path = binary_path()
    try:
        digest = _sha256_file(path)
    except OSError as exc:
        raise ScannerError(
            f"gitleaks {GITLEAKS_VERSION} not available ({type(exc).__name__}); "
            f"{_install_hint()}") from exc
    if digest != expected:
        raise ScannerError(
            f"gitleaks binary does not match its pinned sha256; {_install_hint()}")
    return path


def scan_text(text):
    """Scan one text. Returns [(line, rule_id)], never the matched value."""
    if not text.strip():
        return []
    binary = verified_binary()
    cmd = [binary, "stdin", "--config", CONFIG_PATH,
           "--ignore-gitleaks-allow", "--gitleaks-ignore-path", os.devnull,
           "--redact=100", "--no-banner", "--log-level", "error",
           "--report-format", "json", "--report-path", "-",
           "--exit-code", str(LEAKS_EXIT_CODE)]
    try:
        # empty env: GITLEAKS_CONFIG* cannot reach it. cwd = our own config
        # dir: gitleaks also honours a .gitleaksignore in the cwd.
        proc = subprocess.run(cmd, input=text.encode("utf-8", "replace"),
                              capture_output=True, env={},
                              cwd=os.path.dirname(CONFIG_PATH),
                              timeout=SCAN_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ScannerError(f"gitleaks did not run: {type(exc).__name__}") from exc
    if proc.returncode not in (0, LEAKS_EXIT_CODE):
        raise ScannerError(f"gitleaks failed with exit code {proc.returncode}")
    try:
        findings = [(int(f["StartLine"]), str(f["RuleID"]))
                    for f in json.loads(proc.stdout or b"null") or []]
    except (ValueError, KeyError, TypeError) as exc:
        raise ScannerError("gitleaks report unreadable") from exc
    if bool(findings) != (proc.returncode == LEAKS_EXIT_CODE):
        raise ScannerError("gitleaks exit code and report disagree")
    return sorted(set(findings))


def scan_texts(texts):
    """Scan several (name, text) pairs in ONE gitleaks run (its start-up is
    the cost). Returns [(name, line_within_that_text, rule_id)]."""
    starts, line = [], 1
    for name, text in texts:
        starts.append((line, name))
        line += text.count("\n") + 1
    out = []
    for found, rule in scan_text("\n".join(text for _, text in texts)):
        start, name = [s for s in starts if s[0] <= found][-1]
        out.append((name, found - start + 1, rule))
    return out


def install():
    """Download the pinned release, verify archive and binary, install it."""
    tar_sha, bin_sha = _expected_sha256()
    name = f"gitleaks_{GITLEAKS_VERSION}_{platform_key()}.tar.gz"
    url = ("https://github.com/gitleaks/gitleaks/releases/download/"
           f"v{GITLEAKS_VERSION}/{name}")
    try:
        with urllib.request.urlopen(url, timeout=120) as resp:
            archive = resp.read()
    except OSError as exc:
        raise ScannerError(f"download failed: {url}: {exc}") from exc
    if hashlib.sha256(archive).hexdigest() != tar_sha:
        raise ScannerError("downloaded archive does not match its pinned sha256")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        binary = tar.extractfile("gitleaks").read()
    if hashlib.sha256(binary).hexdigest() != bin_sha:
        raise ScannerError("extracted binary does not match its pinned sha256")
    dest = binary_path()
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = f"{dest}.{os.getpid()}.tmp"
    with open(tmp, "wb") as fh:
        fh.write(binary)
    os.chmod(tmp, 0o755)
    os.replace(tmp, dest)
    return dest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true",
                       help="download, verify and install the pinned binary")
    group.add_argument("--check", action="store_true",
                       help="verify the installed binary")
    args = ap.parse_args(argv)
    try:
        path = install() if args.install else verified_binary()
    except ScannerError as exc:
        print(f"[pal-secret-scan] FAILED — {exc}", file=sys.stderr)
        return 1
    print(f"[pal-secret-scan] OK — gitleaks {GITLEAKS_VERSION} at {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
