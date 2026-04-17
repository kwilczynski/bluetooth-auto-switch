import re
from unittest.mock import MagicMock, patch

import pytest

from bluetooth_auto_switch.config import Config, DeviceConfig, StartupConfig
from bluetooth_auto_switch.service import Service


@pytest.fixture
def config():
    return Config(
        default=DeviceConfig(alias="USB", pattern=re.compile("USB Audio"), volume=65),
        devices=[
            DeviceConfig(alias="Sony XM5", pattern=re.compile("WH-1000XM5"), volume=80),
        ],
    )


@pytest.fixture
def service(config, tmp_path):
    config.state_path = tmp_path / "volumes.json"
    with (
        patch("bluetooth_auto_switch.service.AudioSwitcher"),
        patch("bluetooth_auto_switch.service.BluetoothMonitor"),
        patch("bluetooth_auto_switch.service.VolumeMonitor"),
    ):
        service = Service(config)
        service._audio_switcher = MagicMock()
        return service


class TestInitializeActiveSink:
    def test_finds_bluetooth_device(self, service):
        sink = MagicMock()
        sink.description = "WH-1000XM5"
        service._audio_switcher.set_active_sink.side_effect = [sink]

        service._initialize_active_sink()

        service._audio_switcher.set_active_sink.assert_called_once_with(
            service.config.devices[0]
        )

    def test_falls_back_to_default(self, service):
        default_sink = MagicMock()
        default_sink.description = "USB Audio Pro 2"
        service._audio_switcher.set_active_sink.side_effect = [None, default_sink]

        service._initialize_active_sink()

        assert service._audio_switcher.set_active_sink.call_count == 2
        service._audio_switcher.set_active_sink.assert_any_call(service.config.default)

    def test_no_match_at_all(self, service):
        service._audio_switcher.set_active_sink.return_value = None

        service._initialize_active_sink()

        service._audio_switcher.set_volume.assert_not_called()
        service._audio_switcher.pulse.default_set.assert_not_called()


class TestApplyStartup:
    def test_defaults_do_nothing(self, service):
        sink = MagicMock()
        device = service.config.devices[0]

        service._apply_startup(device, sink)

        service._audio_switcher.switch_to.assert_not_called()
        service._audio_switcher.set_volume.assert_not_called()

    def test_set_default_only(self, service):
        service.config.startup = StartupConfig(set_default=True)
        sink = MagicMock()
        device = service.config.devices[0]

        service._apply_startup(device, sink)

        service._audio_switcher.pulse.default_set.assert_called_once_with(sink)
        service._audio_switcher.set_volume.assert_not_called()

    def test_set_volume_only(self, service):
        service.config.startup = StartupConfig(set_volume=True)
        sink = MagicMock()
        device = service.config.devices[0]

        service._apply_startup(device, sink)

        service._audio_switcher.switch_to.assert_not_called()
        service._audio_switcher.set_volume.assert_called_once_with(device)

    def test_both_flags(self, service):
        service.config.startup = StartupConfig(set_volume=True, set_default=True)
        sink = MagicMock()
        device = service.config.devices[0]

        service._apply_startup(device, sink)

        service._audio_switcher.pulse.default_set.assert_called_once_with(sink)
        service._audio_switcher.set_volume.assert_called_once_with(device)
