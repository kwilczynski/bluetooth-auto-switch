import os
import re
import tomllib
from pathlib import Path

from bluetooth_auto_switch.exceptions import ConfigError

XDG_STATE_HOME = Path(
    os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")
)

DEFAULT_STATE_PATH = XDG_STATE_HOME / "bluetooth-auto-switch" / "volumes.json"


class DeviceConfig:
    def __init__(self, pattern, alias=None, volume=None, mute=None):
        self.alias = alias
        self.pattern = pattern
        self.volume = volume
        self.mute = mute


class StartupConfig:
    def __init__(self, set_volume=False, set_default=False):
        self.set_volume = set_volume
        self.set_default = set_default


class AudioConfig:
    def __init__(self, move_streams=False):
        self.move_streams = move_streams


class Config:
    def __init__(
        self,
        default,
        debug=False,
        startup=None,
        audio=None,
        devices=None,
        state_path=None,
    ):
        self.default = default
        self.debug = debug
        self.startup = startup or StartupConfig()
        self.audio = audio or AudioConfig()
        self.devices = devices or []
        self.state_path = state_path or DEFAULT_STATE_PATH

    @classmethod
    def from_file(cls, path):
        config_path = Path(path)
        if not config_path.exists():
            raise FileNotFoundError(f"Config file not found: {config_path}")

        with open(config_path, "rb") as config_file:
            contents = tomllib.load(config_file)

        if "default" not in contents:
            raise ConfigError("Config must have a [default] section")

        debug = contents.get("debug", False)

        startup_section = contents.get("startup", {})
        startup = StartupConfig(
            set_volume=startup_section.get("set_volume", False),
            set_default=startup_section.get("set_default", False),
        )

        default = _parse_device(contents["default"], label="default")
        devices = [
            _parse_device(device, label=f"device-{index}")
            for index, device in enumerate(contents.get("devices", []))
        ]

        audio_section = contents.get("audio", {})
        audio = AudioConfig(
            move_streams=audio_section.get("move_streams", False),
        )

        state_path = Path(contents["state_path"]) if "state_path" in contents else None

        return cls(
            default=default,
            debug=debug,
            startup=startup,
            audio=audio,
            devices=devices,
            state_path=state_path,
        )


def _parse_device(definition, label):
    alias = definition.get("alias")
    pattern_string = definition.get("pattern")
    if not pattern_string:
        raise ConfigError(f"Device '{alias or label}' is missing 'pattern'")
    try:
        pattern = re.compile(pattern_string)
    except re.error as e:
        raise ConfigError(
            f"Device '{alias or label}' has invalid regex pattern: {e}"
        ) from e

    volume = definition.get("volume")
    if volume is not None and not 0 <= volume <= 100:
        raise ConfigError(f"Device '{alias or label}' volume must be between 0 and 100")

    mute = definition.get("mute")

    return DeviceConfig(
        alias=alias,
        pattern=pattern,
        volume=volume,
        mute=mute,
    )
