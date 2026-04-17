import asyncio
import logging
import time

import pulsectl
from dbus_next import BusType, DBusError, Message, MessageType
from dbus_next.aio import MessageBus

from bluetooth_auto_switch.exceptions import AudioSwitchError

logger = logging.getLogger(__name__)

BLUEZ_SERVICE = "org.bluez"

DEVICE_INTERFACE = "org.bluez.Device1"

PROPERTIES_INTERFACE = "org.freedesktop.DBus.Properties"
PROPERTIES_CHANGED_SIGNAL = "PropertiesChanged"

CONNECTED_PROPERTY = "Connected"

DBUS_RECONNECT_DELAY = 2.0

MPRIS_PLAYER_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PLAYER_INTERFACE = "org.mpris.MediaPlayer2.Player"
MPRIS_PLAYER_PATH = "/org/mpris/MediaPlayer2"
MPRIS_GRACE_SECONDS = 3.0
MPRIS_RESUME_DELAY = 0.5

SINK_SETTLE_DELAY = 2.0
SINK_RETRY_INTERVAL = 1.0
SINK_RETRY_ATTEMPTS = 10

VOLUME_SETTLE_DELAY = 3.0
VOLUME_RETRY_INTERVAL = 1.0
VOLUME_RETRY_ATTEMPTS = 5


