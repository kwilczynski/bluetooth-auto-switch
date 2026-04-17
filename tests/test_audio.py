import re
import subprocess
from unittest.mock import MagicMock, patch

import pulsectl
import pytest

from bluetooth_auto_switch.audio import AudioSwitcher
from bluetooth_auto_switch.config import DeviceConfig
from bluetooth_auto_switch.exceptions import SinkNotFoundError
from bluetooth_auto_switch.state import VolumeState
from tests.helpers import make_sink


@pytest.fixture
def mock_pulse():
    with patch("bluetooth_auto_switch.audio.pulsectl.Pulse") as mock_class:
        mock_instance = MagicMock()
        mock_class.return_value = mock_instance
        yield mock_instance


@pytest.fixture
def mock_subprocess():
    with patch("bluetooth_auto_switch.audio.subprocess.run") as mock_run:
        yield mock_run


@pytest.fixture
def audio_switcher(mock_pulse, tmp_path):
    state = VolumeState(tmp_path / "volumes.json")
    return AudioSwitcher(state)


class TestFindSink:
    def test_by_pattern(self, audio_switcher, mock_pulse):
        usb_sink = make_sink("alsa_output.usb", "USB Audio Pro 2")
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [usb_sink, bluetooth_sink]

        result = audio_switcher.find_sink_by_pattern(re.compile("WH-1000XM5"))
        assert result == bluetooth_sink

    def test_no_match(self, audio_switcher, mock_pulse):
        usb_sink = make_sink("alsa_output.usb", "USB Audio Pro 2")
        mock_pulse.sink_list.return_value = [usb_sink]

        result = audio_switcher.find_sink_by_pattern(re.compile("WH-1000XM5"))
        assert result is None


class TestClose:
    def test_closes_pulse_connection(self, audio_switcher, mock_pulse):
        audio_switcher.close()
        mock_pulse.close.assert_called_once()


class TestReconnect:
    def test_creates_new_pulse_connection(self, audio_switcher, mock_pulse):
        old_pulse = audio_switcher.pulse
        new_pulse = MagicMock()
        with patch(
            "bluetooth_auto_switch.audio.pulsectl.Pulse", return_value=new_pulse
        ):
            audio_switcher.reconnect()
        old_pulse.close.assert_called_once()
        assert audio_switcher.pulse is new_pulse

    def test_survives_close_failure(self, audio_switcher, mock_pulse):
        mock_pulse.close.side_effect = pulsectl.PulseError("already closed")
        new_pulse = MagicMock()
        with patch(
            "bluetooth_auto_switch.audio.pulsectl.Pulse", return_value=new_pulse
        ):
            audio_switcher.reconnect()
        assert audio_switcher.pulse is new_pulse


class TestSetActiveSink:
    def test_returns_matching_sink(self, audio_switcher, mock_pulse):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        result = audio_switcher.set_active_sink(device)

        assert result == bluetooth_sink

    def test_returns_none_when_no_match(self, audio_switcher, mock_pulse):
        mock_pulse.sink_list.return_value = []

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        result = audio_switcher.set_active_sink(device)

        assert result is None

    def test_does_not_set_default_sink(self, audio_switcher, mock_pulse):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        audio_switcher.set_active_sink(device)

        mock_pulse.default_set.assert_not_called()

    def test_does_not_update_last_switch_time(self, audio_switcher, mock_pulse):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        audio_switcher.set_active_sink(device)

        assert audio_switcher.last_switch_time == 0


class TestSwitchTo:
    def test_sets_default_sink(self, audio_switcher, mock_pulse, mock_subprocess):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]

        device = DeviceConfig(
            alias="Sony XM5", pattern=re.compile("WH-1000XM5"), volume=80, mute=False
        )
        audio_switcher.switch_to(device)

        mock_pulse.default_set.assert_called_once_with(bluetooth_sink)
        mock_subprocess.assert_not_called()

    def test_no_matching_sink(self, audio_switcher, mock_pulse):
        mock_pulse.sink_list.return_value = []

        device = DeviceConfig(alias="Sony XM5", pattern=re.compile("WH-1000XM5"))
        with pytest.raises(SinkNotFoundError):
            audio_switcher.switch_to(device)

    def test_uses_preresolved_sink(self, audio_switcher, mock_pulse, mock_subprocess):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))

        audio_switcher.switch_to(device, sink=sink)

        mock_pulse.sink_list.assert_not_called()
        mock_pulse.default_set.assert_called_once_with(sink)

    def test_moves_streams_when_enabled(self, mock_pulse, tmp_path):
        from bluetooth_auto_switch.config import AudioConfig

        state = VolumeState(tmp_path / "volumes.json")
        switcher = AudioSwitcher(state, AudioConfig(move_streams=True))

        sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [sink]

        stream = MagicMock()
        stream.index = 42
        mock_pulse.sink_input_list.return_value = [stream]

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        switcher.switch_to(device)

        mock_pulse.sink_input_move.assert_called_once_with(42, sink.index)

    def test_does_not_move_streams_when_disabled(self, audio_switcher, mock_pulse):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [sink]

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        audio_switcher.switch_to(device)

        mock_pulse.sink_input_list.assert_not_called()

    def test_move_stream_failure_logged(self, mock_pulse, tmp_path):
        from bluetooth_auto_switch.config import AudioConfig

        state = VolumeState(tmp_path / "volumes.json")
        switcher = AudioSwitcher(state, AudioConfig(move_streams=True))

        sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [sink]

        stream = MagicMock()
        stream.index = 42
        mock_pulse.sink_input_list.return_value = [stream]
        mock_pulse.sink_input_move.side_effect = pulsectl.PulseError("gone")

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        switcher.switch_to(device)

        mock_pulse.sink_input_move.assert_called_once()


