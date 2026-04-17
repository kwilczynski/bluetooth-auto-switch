import time
from unittest.mock import MagicMock, patch

import pulsectl
import pytest

from bluetooth_auto_switch.state import VolumeState
from bluetooth_auto_switch.volume_monitor import VolumeMonitor
from tests.helpers import make_sink


def make_event(index, event_type="change", facility="sink"):
    event = MagicMock()
    event.index = index
    event.t = event_type
    event.facility = facility
    return event


@pytest.fixture
def volume_state(tmp_path):
    return VolumeState(tmp_path / "volumes.json")


@pytest.fixture
def mock_audio_switcher():
    switcher = MagicMock()
    switcher.last_switch_time = 0
    return switcher


@pytest.fixture
def volume_monitor(config_with_devices, volume_state, mock_audio_switcher):
    monitor = VolumeMonitor(config_with_devices, volume_state, mock_audio_switcher)
    monitor._pulse = MagicMock()
    monitor._active_sink = "bluez_output.xm5"
    return monitor


def fire_event(volume_monitor, event):
    with pytest.raises(pulsectl.PulseLoopStop):
        volume_monitor._on_event(event)
    volume_monitor._process_event()
    volume_monitor._flush_pending_save(force=True)


class TestProcessEvent:
    def test_saves_state_for_matching_device(self, volume_monitor, volume_state):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.75

        fire_event(volume_monitor, make_event(100))

        saved = volume_state.get_device("bluez_output.xm5")
        assert saved == {"volume": 75, "mute": False}

    def test_saves_state_for_default_device(self, volume_monitor, volume_state):
        sink = make_sink("alsa_output.usb", "USB Audio Pro 2", index=200, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.44

        fire_event(volume_monitor, make_event(200))

        saved = volume_state.get_device("alsa_output.usb")
        assert saved == {"volume": 44, "mute": False}

    def test_saves_mute_state(self, volume_monitor, volume_state):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=1)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.80

        fire_event(volume_monitor, make_event(100))

        saved = volume_state.get_device("bluez_output.xm5")
        assert saved == {"volume": 80, "mute": True}

    def test_ignores_non_configured_device(self, volume_monitor, volume_state):
        sink = make_sink("other_output", "Some Other Device", index=300)
        volume_monitor._pulse.sink_info.return_value = sink

        fire_event(volume_monitor, make_event(300))

        assert volume_state.get_device("other_output") is None

    def test_ignores_non_change_events(self, volume_monitor):
        event = make_event(100, event_type="new")
        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(event)
        volume_monitor._process_event()

        volume_monitor._pulse.sink_info.assert_not_called()

    def test_handles_missing_sink(self, volume_monitor, volume_state):
        volume_monitor._pulse.sink_info.side_effect = pulsectl.PulseIndexError

        fire_event(volume_monitor, make_event(999))

        assert volume_state.data == {}


class TestSkipUnchanged:
    def test_skips_save_if_unchanged(self, volume_monitor, volume_state):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.75

        fire_event(volume_monitor, make_event(100))
        assert volume_state.get_device("bluez_output.xm5") == {
            "volume": 75,
            "mute": False,
        }

        fire_event(volume_monitor, make_event(100))
        assert volume_monitor._pulse.sink_info.call_count == 2

    def test_saves_when_volume_changes(self, volume_monitor, volume_state):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.75

        fire_event(volume_monitor, make_event(100))
        assert volume_state.get_device("bluez_output.xm5")["volume"] == 75

        volume_monitor._pulse.volume_get_all_chans.return_value = 0.80
        fire_event(volume_monitor, make_event(100))
        assert volume_state.get_device("bluez_output.xm5")["volume"] == 80

    def test_saves_when_mute_changes(self, volume_monitor, volume_state):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.75

        fire_event(volume_monitor, make_event(100))
        assert volume_state.get_device("bluez_output.xm5")["mute"] is False

        sink.mute = 1
        fire_event(volume_monitor, make_event(100))
        assert volume_state.get_device("bluez_output.xm5")["mute"] is True


class TestDebounceWindow:
    def test_skips_events_during_debounce(
        self, volume_monitor, volume_state, mock_audio_switcher
    ):
        mock_audio_switcher.last_switch_time = time.monotonic()

        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.60

        fire_event(volume_monitor, make_event(100))

        assert volume_state.get_device("bluez_output.xm5") is None
        volume_monitor._pulse.sink_info.assert_not_called()

    def test_processes_events_after_debounce(
        self, volume_monitor, volume_state, mock_audio_switcher
    ):
        mock_audio_switcher.last_switch_time = time.monotonic() - 5.0

        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.60

        fire_event(volume_monitor, make_event(100))

        assert volume_state.get_device("bluez_output.xm5") == {
            "volume": 60,
            "mute": False,
        }


