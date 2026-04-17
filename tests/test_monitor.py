import asyncio
import re
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pulsectl
import pytest
from dbus_next import MessageType, Variant

from bluetooth_auto_switch.config import AudioConfig, Config, DeviceConfig
from bluetooth_auto_switch.exceptions import SinkNotFoundError
from bluetooth_auto_switch.monitor import (
    CONNECTED_PROPERTY,
    DEVICE_INTERFACE,
    MPRIS_PLAYER_INTERFACE,
    PROPERTIES_CHANGED_SIGNAL,
    BluetoothMonitor,
)


def make_dbus_message(
    interface=DEVICE_INTERFACE,
    connected=True,
    member=PROPERTIES_CHANGED_SIGNAL,
    message_type=MessageType.SIGNAL,
    path="/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF",
):
    message = MagicMock()
    message.message_type = message_type
    message.member = member
    message.path = path
    message.body = [
        interface,
        {CONNECTED_PROPERTY: Variant("b", connected)},
        [],
    ]
    return message


@pytest.fixture
def mock_audio_switcher():
    switcher = MagicMock()
    switcher.find_sink_by_pattern.return_value = MagicMock()
    return switcher


@pytest.fixture
def monitor(config_with_devices, mock_audio_switcher):
    return BluetoothMonitor(config_with_devices, mock_audio_switcher)


class TestHandleMessage:
    def test_ignores_non_signal(self, monitor):
        message = make_dbus_message(message_type=MessageType.METHOD_CALL)
        with patch("bluetooth_auto_switch.monitor.asyncio") as mock_asyncio:
            monitor._handle_message(message)
            mock_asyncio.ensure_future.assert_not_called()

    def test_ignores_wrong_member(self, monitor):
        message = make_dbus_message(member="SomeOtherSignal")
        with patch("bluetooth_auto_switch.monitor.asyncio") as mock_asyncio:
            monitor._handle_message(message)
            mock_asyncio.ensure_future.assert_not_called()

    def test_ignores_wrong_interface(self, monitor):
        message = make_dbus_message(interface="org.bluez.Adapter1")
        with patch("bluetooth_auto_switch.monitor.asyncio") as mock_asyncio:
            monitor._handle_message(message)
            mock_asyncio.ensure_future.assert_not_called()

    def test_ignores_short_body(self, monitor):
        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = PROPERTIES_CHANGED_SIGNAL
        message.body = [DEVICE_INTERFACE]
        with patch("bluetooth_auto_switch.monitor.asyncio") as mock_asyncio:
            monitor._handle_message(message)
            mock_asyncio.ensure_future.assert_not_called()

    def test_ignores_no_connected_property(self, monitor):
        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = PROPERTIES_CHANGED_SIGNAL
        message.body = [DEVICE_INTERFACE, {"RSSI": Variant("n", -50)}, []]
        with patch("bluetooth_auto_switch.monitor.asyncio") as mock_asyncio:
            monitor._handle_message(message)
            mock_asyncio.ensure_future.assert_not_called()

    def test_dispatches_on_connect(self, monitor):
        message = make_dbus_message(connected=True)
        with patch(
            "bluetooth_auto_switch.monitor.asyncio.ensure_future"
        ) as mock_ensure:
            mock_task = MagicMock()
            mock_ensure.side_effect = lambda coro: (coro.close(), mock_task)[1]
            monitor._handle_message(message)
            mock_ensure.assert_called_once()
            mock_task.add_done_callback.assert_called_once()

    def test_dispatches_on_disconnect(self, monitor):
        message = make_dbus_message(connected=False)
        with patch(
            "bluetooth_auto_switch.monitor.asyncio.ensure_future"
        ) as mock_ensure:
            mock_task = MagicMock()
            mock_ensure.side_effect = lambda coro: (coro.close(), mock_task)[1]
            monitor._handle_message(message)
            mock_ensure.assert_called_once()
            mock_task.add_done_callback.assert_called_once()


