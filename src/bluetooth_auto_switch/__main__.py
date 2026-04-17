import argparse
import logging
import os
import sys
from pathlib import Path

from bluetooth_auto_switch.config import Config
from bluetooth_auto_switch.exceptions import ConfigError
from bluetooth_auto_switch.service import Service
from bluetooth_auto_switch.version import GIT_COMMIT, VERSION

_PACKAGE_NAME = "bluetooth_auto_switch"

_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"

logger = logging.getLogger(__package__ or _PACKAGE_NAME)

XDG_CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))

DEFAULT_CONFIG_PATH = XDG_CONFIG_HOME / "bluetooth-auto-switch" / "config.toml"


def _setup_logging(debug=False):
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(level=level, format=_LOG_FORMAT)


def _parse_arguments():
    parser = argparse.ArgumentParser(
        description="Auto-switch audio between USB and Bluetooth"
    )
    parser.add_argument(
        "-c",
        "--config",
        default=DEFAULT_CONFIG_PATH,
        help="Path to config file",
    )
    parser.add_argument(
        "-d",
        "--debug",
        action="store_true",
        help="Enable debug logging",
    )
    return parser.parse_args()


def main():
    arguments = _parse_arguments()

    try:
        config = Config.from_file(arguments.config)
    except (FileNotFoundError, ConfigError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    _setup_logging(arguments.debug or config.debug)
    logger.debug("Configuration file: %s", arguments.config)
    logger.debug("State file: %s", config.state_path)

    logger.info("Starting bluetooth-auto-switch version %s (%s)", VERSION, GIT_COMMIT)

    device_count = len(config.devices)
    plural = "device" if device_count == 1 else "devices"
    logger.info("Loaded config with %d %s", device_count, plural)

    service = Service(config)
    service.run()


if __name__ == "__main__":
    main()
