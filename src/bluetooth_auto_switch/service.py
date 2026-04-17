import asyncio
import logging
import signal

from bluetooth_auto_switch.audio import AudioSwitcher
from bluetooth_auto_switch.monitor import BluetoothMonitor
from bluetooth_auto_switch.state import VolumeState
from bluetooth_auto_switch.volume_monitor import VolumeMonitor

logger = logging.getLogger(__name__)


class Service:
    def __init__(self, config):
        self.config = config
        self._volume_state = VolumeState(config.state_path)
        self._audio_switcher = AudioSwitcher(self._volume_state, config.audio)
        self._bluetooth_monitor = BluetoothMonitor(config, self._audio_switcher)
        self._volume_monitor = VolumeMonitor(
            config, self._volume_state, self._audio_switcher
        )
        self._event_loop = asyncio.new_event_loop()
        self._shutting_down = False

    def _initialize_active_sink(self):
        for device in self.config.devices:
            sink = self._audio_switcher.set_active_sink(device)
            if sink:
                logger.info("Found existing bluetooth device: %s", sink.description)
                self._apply_startup(device, sink)
                return
        sink = self._audio_switcher.set_active_sink(self.config.default)
        if sink:
            logger.info("Using default device: %s", sink.description)
            self._apply_startup(self.config.default, sink)

    def _apply_startup(self, device, sink):
        if self.config.startup.set_default:
            self._audio_switcher.pulse.default_set(sink)
        if self.config.startup.set_volume:
            self._audio_switcher.set_volume(device)

    def _setup_signal_handlers(self, handler):
        self._event_loop.add_signal_handler(signal.SIGTERM, handler)
        self._event_loop.add_signal_handler(signal.SIGINT, handler)

    def shutdown(self):
        if self._shutting_down:
            return
        self._shutting_down = True
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        logger.info("Shutting down")
        self._bluetooth_monitor.stop()
        self._audio_switcher.close()
        self._volume_monitor.stop()
        self._event_loop.stop()

    def run(self):
        self._setup_signal_handlers(self.shutdown)
        self._initialize_active_sink()
        self._volume_monitor.start()

        try:
            self._event_loop.run_until_complete(self._bluetooth_monitor.run())
        except (KeyboardInterrupt, RuntimeError):
            pass
        finally:
            self.shutdown()
            self._event_loop.close()