class TestSwitchToBluetooth:
    @pytest.fixture(autouse=True)
    def _no_sleep(self):
        with patch("bluetooth_auto_switch.monitor.asyncio.sleep", new=AsyncMock()):
            yield

    def test_switches_to_first_matching_device(self, monitor, mock_audio_switcher):
        result = asyncio.run(monitor._switch_to_bluetooth("WH-1000XM5"))

        mock_audio_switcher.switch_to.assert_called_once()
        assert result is not None

    def test_no_matching_sink(self, monitor, mock_audio_switcher):
        mock_audio_switcher.find_sink_by_pattern.return_value = None

        result = asyncio.run(monitor._switch_to_bluetooth("WH-1000XM5"))

        mock_audio_switcher.switch_to.assert_not_called()
        assert result is None

    def test_retries_until_sink_appears(self, monitor, mock_audio_switcher):
        sink = MagicMock()
        mock_audio_switcher.find_sink_by_pattern.side_effect = [None, None, sink]

        result = asyncio.run(monitor._switch_to_bluetooth("WH-1000XM5"))

        mock_audio_switcher.switch_to.assert_called_once()
        assert result is not None

    def test_exhausts_all_sink_retry_attempts(self, monitor, mock_audio_switcher):
        mock_audio_switcher.find_sink_by_pattern.return_value = None

        result = asyncio.run(monitor._switch_to_bluetooth("WH-1000XM5"))

        mock_audio_switcher.switch_to.assert_not_called()
        assert result is None

    def test_unknown_alias_not_in_config(self, monitor, mock_audio_switcher):
        result = asyncio.run(monitor._switch_to_bluetooth("Some Random Speaker"))

        mock_audio_switcher.find_sink_by_pattern.assert_not_called()
        mock_audio_switcher.switch_to.assert_not_called()
        assert result is None

    def test_resolves_correct_device_by_alias(self, mock_audio_switcher):
        first = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        second = DeviceConfig(pattern=re.compile("AirPods"), volume=50)
        config = Config(
            default=DeviceConfig(pattern=re.compile("USB Audio")),
            devices=[first, second],
        )
        monitor = BluetoothMonitor(config, mock_audio_switcher)
        sink = mock_audio_switcher.find_sink_by_pattern.return_value

        result = asyncio.run(monitor._switch_to_bluetooth("AirPods"))

        mock_audio_switcher.switch_to.assert_called_once_with(second, sink=sink)
        assert result is second


class TestDisplayNameResolution:
    @pytest.fixture(autouse=True)
    def _no_sleep(self):
        with patch("bluetooth_auto_switch.monitor.asyncio.sleep", new=AsyncMock()):
            yield

    def test_config_alias_overrides_bluez_alias(self, mock_audio_switcher):
        device = DeviceConfig(
            alias="My Headphones",
            pattern=re.compile("WH-1000XM5"),
            volume=80,
        )
        config = Config(
            default=DeviceConfig(pattern=re.compile("USB Audio")),
            devices=[device],
        )
        monitor = BluetoothMonitor(config, mock_audio_switcher)
        result = asyncio.run(monitor._switch_to_bluetooth("WH-1000XM5"))
        assert result.alias == "My Headphones"

    def test_bluez_alias_used_when_config_alias_unset(self, mock_audio_switcher):
        device = DeviceConfig(
            pattern=re.compile("WH-1000XM5"),
            volume=80,
        )
        config = Config(
            default=DeviceConfig(pattern=re.compile("USB Audio")),
            devices=[device],
        )
        monitor = BluetoothMonitor(config, mock_audio_switcher)
        result = asyncio.run(monitor._switch_to_bluetooth("WH-1000XM5"))
        assert result.alias is None


