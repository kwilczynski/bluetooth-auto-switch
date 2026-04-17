class BluetoothAutoSwitchError(Exception):
    pass


class ConfigError(BluetoothAutoSwitchError):
    pass


class AudioSwitchError(BluetoothAutoSwitchError):
    pass


class SinkNotFoundError(AudioSwitchError):
    pass
