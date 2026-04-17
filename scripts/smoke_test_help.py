#!/usr/bin/env python3
import subprocess
import sys


def main():
    result = subprocess.run(
        [sys.executable, "-m", "bluetooth_auto_switch", "--help"],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 0, f"Expected exit 0, got {result.returncode}"
    assert "Auto-switch audio" in result.stdout, "Missing description in --help"
    assert "--config" in result.stdout, "Missing --config in --help"
    assert "--debug" in result.stdout, "Missing --debug in --help"

    print("OK: --help exits 0 with expected output")


if __name__ == "__main__":
    main()
