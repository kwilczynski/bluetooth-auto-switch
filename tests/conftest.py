import re

import pytest

from bluetooth_auto_switch.config import Config, DeviceConfig


@pytest.fixture
def config_with_devices():
    default = DeviceConfig(
        alias="USB Audio",
        pattern=re.compile("USB Audio Pro 2"),
        volume=65,
    )
    devices = [
        DeviceConfig(
            alias="Sony XM5",
            pattern=re.compile("WH-1000XM5"),
            volume=80,
        ),
    ]
    return Config(default=default, devices=devices)
