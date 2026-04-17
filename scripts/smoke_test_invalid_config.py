#!/usr/bin/env python3
import subprocess
import sys
import tempfile
from pathlib import Path


def run(config_text, expected_error):
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".toml", delete=False
    ) as config_file:
        config_file.write(config_text)
        config_path = Path(config_file.name)

    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "bluetooth_auto_switch",
                "--config",
                str(config_path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    finally:
        config_path.unlink()

    assert result.returncode == 1, f"Expected exit 1, got {result.returncode}"
    assert (
        expected_error in result.stderr
    ), f"Expected {expected_error!r} in stderr, got: {result.stderr!r}"


def main():
    run("", "Config must have a [default] section")
    run(
        '[default]\nalias = "USB"\n',
        "missing 'pattern'",
    )
    run(
        '[default]\npattern = "USB"\nvolume = 150\n',
        "volume must be between 0 and 100",
    )
    run(
        '[default]\npattern = "[invalid"\n',
        "invalid regex pattern",
    )

    print("OK: invalid configs exit 1 with expected errors")


if __name__ == "__main__":
    main()