class TestSwitchToTracking:
    def test_updates_last_switch_time(self, audio_switcher, mock_pulse):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        audio_switcher.switch_to(device)

        assert audio_switcher.last_switch_time > 0

    def test_mark_switching_updates_last_switch_time(self, audio_switcher):
        assert audio_switcher.last_switch_time == 0
        audio_switcher.mark_switching()
        assert audio_switcher.last_switch_time > 0

    def test_set_volume_does_not_update_last_switch_time(
        self, audio_switcher, mock_pulse, mock_subprocess
    ):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        audio_switcher.set_volume(device)

        assert audio_switcher.last_switch_time == 0


class TestApplyVolume:
    def test_with_config_volume(self, audio_switcher, mock_pulse, mock_subprocess):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]

        device = DeviceConfig(
            alias="Sony XM5", pattern=re.compile("WH-1000XM5"), volume=80, mute=False
        )
        audio_switcher.set_volume(device)

        assert mock_subprocess.call_count == 2
        mock_subprocess.assert_any_call(
            ["wpctl", "set-volume", "42", str(round(80 / 100, 2))],
            check=True,
            capture_output=True,
        )
        mock_subprocess.assert_any_call(
            ["wpctl", "set-mute", "42", "0"], check=True, capture_output=True
        )

    def test_with_saved_volume_no_config(
        self, audio_switcher, mock_pulse, mock_subprocess
    ):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]

        audio_switcher.state.save_device("bluez_output.xm5", 72, True)

        device = DeviceConfig(alias="Sony XM5", pattern=re.compile("WH-1000XM5"))
        audio_switcher.set_volume(device)

        assert mock_subprocess.call_count == 2
        mock_subprocess.assert_any_call(
            ["wpctl", "set-volume", "42", str(round(72 / 100, 2))],
            check=True,
            capture_output=True,
        )
        mock_subprocess.assert_any_call(
            ["wpctl", "set-mute", "42", "1"], check=True, capture_output=True
        )

    def test_config_volume_overrides_saved(
        self, audio_switcher, mock_pulse, mock_subprocess
    ):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]

        audio_switcher.state.save_device("bluez_output.xm5", 30, True)

        device = DeviceConfig(
            alias="Sony XM5", pattern=re.compile("WH-1000XM5"), volume=80, mute=False
        )
        audio_switcher.set_volume(device)

        assert mock_subprocess.call_count == 2
        mock_subprocess.assert_any_call(
            ["wpctl", "set-volume", "42", str(round(80 / 100, 2))],
            check=True,
            capture_output=True,
        )
        mock_subprocess.assert_any_call(
            ["wpctl", "set-mute", "42", "0"], check=True, capture_output=True
        )

    def test_sink_not_found_skips_wpctl(
        self, audio_switcher, mock_pulse, mock_subprocess
    ):
        mock_pulse.sink_list.return_value = []

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        audio_switcher.set_volume(device)

        mock_subprocess.assert_not_called()

    def test_missing_object_id(self, audio_switcher, mock_pulse, mock_subprocess):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        sink.proplist = {}
        mock_pulse.sink_list.return_value = [sink]

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        audio_switcher.set_volume(device)

        mock_subprocess.assert_not_called()

    def test_no_volume_no_saved_state(
        self, audio_switcher, mock_pulse, mock_subprocess
    ):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        audio_switcher.set_volume(device)

        mock_subprocess.assert_not_called()

    def test_wpctl_failure_does_not_raise(
        self, audio_switcher, mock_pulse, mock_subprocess
    ):
        bluetooth_sink = make_sink("bluez_output.xm5", "WH-1000XM5")
        mock_pulse.sink_list.return_value = [bluetooth_sink]
        mock_subprocess.side_effect = subprocess.CalledProcessError(
            returncode=1, cmd=["wpctl"], stderr=b"no such node"
        )

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        audio_switcher.set_volume(device)