class TestSwitchToDefault:
    def test_switches_to_default(self, monitor, mock_audio_switcher):
        sink = MagicMock()
        mock_audio_switcher.find_sink_by_pattern.return_value = sink

        asyncio.run(monitor._switch_to_default())

        mock_audio_switcher.switch_to.assert_called_once_with(
            monitor.config.default, sink=sink
        )
        mock_audio_switcher.set_volume.assert_called_once_with(monitor.config.default)

    def test_retries_until_default_available(self, monitor, mock_audio_switcher):
        sink = MagicMock()
        mock_audio_switcher.find_sink_by_pattern.side_effect = [None, None, sink]

        with patch("bluetooth_auto_switch.monitor.asyncio.sleep", new=AsyncMock()):
            asyncio.run(monitor._switch_to_default())

        mock_audio_switcher.switch_to.assert_called_once()

    def test_logs_warning_when_default_unavailable(self, monitor, mock_audio_switcher):
        mock_audio_switcher.find_sink_by_pattern.return_value = None

        with patch("bluetooth_auto_switch.monitor.asyncio.sleep", new=AsyncMock()):
            asyncio.run(monitor._switch_to_default())

        mock_audio_switcher.switch_to.assert_not_called()


class TestGetDeviceInfo:
    DEVICE_PATH = "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF"

    def test_returns_alias_and_address(self, monitor):
        mock_reply = MagicMock()
        mock_reply.body = [MagicMock(value="WH-1000XM5")]
        monitor._bus = AsyncMock()
        monitor._bus.call.return_value = mock_reply

        alias, address = asyncio.run(monitor._get_device_info(self.DEVICE_PATH))
        assert alias == "WH-1000XM5"
        assert address == "AA:BB:CC:DD:EE:FF"

    def test_falls_back_to_address_on_dbus_error(self, monitor):
        from dbus_next import DBusError

        monitor._bus = AsyncMock()
        monitor._bus.call.side_effect = DBusError("org.bluez.Error", "gone")

        alias, address = asyncio.run(monitor._get_device_info(self.DEVICE_PATH))
        assert alias == "AA:BB:CC:DD:EE:FF"
        assert address == "AA:BB:CC:DD:EE:FF"


class TestVerifyVolume:
    def test_matches_config_volume(self, monitor, mock_audio_switcher):
        sink = MagicMock()
        sink.name = "bluez_output.xm5"
        mock_audio_switcher.find_sink_by_pattern.return_value = sink
        mock_audio_switcher.pulse.volume_get_all_chans.return_value = 0.80

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        assert monitor._verify_volume(device) is True

    def test_mismatch_config_volume(self, monitor, mock_audio_switcher):
        sink = MagicMock()
        sink.name = "bluez_output.xm5"
        mock_audio_switcher.find_sink_by_pattern.return_value = sink
        mock_audio_switcher.pulse.volume_get_all_chans.return_value = 0.50

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        assert monitor._verify_volume(device) is False

    def test_falls_back_to_saved_state(self, monitor, mock_audio_switcher):
        sink = MagicMock()
        sink.name = "bluez_output.xm5"
        mock_audio_switcher.find_sink_by_pattern.return_value = sink
        mock_audio_switcher.pulse.volume_get_all_chans.return_value = 0.72
        mock_audio_switcher.state.get_device.return_value = {
            "volume": 72,
            "mute": False,
        }

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        assert monitor._verify_volume(device) is True

    def test_no_expected_volume_returns_true(self, monitor, mock_audio_switcher):
        sink = MagicMock()
        sink.name = "bluez_output.xm5"
        mock_audio_switcher.find_sink_by_pattern.return_value = sink
        mock_audio_switcher.pulse.volume_get_all_chans.return_value = 0.50
        mock_audio_switcher.state.get_device.return_value = None

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"))
        assert monitor._verify_volume(device) is True

    def test_sink_not_found_returns_false(self, monitor, mock_audio_switcher):
        mock_audio_switcher.find_sink_by_pattern.return_value = None

        device = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        assert monitor._verify_volume(device) is False


