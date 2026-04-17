import json
import logging
import os
import tempfile
import threading
from pathlib import Path

logger = logging.getLogger(__name__)


class VolumeState:
    def __init__(self, path):
        self.path = Path(path)
        self.data = {}
        self.lock = threading.Lock()
        self._load()

    def _load(self):
        if not self.path.exists():
            return
        try:
            with open(self.path, "r", encoding="utf-8") as state_file:
                self.data = json.load(state_file)
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Failed to load state file %s: %s", self.path, e)

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        file_descriptor, temp_path = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(file_descriptor, "w", encoding="utf-8") as state_file:
                json.dump(self.data, state_file, separators=(",", ":"))
            os.replace(temp_path, self.path)
        except BaseException:
            os.unlink(temp_path)
            raise

    def save_device(self, device_name, volume, mute):
        with self.lock:
            self.data[device_name] = {"volume": volume, "mute": mute}
            self._save()

    def get_device(self, device_name):
        with self.lock:
            return self.data.get(device_name)
