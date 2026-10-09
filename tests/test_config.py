from webai_bridge.core.config import Config, load_config


def test_defaults_when_no_config_file(tmp_path):
    config = load_config(tmp_path)
    assert config == Config()
    assert config.context.selectors == ("manual", "git_changed")
    assert config.context.max_tokens == 24000
    assert config.safety.max_file_kb == 512
    assert config.safety.max_actions == 20


def test_values_from_file_override_defaults(tmp_path):
    (tmp_path / ".webai").mkdir()
    (tmp_path / ".webai" / "config.toml").write_text(
        '[context]\nselectors = ["manual"]\nmax_tokens = 1000\nskills = ["skills/a.md"]\n\n'
        '[safety]\nprotected = ["secrets/**"]\nmax_actions = 5\n\n'
        '[local_llm]\nenabled = false\n',
        encoding="utf-8",
    )
    config = load_config(tmp_path)
    assert config.context.selectors == ("manual",)
    assert config.context.max_tokens == 1000
    assert config.context.skills == ("skills/a.md",)
    assert config.safety.protected == ("secrets/**",)
    assert config.safety.max_actions == 5
    assert config.safety.max_file_kb == 512
