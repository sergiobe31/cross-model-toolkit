"""Secret filter: what it must catch, what it must let through, and that it
cannot be switched off or fail open. Every key here is invented."""

import hashlib
import io
import json
import os
import tarfile

import pytest

import fake_secrets
import pal_pre_send_check as check
import pal_secret_scan as scan


def labels(text):
    return [f[2] for f in check.secret_findings([("t", text)])]


# --- detection ---------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(fake_secrets.MISSED_BEFORE))
def test_formats_missed_by_the_old_list_are_caught(name):
    assert labels(fake_secrets.MISSED_BEFORE[name] + "\n")


def test_the_old_list_stays_because_gitleaks_misses_this_one():
    text = "usa " + fake_secrets.GENERIC_SK + "\n"
    assert scan.scan_text(text) == []
    assert labels(text) == ["openai-style-key"]


def test_caught_behind_the_forks_line_numbers():
    assert labels('  12│ "api_key": "' + fake_secrets.OPAQUE + '"\n')


def test_gitleaks_itself_knows_openrouter_keys():
    # asserted on gitleaks alone: the in-process list would mask its absence
    assert scan.scan_text(fake_secrets.OPENROUTER) == [(1, "openrouter-key")]


# --- the firm_key / prop_key exception ----------------------------------------

def test_account_identifiers_are_not_secrets():
    # invented, but random enough for gitleaks to flag it without the exception
    assert labels('firm_key="acme_25k_phsxr"\nPROP_KEY = "acme_25k_phsxr"\n') == []


def test_the_exception_does_not_hide_real_keys():
    assert labels('firm_key = "' + fake_secrets.OPAQUE + '"')
    assert labels('firm_key = "' + fake_secrets.MISSED_BEFORE["github oauth token"] + '"')


# --- findings never carry the value -------------------------------------------

def test_secret_value_never_reaches_output_or_ledger(tmp_path):
    values = [fake_secrets.GITHUB_PAT,
              fake_secrets.MISSED_BEFORE["github oauth token"]]
    _, entry, failures, out = check.run_check(
        payload_paths=None, scan_texts=[], prompt_content="\n".join(values),
        ledger_mode=True, run_id="leak", state=str(tmp_path))
    assert len(failures) == 2
    written = (tmp_path / "pal_send_ledger.jsonl").read_text()
    for value in values:
        for place in (json.dumps(entry), repr(failures), "\n".join(out), written):
            assert value not in place


# --- positions ----------------------------------------------------------------

def test_findings_point_at_the_right_text_and_line():
    key = fake_secrets.MISSED_BEFORE["github oauth token"]
    found = scan.scan_texts([("a", "uno\ndos"), ("b", "tres\n" + key + "\n"),
                             ("c", key)])
    assert found == [("b", 2, "github-oauth"), ("c", 1, "github-oauth")]


# --- it cannot be switched off --------------------------------------------------

@pytest.mark.parametrize("comment", ["gitleaks:allow", "pragma: allowlist secret"])
def test_inline_allow_comments_are_ignored(comment):
    key = fake_secrets.MISSED_BEFORE["github oauth token"]
    assert labels(f"token {key}  # {comment}")


def test_project_files_and_env_cannot_silence_it(tmp_path, monkeypatch):
    lax = tmp_path / ".gitleaks.toml"
    lax.write_text('title = "lax"\n')  # zero rules
    (tmp_path / ".gitleaksignore").write_text(":github-oauth:1\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITLEAKS_CONFIG", str(lax))
    assert labels(fake_secrets.MISSED_BEFORE["github oauth token"])


# --- fail-closed ----------------------------------------------------------------

def blocked_with_cause(tmp_path):
    code, entry, _, _ = check.run_check(
        scan_texts=[], prompt_content="texto limpio\n", ledger_mode=True,
        run_id="closed", state=str(tmp_path / "state"))
    assert code == 1
    assert entry["verdict"] == "hard_fail"
    (failure,) = entry["failures"]
    assert failure["kind"] == "scanner"
    return failure["detail"]


def test_missing_binary_blocks_the_send(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, "binary_path", lambda: str(tmp_path / "nope"))
    assert "--install" in blocked_with_cause(tmp_path)


def test_altered_binary_is_never_executed(tmp_path, monkeypatch):
    ran = tmp_path / "ran"
    fake = tmp_path / "gitleaks"
    fake.write_text(f"#!/bin/sh\ntouch {ran}\necho '[]'\n")
    fake.chmod(0o755)
    monkeypatch.setattr(scan, "binary_path", lambda: str(fake))
    assert "pinned sha256" in blocked_with_cause(tmp_path)
    assert not ran.exists()


@pytest.mark.parametrize("script", [
    "exit 1",                  # gitleaks' own error code
    "echo 'not json'",         # unreadable report
    "echo '[]'; exit 9",       # says "leaks" but lists none
])
def test_a_scan_that_goes_wrong_blocks_the_send(tmp_path, monkeypatch, script):
    fake = tmp_path / "gitleaks"
    fake.write_text(f"#!/bin/sh\n{script}\n")
    fake.chmod(0o755)
    monkeypatch.setattr(scan, "verified_binary", lambda: str(fake))
    blocked_with_cause(tmp_path)


def test_a_hung_scan_blocks_the_send(tmp_path, monkeypatch):
    fake = tmp_path / "gitleaks"
    fake.write_text("#!/bin/sh\nexec /bin/sleep 30\n")
    fake.chmod(0o755)
    monkeypatch.setattr(scan, "verified_binary", lambda: str(fake))
    monkeypatch.setattr(scan, "SCAN_TIMEOUT_SECONDS", 0.5)
    assert "TimeoutExpired" in blocked_with_cause(tmp_path)


# --- installer --------------------------------------------------------------------

def _archive(content):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("gitleaks")
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def _install_from(tmp_path, monkeypatch, served, pinned_archive, pinned_binary):
    dest = tmp_path / "bin" / "gitleaks"
    monkeypatch.setattr(scan, "binary_path", lambda: str(dest))
    monkeypatch.setitem(scan.GITLEAKS_SHA256, scan.platform_key(),
                        (hashlib.sha256(pinned_archive).hexdigest(),
                         hashlib.sha256(pinned_binary).hexdigest()))
    monkeypatch.setattr(scan.urllib.request, "urlopen",
                        lambda *a, **k: io.BytesIO(served))
    return dest


def test_install_accepts_only_the_pinned_release(tmp_path, monkeypatch):
    good = _archive(b"good")
    dest = _install_from(tmp_path, monkeypatch, good, good, b"good")
    assert scan.install() == str(dest)
    assert dest.read_bytes() == b"good"
    assert os.access(dest, os.X_OK)


@pytest.mark.parametrize("served, pinned_archive, pinned_binary, message", [
    # each case passes the other check, so each check is proven on its own
    (_archive(b"good") + b"x", _archive(b"good"), b"good", "archive"),
    (_archive(b"evil"), None, b"good", "binary"),
], ids=["archive", "binary"])
def test_install_rejects_a_tampered_download(
        tmp_path, monkeypatch, served, pinned_archive, pinned_binary, message):
    dest = _install_from(tmp_path, monkeypatch, served,
                         pinned_archive or served, pinned_binary)
    with pytest.raises(scan.ScannerError, match=message):
        scan.install()
    assert not dest.exists()