class TestApplyBluetoothVolumeWithRetry:
    @pytest.fixture(autouse=True)
    def _no_sleep(self):
        with patch("bluetooth_auto_switch.monitor.asyncio.sleep", new=AsyncMock()):
            yield

    def test_succeeds_on_first_attempt(self, monitor, mock_audio_switcher):
        device = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        with patch.object(monitor, "_verify_volume", return_value=True):
            asyncio.run(
                monitor._apply_bluetooth_volume_with_retry(device, "WH-1000XM5")
            )
        mock_audio_switcher.set_volume.assert_called_once_with(device)

    def test_retries_until_success(self, monitor, mock_audio_switcher):
        device = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        with patch.object(monitor, "_verify_volume", side_effect=[False, False, True]):
            asyncio.run(
                monitor._apply_bluetooth_volume_with_retry(device, "WH-1000XM5")
            )
        assert mock_audio_switcher.set_volume.call_count == 3

    def test_exhausts_all_attempts(self, monitor, mock_audio_switcher):
        device = DeviceConfig(pattern=re.compile("WH-1000XM5"), volume=80)
        with patch.object(monitor, "_verify_volume", return_value=False):
            asyncio.run(
                monitor._apply_bluetooth_volume_with_retry(device, "WH-1000XM5")
            )
        assert mock_audio_switcher.set_volume.call_count == 5


class TestHandleConnectionChange:
    DEVICE_PATH = "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF"

    @pytest.fixture(autouse=True)
    def _no_sleep(self):
        with patch("bluetooth_auto_switch.monitor.asyncio.sleep", new=AsyncMock()):
            yield

    def test_connect_calls_switch_to_bluetooth(self, monitor, mock_audio_switcher):
        monitor._bus = AsyncMock()
        with patch.object(
            monitor, "_switch_to_bluetooth", new_callable=AsyncMock
        ) as mock_switch:
            asyncio.run(monitor._handle_connection_change(True, self.DEVICE_PATH))
            mock_switch.assert_called_once()

    def test_connect_marks_switching_before_settle(self, monitor, mock_audio_switcher):
        monitor._bus = AsyncMock()
        with patch.object(monitor, "_switch_to_bluetooth", new_callable=AsyncMock):
            asyncio.run(monitor._handle_connection_change(True, self.DEVICE_PATH))
        mock_audio_switcher.mark_switching.assert_called_once()

    def test_disconnect_calls_switch_to_default(self, monitor, mock_audio_switcher):
        monitor._bus = AsyncMock()
        with patch.object(monitor, "_switch_to_default") as mock_switch:
            asyncio.run(monitor._handle_connection_change(False, self.DEVICE_PATH))
            mock_switch.assert_called_once()

    def test_handles_audio_switch_error(self, monitor, mock_audio_switcher):
        monitor._bus = AsyncMock()
        mock_audio_switcher.switch_to.side_effect = SinkNotFoundError("no sink")

        asyncio.run(monitor._handle_connection_change(False, self.DEVICE_PATH))

    def test_reconnects_on_pulse_disconnect(self, monitor, mock_audio_switcher):
        monitor._bus = AsyncMock()
        mock_audio_switcher.switch_to.side_effect = pulsectl.PulseDisconnected

        asyncio.run(monitor._handle_connection_change(False, self.DEVICE_PATH))

        mock_audio_switcher.reconnect.assert_called_once()


class TestSwitchToDefaultResumesPlayers:
    def test_resumes_when_move_streams_enabled(self, mock_audio_switcher):
        config = Config(
            default=DeviceConfig(pattern=re.compile("USB Audio")),
            devices=[DeviceConfig(pattern=re.compile("WH-1000XM5"))],
            audio=AudioConfig(move_streams=True),
        )
        monitor = BluetoothMonitor(config, mock_audio_switcher)

        with patch.object(
            monitor, "_resume_mpris_players", new_callable=AsyncMock
        ) as mock_resume:
            asyncio.run(monitor._switch_to_default())

        mock_resume.assert_called_once()

    def test_skips_resume_when_move_streams_disabled(
        self, monitor, mock_audio_switcher
    ):
        with patch.object(
            monitor, "_resume_mpris_players", new_callable=AsyncMock
        ) as mock_resume:
            asyncio.run(monitor._switch_to_default())

        mock_resume.assert_not_called()


