"""What a fresh install gets: generic presets, no local server, no fallback rule, settings read from config.yaml."""
import importlib.util
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "dashboard" / "plugin_api.py"


def load(tmp_path, monkeypatch, config: str = ""):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("WORKFLOWS_NO_AUTOSTART", "1")
    monkeypatch.delenv("WORKFLOWS_MEDIA_ROOT", raising=False)
    if config:
        (tmp_path / "config.yaml").write_text(config, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("wf_public_under_test", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["wf_public_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_fresh_store_gets_generic_presets_that_use_the_profile_default(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch)
    store = mod.Store(tmp_path / "wf.sqlite")
    mod.seed_presets(store)
    names = sorted(t["name"] for t in store.all("templates"))
    assert names == ["Build & Review", "Build & Two Reviews", "Quick Fix"]
    for t in store.all("templates"):
        assert {s["who"] for s in t["steps"]} == {mod.DEFAULT_MODEL} and t["fixer"] == mod.DEFAULT_MODEL
        assert t.get("mode", "code") == "code"
    text = repr(store.all("templates")).lower()
    for word in ("qwen", "deepseek", "codex", "mac", "astra"):
        assert word not in text


def test_without_settings_nothing_is_local_and_claude_code_runs_on_the_profile_default(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch)
    assert mod.mac_mode("mac-qwen/qwen3.8-flash-next") is None          # no local server configured
    assert mod.mac_gate_url() is None
    assert mod.split_who("claude-code") == ("", "")                      # the profile's default model
    assert mod.step_effort("qwen3.8-flash-next") == ""
    assert mod.media_root() == Path.home() / "Videos" / "Hermes Workflows"
    rules = mod.mac_rules()
    assert "RENDERING RULES" in rules and "this profile's own image/video skills" in rules


def test_the_fallback_rule_is_off_unless_turned_on(tmp_path, monkeypatch):
    cfg = "fallback_providers:\n  - provider: openrouter\n    model: x\n"
    mod = load(tmp_path, monkeypatch, cfg)
    sent = []
    monkeypatch.setattr(mod.HermesAPI, "_chat_stream", lambda self, p, s, b, d=None, on_run=None:
                        sent.append(b) or {"status": "completed", "message": {"content": "ok"}})
    api = mod.HermesAPI()
    assert api.chat("default", "s1", "hi", mod.DEFAULT_MODEL) == "ok"     # runs: the rule is off
    (tmp_path / "config.yaml").write_text(cfg + "plugins:\n  entries:\n    workflows:\n      settings:\n"
                                          "        block_fallback: true\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="fallback"):
        api.chat("default", "s1", "hi", mod.DEFAULT_MODEL)
    assert len(sent) == 1


def test_settings_come_from_config_yaml_profile_first_and_wrong_types_are_ignored(tmp_path, monkeypatch):
    root = ("plugins:\n  entries:\n    workflows:\n      settings:\n"
            "        local_providers: [lab]\n        local_parallel: 3\n        local_one_at_a_time: [big]\n"
            "        local_model_groups: {70b: big}\n        claude_code_host: lab/small-1\n"
            "        step_effort: {small-1: medium, odd: banana}\n        media_folder: 'D:/renders'\n"
            "        local_status_url: http://lab:9/status\n        block_fallback: 'yes'\n")
    mod = load(tmp_path, monkeypatch, root)
    assert mod.mac_mode("lab/small-1") == "small-1" and mod.mac_mode("custom:lab/llama-70b") == "big"
    assert mod.mac_mode("openai-codex/x") is None
    assert mod.local_cap("big") == 1 and mod.local_cap("small-1") == 3
    assert mod.split_who("claude-code") == ("lab", "small-1")
    assert mod.step_effort("small-1") == "medium" and mod.step_effort("odd") == ""    # unknown effort ignored
    assert mod.mac_gate_url() == "http://lab:9/status"
    assert mod.media_root() == Path("D:/renders")
    assert mod.wf_setting("block_fallback", False) is False                          # a string is not a bool
    named = tmp_path / "profiles" / "work"
    named.mkdir(parents=True)
    (named / "config.yaml").write_text("plugins:\n  entries:\n    workflows:\n      settings:\n"
                                       "        local_parallel: 2\n", encoding="utf-8")
    assert mod.wf_setting("local_parallel", 4, "work") == 2
    assert mod.wf_setting("local_one_at_a_time", [], "work") == ["big"]              # falls back to the root home


def test_media_rules_name_the_configured_skills_with_their_folders(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch, "plugins:\n  entries:\n    workflows:\n      settings:\n"
                                      "        media_skills: [my-image, missing]\n"
                                      "        media_rules: Render on the studio box only.\n")
    skill = tmp_path / "skills" / "creative" / "my-image"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("# s\n", encoding="utf-8")
    rules = mod.mac_rules()
    assert f"`my-image`: {skill}" in rules and "`missing`" in rules and "Render on the studio box only." in rules
