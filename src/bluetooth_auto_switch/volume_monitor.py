import logging
import threading
import time

import pulsectl

logger = logging.getLogger(__name__)

PULSE_SESSION_NAME = "bluetooth-auto-switch-monitor"

RECONNECT_DELAY = 2.0

DEBOUNCE_SECONDS = 3.0

SETTLE_SECONDS = 0.5


class VolumeMonitor:
    def __init__(self, config, volume_state, audio_switcher):
        self.config = config
        self.volume_state = volume_state
        self.audio_switcher = audio_switcher
        self._pulse = None
        self._thread = None
        self._running = False
        self._pending_sink_event = None
        self._pending_server_event = False
        self._pending_save = None
        self._active_sink = None

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        logger.info("Volume monitor started")

    def stop(self):
        self._running = False
        if self._pulse:
            self._pulse.close()
        if self._thread:
            self._thread.join(timeout=2)
        logger.info("Volume monitor stopped")

    def _run(self):
        while self._running:
            try:
                self._pulse = pulsectl.Pulse(PULSE_SESSION_NAME)
                self._pulse.event_mask_set("sink", "server")
                self._pulse.event_callback_set(self._on_event)
                self._active_sink = self._pulse.server_info().default_sink_name
                while self._running:
                    self._pulse.event_listen(timeout=SETTLE_SECONDS)
                    self._process_event()
                    self._flush_pending_save()
            except pulsectl.PulseDisconnected:
                if self._running:
                    logger.warning(
                        "PulseAudio connection lost, reconnecting in %ds",
                        RECONNECT_DELAY,
                    )
                    time.sleep(RECONNECT_DELAY)
            except (pulsectl.PulseError, OSError) as e:
                if self._running:
                    logger.warning(
                        "Volume monitor error: %s, reconnecting in %ds",
                        e,
                        RECONNECT_DELAY,
                    )
                    time.sleep(RECONNECT_DELAY)
            finally:
                self._flush_pending_save(force=True)

    def _on_event(self, event):
        if event.t == "change":
            if event.facility == "server":
                self._pending_server_event = True
            else:
                self._pending_sink_event = event
        raise pulsectl.PulseLoopStop

    def _is_configured_device(self, sink):
        all_devices = [self.config.default] + self.config.devices
        return any(device.pattern.search(sink.description) for device in all_devices)

    def _is_debounce_window(self):
        elapsed = time.monotonic() - self.audio_switcher.last_switch_time
        return elapsed < DEBOUNCE_SECONDS

    def _process_event(self):
        if self._pending_server_event:
            self._pending_server_event = False
            self._process_server_event()

        if self._pending_sink_event is None:
            return

        event = self._pending_sink_event
        self._pending_sink_event = None

        if self._is_debounce_window():
            return

        try:
            sink = self._pulse.sink_info(event.index)
        except pulsectl.PulseIndexError:
            return

        if not self._is_configured_device(sink):
            return

        volume = round(self._pulse.volume_get_all_chans(sink) * 100)
        mute = bool(sink.mute)

        saved = self.volume_state.get_device(sink.name)
        unchanged = (
            saved and saved.get("volume") == volume and saved.get("mute") == mute
        )
        if unchanged:
            return

        self._pending_save = (
            sink.name,
            sink.description,
            volume,
            mute,
            time.monotonic(),
        )

    def _process_server_event(self):
        default_name = self._pulse.server_info().default_sink_name
        if default_name == self._active_sink:
            return

        self._active_sink = default_name

        sink = next(
            (s for s in self._pulse.sink_list() if s.name == default_name), None
        )
        if sink and self._is_configured_device(sink):
            logger.info("Default sink changed: %s", sink.description)

    def _flush_pending_save(self, force=False):
        if self._pending_save is None:
            return

        name, description, volume, mute, timestamp = self._pending_save
        if not force and time.monotonic() - timestamp < SETTLE_SECONDS:
            return

        self._pending_save = None
        self.volume_state.save_device(name, volume, mute)
        logger.debug(
            "Saved %s: volume=%s%%, mute=%s",
            description,
            volume,
            mute,
        )