class TestMPRISTracking:
    def test_tracks_playing_status(self, monitor):
        monitor._players_names[":1.100"] = "chromium"
        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = PROPERTIES_CHANGED_SIGNAL
        message.sender = ":1.100"
        message.body = [
            MPRIS_PLAYER_INTERFACE,
            {"PlaybackStatus": Variant("s", "Playing")},
            [],
        ]

        monitor._handle_mpris_message(message)

        assert ":1.100" in monitor._players_playing
        assert monitor._players_playing[":1.100"] is None

    def test_tracks_unknown_sender_with_unique_name(self, monitor):
        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = PROPERTIES_CHANGED_SIGNAL
        message.sender = ":1.100"
        message.body = [
            MPRIS_PLAYER_INTERFACE,
            {"PlaybackStatus": Variant("s", "Playing")},
            [],
        ]

        monitor._handle_mpris_message(message)

        assert ":1.100" in monitor._players_playing

    def test_marks_paused_player_with_timestamp(self, monitor):
        monitor._players_names[":1.100"] = "chromium"
        monitor._players_playing[":1.100"] = None

        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = PROPERTIES_CHANGED_SIGNAL
        message.sender = ":1.100"
        message.body = [
            MPRIS_PLAYER_INTERFACE,
            {"PlaybackStatus": Variant("s", "Paused")},
            [],
        ]

        monitor._handle_mpris_message(message)

        assert ":1.100" in monitor._players_playing
        assert monitor._players_playing[":1.100"] is not None

    def test_marks_stopped_player_with_timestamp(self, monitor):
        monitor._players_names[":1.100"] = "chromium"
        monitor._players_playing[":1.100"] = None

        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = PROPERTIES_CHANGED_SIGNAL
        message.sender = ":1.100"
        message.body = [
            MPRIS_PLAYER_INTERFACE,
            {"PlaybackStatus": Variant("s", "Stopped")},
            [],
        ]

        monitor._handle_mpris_message(message)

        assert ":1.100" in monitor._players_playing
        assert monitor._players_playing[":1.100"] is not None

    def test_ignores_non_player_interface(self, monitor):
        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = PROPERTIES_CHANGED_SIGNAL
        message.sender = ":1.100"
        message.body = [
            "org.mpris.MediaPlayer2",
            {"Identity": Variant("s", "Chromium")},
            [],
        ]

        monitor._handle_mpris_message(message)

        assert ":1.100" not in monitor._players_playing


class TestMPRISNameTracking:
    def test_registers_new_player(self, monitor):
        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = "NameOwnerChanged"
        message.body = [
            "org.mpris.MediaPlayer2.chromium.instance2",
            "",
            ":1.100",
        ]

        monitor._handle_mpris_message(message)

        assert monitor._players_names[":1.100"] == "chromium.instance2"

    def test_removes_exited_player(self, monitor):
        monitor._players_names[":1.100"] = "chromium.instance2"
        monitor._players_playing[":1.100"] = None

        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = "NameOwnerChanged"
        message.body = [
            "org.mpris.MediaPlayer2.chromium.instance2",
            ":1.100",
            "",
        ]

        monitor._handle_mpris_message(message)

        assert ":1.100" not in monitor._players_names
        assert ":1.100" not in monitor._players_playing

    def test_handles_owner_replacement(self, monitor):
        monitor._players_names[":1.100"] = "vlc"
        monitor._players_playing[":1.100"] = None

        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = "NameOwnerChanged"
        message.body = [
            "org.mpris.MediaPlayer2.vlc",
            ":1.100",
            ":1.200",
        ]

        monitor._handle_mpris_message(message)

        assert ":1.100" not in monitor._players_names
        assert ":1.100" not in monitor._players_playing
        assert monitor._players_names[":1.200"] == "vlc"

    def test_uses_display_name_in_status_log(self, monitor):
        monitor._players_names[":1.100"] = "chromium.instance2"

        message = MagicMock()
        message.message_type = MessageType.SIGNAL
        message.member = PROPERTIES_CHANGED_SIGNAL
        message.sender = ":1.100"
        message.body = [
            MPRIS_PLAYER_INTERFACE,
            {"PlaybackStatus": Variant("s", "Playing")},
            [],
        ]

        monitor._handle_mpris_message(message)

        assert ":1.100" in monitor._players_playing


