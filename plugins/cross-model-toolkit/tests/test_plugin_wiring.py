"""What a stranger installs: the plugin must not depend on the maintainer's machine,
and the places that repeat a value must agree."""

import json
import pathlib
import re

PLUGIN = pathlib.Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]
PAL = json.loads((PLUGIN / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["pal"]
MANIFEST = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))


def test_the_plugin_starts_the_guard():
    assert PAL["args"][-1] == "${CLAUDE_PLUGIN_ROOT}/scripts/pal_guarded_server.py"
    assert PAL["env"]["PAL_STATE_DIR"] == "${CLAUDE_PLUGIN_DATA}"


def test_no_paths_from_the_maintainers_machine():
    files = [REPO / "README.md", PLUGIN / ".mcp.json", *PLUGIN.glob("scripts/*.py"),
             *PLUGIN.glob("skills/*/SKILL.md"), *PLUGIN.glob("references/*.md")]
    for path in files:
        assert not re.search(r"/Users/|/home/", path.read_text(encoding="utf-8")), path


def test_every_setting_used_exists_and_has_a_value_out_of_the_box():
    used = set(re.findall(r"\$\{user_config\.(\w+)\}", json.dumps(PAL)))
    for key in used:
        option = MANIFEST["userConfig"][key]
        assert option.get("required") or "default" in option, key


def test_readme_downloads_the_same_fork_the_plugin_runs():
    (pin,) = set(re.findall(r"\.git@([0-9a-f]{40})", PAL["args"][1]))
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert set(re.findall(r"\.git@([0-9a-f]{40})", readme)) == {pin}
    assert PAL["env"]["PAL_FORK_COMMIT"] == pin


def test_readme_counts_the_reasoning_models_right():
    registry = json.loads((PLUGIN / "config" / "pal_openrouter_models.json")
                          .read_text(encoding="utf-8"))["models"]
    flagged = {m["model_name"] for m in registry if m.get("supports_extended_thinking")}
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    section = readme.split("By default **", 1)[1]
    assert int(section.split(" ", 1)[0]) == len(flagged)
    assert set(re.findall(r"`([\w.-]+/[\w.-]+)`", section.split("every other model")[0])) == flagged
