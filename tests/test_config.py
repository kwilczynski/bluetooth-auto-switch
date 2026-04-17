from pathlib import Path

import pytest

from bluetooth_auto_switch.config import DEFAULT_STATE_PATH, Config
from bluetooth_auto_switch.exceptions import ConfigError


class TestLoadConfig:
    def test_valid_config(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
alias = "USB Audio"
pattern = "USB Audio Pro 2"
volume = 65

[[devices]]
alias = "Sony XM5"
pattern = "WH-1000XM5"
volume = 80
mute = false

[[devices]]
alias = "Audio-Technica"
pattern = "ATH-HL7BT"
""")
        result = Config.from_file(config_file)

        assert result.default.alias == "USB Audio"
        assert result.default.pattern.pattern == "USB Audio Pro 2"
        assert result.default.volume == 65
        assert result.default.mute is None

        assert len(result.devices) == 2
        assert result.devices[0].alias == "Sony XM5"
        assert result.devices[0].volume == 80
        assert result.devices[0].mute is False
        assert result.devices[1].alias == "Audio-Technica"
        assert result.devices[1].volume is None
        assert result.devices[1].mute is None

    def test_missing_file(self):
        with pytest.raises(FileNotFoundError):
            Config.from_file("/nonexistent/config.toml")

    def test_missing_default_section(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[[devices]]
alias = "test"
pattern = "test"
""")
        with pytest.raises(ConfigError, match="must have a \\[default\\] section"):
            Config.from_file(config_file)

    def test_missing_pattern(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
alias = "USB Audio"
""")
        with pytest.raises(ConfigError, match="missing 'pattern'"):
            Config.from_file(config_file)

    def test_invalid_regex(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
alias = "USB Audio"
pattern = "[invalid"
""")
        with pytest.raises(ConfigError, match="invalid regex"):
            Config.from_file(config_file)

    def test_no_devices(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
alias = "USB Audio"
pattern = "USB Audio"
""")
        result = Config.from_file(config_file)
        assert result.devices == []

    def test_alias_is_optional(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
pattern = "USB Audio"

[[devices]]
pattern = "WH-1000XM5"
""")
        result = Config.from_file(config_file)
        assert result.default.alias is None
        assert result.devices[0].alias is None

    def test_alias_as_override(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
pattern = "USB Audio"

[[devices]]
alias = "Sony XM5"
pattern = "WH-1000XM5"
""")
        result = Config.from_file(config_file)
        assert result.default.alias is None
        assert result.devices[0].alias == "Sony XM5"


class TestRegexPatternMatching:
    def test_pattern_matching(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
alias = "USB Audio"
pattern = "USB Audio Pro [23]$"

[[devices]]
alias = "Sony"
pattern = "WH-1000XM[35]"
""")
        result = Config.from_file(config_file)

        assert result.default.pattern.search("USB Audio Pro 2")
        assert result.default.pattern.search("USB Audio Pro 3")
        assert not result.default.pattern.search("USB Audio Pro 1")

        assert result.devices[0].pattern.search("WH-1000XM5")
        assert result.devices[0].pattern.search("WH-1000XM3")
        assert not result.devices[0].pattern.search("WH-1000XM4")


class TestStatePath:
    def test_custom_state_path(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
state_path = "/tmp/test-volumes.json"

[default]
alias = "USB Audio"
pattern = "USB Audio"
""")
        result = Config.from_file(config_file)
        assert result.state_path == Path("/tmp/test-volumes.json")

    def test_default_state_path(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
alias = "USB Audio"
pattern = "USB Audio"
""")
        result = Config.from_file(config_file)
        assert result.state_path == DEFAULT_STATE_PATH


class TestAudio:
    def test_defaults_when_section_missing(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
pattern = "USB Audio"
""")
        result = Config.from_file(config_file)
        assert result.audio.move_streams is False

    def test_parses_move_streams(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[audio]
move_streams = true

[default]
pattern = "USB Audio"
""")
        result = Config.from_file(config_file)
        assert result.audio.move_streams is True


class TestStartup:
    def test_defaults_when_section_missing(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
pattern = "USB Audio"
""")
        result = Config.from_file(config_file)
        assert result.startup.set_volume is False
        assert result.startup.set_default is False

    def test_parses_set_volume(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[startup]
set_volume = true

[default]
pattern = "USB Audio"
""")
        result = Config.from_file(config_file)
        assert result.startup.set_volume is True
        assert result.startup.set_default is False

    def test_parses_set_default(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[startup]
set_default = true

[default]
pattern = "USB Audio"
""")
        result = Config.from_file(config_file)
        assert result.startup.set_volume is False
        assert result.startup.set_default is True

    def test_parses_both(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[startup]
set_volume = true
set_default = true

[default]
pattern = "USB Audio"
""")
        result = Config.from_file(config_file)
        assert result.startup.set_volume is True
        assert result.startup.set_default is True


class TestVolumeValidation:
    def test_valid_volume(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
alias = "USB Audio"
pattern = "USB Audio"
volume = 0
""")
        result = Config.from_file(config_file)
        assert result.default.volume == 0

    def test_volume_at_max(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
alias = "USB Audio"
pattern = "USB Audio"
volume = 100
""")
        result = Config.from_file(config_file)
        assert result.default.volume == 100

    def test_volume_too_high(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
alias = "USB Audio"
pattern = "USB Audio"
volume = 101
""")
        with pytest.raises(ConfigError, match="between 0 and 100"):
            Config.from_file(config_file)

    def test_volume_negative(self, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text("""
[default]
alias = "USB Audio"
pattern = "USB Audio"
volume = -1
""")
        with pytest.raises(ConfigError, match="between 0 and 100"):
            Config.from_file(config_file)