class TestMPRISResumePlayers:
    def test_resumes_currently_playing(self, monitor):
        monitor._players_playing = {":1.100": None, ":1.200": None}
        monitor._session_bus = AsyncMock()

        asyncio.run(monitor._resume_mpris_players())

        assert monitor._session_bus.call.call_count == 2
        assert monitor._players_playing == {}

    def test_resumes_recently_paused(self, monitor):
        monitor._players_playing = {":1.100": time.monotonic()}
        monitor._session_bus = AsyncMock()

        asyncio.run(monitor._resume_mpris_players())

        assert monitor._session_bus.call.call_count == 1

    def test_skips_long_paused(self, monitor):
        monitor._players_playing = {":1.100": time.monotonic() - 10.0}
        monitor._session_bus = AsyncMock()

        asyncio.run(monitor._resume_mpris_players())

        monitor._session_bus.call.assert_not_called()

    def test_skips_when_no_players(self, monitor):
        monitor._session_bus = AsyncMock()

        asyncio.run(monitor._resume_mpris_players())

        monitor._session_bus.call.assert_not_called()

    def test_skips_when_no_session_bus(self, monitor):
        monitor._players_playing = {":1.100": None}
        monitor._session_bus = None

        asyncio.run(monitor._resume_mpris_players())


class TestMPRISStartup:
    def test_discovers_existing_players(self, monitor):
        mock_bus = AsyncMock()
        list_reply = MagicMock()
        list_reply.body = [
            [
                "org.freedesktop.DBus",
                "org.mpris.MediaPlayer2.chromium.instance2",
                "org.mpris.MediaPlayer2.vlc",
            ]
        ]
        owner_reply_1 = MagicMock()
        owner_reply_1.body = [":1.100"]
        owner_reply_2 = MagicMock()
        owner_reply_2.body = [":1.200"]
        mock_bus.call = AsyncMock(
            side_effect=[
                MagicMock(),
                MagicMock(),
                list_reply,
                owner_reply_1,
                owner_reply_2,
            ]
        )
        mock_bus.add_message_handler = MagicMock()

        with patch("bluetooth_auto_switch.monitor.MessageBus") as mock_bus_cls:
            mock_bus_cls.return_value.connect = AsyncMock(return_value=mock_bus)
            asyncio.run(monitor._start_mpris_tracking())

        assert monitor._players_names[":1.100"] == "chromium.instance2"
        assert monitor._players_names[":1.200"] == "vlc"

    def test_skips_on_session_bus_failure(self, monitor):
        with patch("bluetooth_auto_switch.monitor.MessageBus") as mock_bus_cls:
            mock_bus_cls.return_value.connect = AsyncMock(
                side_effect=OSError("no session bus")
            )
            asyncio.run(monitor._start_mpris_tracking())

        assert monitor._session_bus is None
        assert monitor._players_names == {}

    def test_not_started_when_move_streams_disabled(self, monitor):
        with patch.object(
            monitor, "_start_mpris_tracking", new_callable=AsyncMock
        ) as mock_start:
            monitor._bus = AsyncMock()
            asyncio.run(monitor.start())

        mock_start.assert_not_called()


class TestRunReconnection:
    @pytest.fixture(autouse=True)
    def _no_sleep(self):
        with patch("bluetooth_auto_switch.monitor.asyncio.sleep", new=AsyncMock()):
            yield

    def test_reconnects_on_dbus_disconnect(self, monitor):
        call_count = 0

        async def fake_start():
            nonlocal call_count
            call_count += 1
            if call_count >= 2:
                monitor._running = False
            monitor._bus = AsyncMock()

        with patch.object(monitor, "start", side_effect=fake_start):
            asyncio.run(monitor.run())

        assert call_count == 2

    def test_reconnects_on_dbus_error(self, monitor):
        call_count = 0

        async def fake_start():
            nonlocal call_count
            call_count += 1
            if call_count >= 2:
                monitor._running = False
                monitor._bus = AsyncMock()
                return
            raise OSError("D-Bus unavailable")

        with patch.object(monitor, "start", side_effect=fake_start):
            asyncio.run(monitor.run())

        assert call_count == 2
