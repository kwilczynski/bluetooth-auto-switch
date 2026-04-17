#!/usr/bin/env python3
import subprocess
import sys


def main():
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "bluetooth_auto_switch",
            "--config",
            "/nonexistent/does-not-exist.toml",
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 1, f"Expected exit 1, got {result.returncode}"
    assert (
        "Config file not found" in result.stderr
    ), f"Expected error message in stderr, got: {result.stderr!r}"

    print("OK: missing config exits 1 with expected error")


if __name__ == "__main__":
    main()
