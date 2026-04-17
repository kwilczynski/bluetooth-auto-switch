import logging
import subprocess
import time

import pulsectl

from bluetooth_auto_switch.exceptions import SinkNotFoundError

logger = logging.getLogger(__name__)

PULSE_SESSION_NAME = "bluetooth-auto-switch"


class AudioSwitcher:
    def __init__(self, state, audio_config=None):
        self.state = state
        self._audio_config = audio_config
        self.pulse = pulsectl.Pulse(PULSE_SESSION_NAME)
        self._last_switch_time = 0

    def close(self):
        self.pulse.close()

    def reconnect(self):
        try:
            self.pulse.close()
        except (pulsectl.PulseError, OSError):
            pass
        self.pulse = pulsectl.Pulse(PULSE_SESSION_NAME)
        logger.info("Reconnected to PulseAudio")

    @property
    def last_switch_time(self):
        return self._last_switch_time

    def mark_switching(self):
        self._last_switch_time = time.monotonic()

    def set_active_sink(self, device_config):
        sink = self.find_sink_by_pattern(device_config.pattern)
        return sink if sink else None

    def find_sink_by_pattern(self, pattern):
        for sink in self.pulse.sink_list():
            if pattern.search(sink.description):
                return sink
        return None

    def _set_volume(self, sink, volume, mute):
        node_id = sink.proplist.get("object.id")
        if not node_id:
            logger.warning("No object.id for sink %s", sink.description)
            return
        try:
            if volume is not None:
                volume_value = str(round(volume / 100, 2))
                subprocess.run(
                    ["wpctl", "set-volume", node_id, volume_value],
                    check=True,
                    capture_output=True,
                )
            if mute is not None:
                subprocess.run(
                    ["wpctl", "set-mute", node_id, "1" if mute else "0"],
                    check=True,
                    capture_output=True,
                )
        except subprocess.CalledProcessError as e:
            logger.warning(
                "wpctl failed for %s: %s",
                sink.description,
                e.stderr.decode(errors="replace").strip() if e.stderr else e,
            )

    def switch_to(self, device_config, sink=None):
        if sink is None:
            sink = self.set_active_sink(device_config)
            if not sink:
                raise SinkNotFoundError(
                    f"No sink matching pattern '{device_config.pattern.pattern}'"
                )

        self._last_switch_time = time.monotonic()

        logger.info("Switching to sink: %s", sink.description)
        self.pulse.default_set(sink)

        if self._audio_config and self._audio_config.move_streams:
            self._move_sink_inputs(sink)

    def _move_sink_inputs(self, sink):
        moved = 0
        for sink_input in self.pulse.sink_input_list():
            try:
                self.pulse.sink_input_move(sink_input.index, sink.index)
                moved += 1
                logger.debug(
                    "Moved stream %d (%s) to %s",
                    sink_input.index,
                    sink_input.proplist.get("application.name", "unknown"),
                    sink.description,
                )
            except pulsectl.PulseError as e:
                logger.warning(
                    "Failed to move stream %d to %s: %s",
                    sink_input.index,
                    sink.description,
                    e,
                )
        if moved:
            plural = "stream" if moved == 1 else "streams"
            logger.info("Moved %d %s to %s", moved, plural, sink.description)

    def set_volume(self, device_config):
        sink = self.find_sink_by_pattern(device_config.pattern)
        if not sink:
            return

        saved = self.state.get_device(sink.name)

        volume = device_config.volume
        if volume is None and saved:
            volume = saved.get("volume")

        mute = device_config.mute
        if mute is None and saved:
            mute = saved.get("mute")

        self._set_volume(sink, volume, mute)

        if volume is not None or mute is not None:
            logger.info(
                "Set volume=%s%%, mute=%s for %s",
                volume,
                mute,
                sink.description,
            )