class TestSettleWindow:
    def test_buffers_save_until_settled(self, volume_monitor, volume_state):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.75

        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(make_event(100))
        volume_monitor._process_event()
        volume_monitor._flush_pending_save()

        assert volume_state.get_device("bluez_output.xm5") is None

    def test_saves_after_settle_period(self, volume_monitor, volume_state):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.75

        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(make_event(100))
        volume_monitor._process_event()

        volume_monitor._pending_save = (
            "bluez_output.xm5",
            "WH-1000XM5",
            75,
            False,
            time.monotonic() - 3.0,
        )
        volume_monitor._flush_pending_save()

        assert volume_state.get_device("bluez_output.xm5") == {
            "volume": 75,
            "mute": False,
        }

    def test_latest_value_wins(self, volume_monitor, volume_state):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink

        volume_monitor._pulse.volume_get_all_chans.return_value = 0.41
        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(make_event(100))
        volume_monitor._process_event()

        volume_monitor._pulse.volume_get_all_chans.return_value = 0.46
        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(make_event(100))
        volume_monitor._process_event()

        volume_monitor._flush_pending_save(force=True)

        assert volume_state.get_device("bluez_output.xm5") == {
            "volume": 46,
            "mute": False,
        }

    def test_force_flush_ignores_settle(self, volume_monitor, volume_state):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.60

        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(make_event(100))
        volume_monitor._process_event()
        volume_monitor._flush_pending_save(force=True)

        assert volume_state.get_device("bluez_output.xm5") == {
            "volume": 60,
            "mute": False,
        }


class TestServerEvent:
    def test_detects_default_sink_change(self, volume_monitor):
        usb_sink = make_sink("alsa_output.usb", "USB Audio Pro 2")
        volume_monitor._pulse.server_info.return_value = MagicMock(
            default_sink_name="alsa_output.usb"
        )
        volume_monitor._pulse.sink_list.return_value = [usb_sink]

        event = make_event(0, facility="server")
        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(event)
        volume_monitor._process_event()

        assert volume_monitor._active_sink == "alsa_output.usb"

    def test_ignores_same_default(self, volume_monitor):
        volume_monitor._pulse.server_info.return_value = MagicMock(
            default_sink_name="bluez_output.xm5"
        )

        event = make_event(0, facility="server")
        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(event)
        volume_monitor._process_event()

        volume_monitor._pulse.sink_list.assert_not_called()

    def test_ignores_unconfigured_sink(self, volume_monitor):
        unknown_sink = make_sink("hdmi_output.0", "HDMI Audio")
        volume_monitor._pulse.server_info.return_value = MagicMock(
            default_sink_name="hdmi_output.0"
        )
        volume_monitor._pulse.sink_list.return_value = [unknown_sink]

        event = make_event(0, facility="server")
        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(event)
        volume_monitor._process_event()

        assert volume_monitor._active_sink == "hdmi_output.0"

    def test_does_not_clobber_sink_event(self, volume_monitor, volume_state):
        sink = make_sink("bluez_output.xm5", "WH-1000XM5", index=100, mute=0)
        volume_monitor._pulse.sink_info.return_value = sink
        volume_monitor._pulse.volume_get_all_chans.return_value = 0.75
        volume_monitor._pulse.server_info.return_value = MagicMock(
            default_sink_name="bluez_output.xm5"
        )

        sink_event = make_event(100, facility="sink")
        server_event = make_event(0, facility="server")

        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(sink_event)
        with pytest.raises(pulsectl.PulseLoopStop):
            volume_monitor._on_event(server_event)
        volume_monitor._process_event()
        volume_monitor._flush_pending_save(force=True)

        saved = volume_state.get_device("bluez_output.xm5")
        assert saved == {"volume": 75, "mute": False}


class TestLifecycle:
    def test_start_creates_daemon_thread(self, volume_monitor):
        with patch("bluetooth_auto_switch.volume_monitor.pulsectl.Pulse"):
            volume_monitor.start()
            assert volume_monitor._thread is not None
            assert volume_monitor._thread.daemon is True
            assert volume_monitor._running is True
            volume_monitor.stop()

    def test_stop_sets_running_false(self, volume_monitor):
        volume_monitor._running = True
        volume_monitor._pulse = MagicMock()
        volume_monitor._thread = MagicMock()

        volume_monitor.stop()

        assert volume_monitor._running is False
        volume_monitor._pulse.close.assert_called_once()

    def test_reconnects_on_pulse_disconnect(
        self, config_with_devices, volume_state, mock_audio_switcher
    ):
        monitor = VolumeMonitor(config_with_devices, volume_state, mock_audio_switcher)
        monitor._running = True
        call_count = 0

        def fake_pulse(name):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise pulsectl.PulseDisconnected
            monitor._running = False
            raise pulsectl.PulseDisconnected

        with (
            patch(
                "bluetooth_auto_switch.volume_monitor.pulsectl.Pulse",
                side_effect=fake_pulse,
            ),
            patch("bluetooth_auto_switch.volume_monitor.time.sleep") as mock_sleep,
        ):
            monitor._run()

        assert call_count == 2
        mock_sleep.assert_called_once_with(2)