class BluetoothMonitor:
    def __init__(self, config, audio_switcher):
        self.config = config
        self.audio_switcher = audio_switcher
        self._bus = None
        self._session_bus = None
        self._players_playing = {}
        self._players_names = {}
        self._running = False

    async def start(self):
        self._bus = await MessageBus(bus_type=BusType.SYSTEM).connect()

        match_rule = (
            "type='signal',"
            f"sender='{BLUEZ_SERVICE}',"
            f"interface='{PROPERTIES_INTERFACE}',"
            f"member='{PROPERTIES_CHANGED_SIGNAL}'"
        )
        await self._bus.call(
            Message(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member="AddMatch",
                signature="s",
                body=[match_rule],
            )
        )

        self._bus.add_message_handler(self._handle_message)
        logger.info("Listening for Bluetooth device events")

        if self.config.audio.move_streams:
            await self._start_mpris_tracking()

    async def run(self):
        self._running = True
        while self._running:
            try:
                await self.start()
            except (OSError, DBusError) as e:
                logger.warning("Failed to connect to D-Bus: %s", e)
                if self._running:
                    await asyncio.sleep(DBUS_RECONNECT_DELAY)
                continue
            await self._bus.wait_for_disconnect()
            if self._running:
                logger.warning(
                    "D-Bus connection lost, reconnecting in %ds",
                    DBUS_RECONNECT_DELAY,
                )
                await asyncio.sleep(DBUS_RECONNECT_DELAY)

    def stop(self):
        self._running = False
        if self._session_bus:
            self._session_bus.disconnect()
            self._session_bus = None
        if self._bus:
            self._bus.disconnect()
            self._bus = None

    def _handle_message(self, message):
        if message.message_type != MessageType.SIGNAL:
            return
        if message.member != PROPERTIES_CHANGED_SIGNAL:
            return

        body = message.body
        if len(body) < 2:
            return

        interface, changed_properties, *_ = body

        if interface != DEVICE_INTERFACE:
            return
        if CONNECTED_PROPERTY not in changed_properties:
            return

        connected = changed_properties[CONNECTED_PROPERTY].value

        task = asyncio.ensure_future(
            self._handle_connection_change(connected, message.path)
        )
        task.add_done_callback(self._on_task_done)

    @staticmethod
    def _on_task_done(task):
        if task.cancelled():
            return
        exception = task.exception()
        if exception:
            logger.error("Error handling connection change: %s", exception)

    async def _get_device_info(self, object_path):
        address = object_path.split("/")[-1].replace("dev_", "").replace("_", ":")
        try:
            reply = await self._bus.call(
                Message(
                    destination=BLUEZ_SERVICE,
                    path=object_path,
                    interface=PROPERTIES_INTERFACE,
                    member="Get",
                    signature="ss",
                    body=[DEVICE_INTERFACE, "Alias"],
                )
            )
            return reply.body[0].value, address
        except (DBusError, IndexError, AttributeError):
            return address, address

    async def _handle_connection_change(self, connected, object_path):
        alias, address = await self._get_device_info(object_path)
        state = "connected" if connected else "disconnected"
        logger.info("Bluetooth device %s: %s (%s)", state, alias, address)

        try:
            if connected:
                self.audio_switcher.mark_switching()
                await asyncio.sleep(SINK_SETTLE_DELAY)
                device = await self._switch_to_bluetooth(alias)
                if device:
                    await asyncio.sleep(VOLUME_SETTLE_DELAY)
                    await self._apply_bluetooth_volume_with_retry(device, alias)
            else:
                await self._switch_to_default()
        except AudioSwitchError as e:
            logger.error("Failed to switch audio: %s", e)
        except pulsectl.PulseDisconnected:
            logger.warning("PulseAudio disconnected during audio switch, reconnecting")
            self.audio_switcher.reconnect()

    async def _apply_bluetooth_volume_with_retry(self, device, alias):
        display_name = device.alias or alias

        for attempt in range(VOLUME_RETRY_ATTEMPTS):
            self.audio_switcher.set_volume(device)
            await asyncio.sleep(VOLUME_RETRY_INTERVAL)
            if self._verify_volume(device):
                logger.debug(
                    "Volume set for %s on attempt (%d of %d)",
                    display_name,
                    attempt + 1,
                    VOLUME_RETRY_ATTEMPTS,
                )
                return

        logger.warning(
            "Failed to set volume for %s after %d attempts",
            display_name,
            VOLUME_RETRY_ATTEMPTS,
        )

    async def _switch_to_bluetooth(self, alias):
        device = next(
            (d for d in self.config.devices if d.pattern.search(alias)),
            None,
        )
        if not device:
            logger.warning("Bluetooth device %s connected but not configured", alias)
            return None

        for attempt in range(SINK_RETRY_ATTEMPTS):
            sink = self.audio_switcher.find_sink_by_pattern(device.pattern)
            if sink:
                self.audio_switcher.switch_to(device, sink=sink)
                return device
            if attempt < SINK_RETRY_ATTEMPTS - 1:
                await asyncio.sleep(SINK_RETRY_INTERVAL)

        logger.warning(
            "Bluetooth device %s connected but no matching sink found", alias
        )
        return None

    def _verify_volume(self, device):
        sink = self.audio_switcher.find_sink_by_pattern(device.pattern)
        if not sink:
            return False
        current_volume = round(
            self.audio_switcher.pulse.volume_get_all_chans(sink) * 100
        )
        expected_volume = device.volume
        if expected_volume is None:
            saved = self.audio_switcher.state.get_device(sink.name)
            if saved:
                expected_volume = saved.get("volume")
        if expected_volume is None:
            return True
        return current_volume == expected_volume

    async def _switch_to_default(self):
        default = self.config.default
        for attempt in range(SINK_RETRY_ATTEMPTS):
            sink = self.audio_switcher.find_sink_by_pattern(default.pattern)
            if sink:
                self.audio_switcher.switch_to(default, sink=sink)
                self.audio_switcher.set_volume(default)
                if self.config.audio.move_streams:
                    await self._resume_mpris_players()
                return
            if attempt < SINK_RETRY_ATTEMPTS - 1:
                await asyncio.sleep(SINK_RETRY_INTERVAL)

        logger.warning("Default device not available: %s", default.pattern.pattern)

    async def _start_mpris_tracking(self):
        try:
            self._session_bus = await MessageBus(bus_type=BusType.SESSION).connect()
        except (OSError, DBusError) as e:
            logger.warning("Failed to connect to session D-Bus: %s", e)
            return

        for rule in [
            (
                "type='signal',"
                f"interface='{PROPERTIES_INTERFACE}',"
                f"member='{PROPERTIES_CHANGED_SIGNAL}',"
                f"arg0='{MPRIS_PLAYER_INTERFACE}'"
            ),
            (
                "type='signal',"
                "sender='org.freedesktop.DBus',"
                "interface='org.freedesktop.DBus',"
                "member='NameOwnerChanged',"
                f"arg0namespace='{MPRIS_PLAYER_PREFIX.rstrip('.')}'"
            ),
        ]:
            await self._session_bus.call(
                Message(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="AddMatch",
                    signature="s",
                    body=[rule],
                )
            )

        self._session_bus.add_message_handler(self._handle_mpris_message)
        await self._discover_mpris_players()
        logger.info("Tracking MPRIS player states")

    async def _discover_mpris_players(self):
        reply = await self._session_bus.call(
            Message(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member="ListNames",
                signature="",
                body=[],
            )
        )
        for name in reply.body[0]:
            if not name.startswith(MPRIS_PLAYER_PREFIX):
                continue
            try:
                owner_reply = await self._session_bus.call(
                    Message(
                        destination="org.freedesktop.DBus",
                        path="/org/freedesktop/DBus",
                        interface="org.freedesktop.DBus",
                        member="GetNameOwner",
                        signature="s",
                        body=[name],
                    )
                )
                self._players_names[owner_reply.body[0]] = name.removeprefix(
                    MPRIS_PLAYER_PREFIX
                )
            except (DBusError, IndexError) as e:
                logger.warning("Failed to resolve MPRIS player %s: %s", name, e)

    def _handle_mpris_message(self, message):
        if message.message_type != MessageType.SIGNAL:
            return

        if message.member == "NameOwnerChanged":
            self._handle_mpris_name_change(message)
        elif message.member == PROPERTIES_CHANGED_SIGNAL:
            self._handle_mpris_status_change(message)

    def _handle_mpris_name_change(self, message):
        body = message.body
        if len(body) < 3:
            return

        well_known, old_owner, new_owner = body
        display = well_known.removeprefix(MPRIS_PLAYER_PREFIX)

        if new_owner:
            self._players_names[new_owner] = display
        if old_owner:
            self._players_names.pop(old_owner, None)
            self._players_playing.pop(old_owner, None)

    def _handle_mpris_status_change(self, message):
        body = message.body
        if len(body) < 2:
            return

        interface, changed_properties, *_ = body
        if interface != MPRIS_PLAYER_INTERFACE:
            return
        if "PlaybackStatus" not in changed_properties:
            return

        sender = message.sender
        name = self._players_names.get(sender, sender)
        status = changed_properties["PlaybackStatus"].value
        if status == "Playing":
            self._players_playing[sender] = None
            logger.debug("MPRIS player started: %s", name)
        else:
            self._players_playing[sender] = time.monotonic()
            logger.debug("MPRIS player stopped: %s (%s)", name, status)

    async def _resume_mpris_players(self):
        now = time.monotonic()
        to_resume = [
            player
            for player, stopped_at in self._players_playing.items()
            if stopped_at is None or now - stopped_at < MPRIS_GRACE_SECONDS
        ]
        if not to_resume:
            return

        self._players_playing.clear()

        bus = self._session_bus
        if not bus:
            return

        await asyncio.sleep(MPRIS_RESUME_DELAY)

        for player in to_resume:
            try:
                await bus.call(
                    Message(
                        destination=player,
                        path=MPRIS_PLAYER_PATH,
                        interface=MPRIS_PLAYER_INTERFACE,
                        member="Play",
                        signature="",
                        body=[],
                    )
                )
                name = self._players_names.get(player, player)
                logger.info("Resumed MPRIS player: %s", name)
            except (DBusError, IndexError, AttributeError) as e:
                name = self._players_names.get(player, player)
                logger.debug("MPRIS resume failed for %s: %s", name, e)
