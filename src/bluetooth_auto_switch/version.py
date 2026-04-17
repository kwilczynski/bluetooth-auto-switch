__all__ = ["GIT_COMMIT", "VERSION"]

try:
    from bluetooth_auto_switch._version import GIT_COMMIT, VERSION
except ImportError:
    GIT_COMMIT = "unknown"
    VERSION = "dev"
