from bluetooth_auto_switch.state import VolumeState


class TestVolumeState:
    def test_save_and_get_device(self, tmp_path):
        state = VolumeState(tmp_path / "volumes.json")

        state.save_device("Sony XM5", 80, False)

        result = state.get_device("Sony XM5")
        assert result == {"volume": 80, "mute": False}

    def test_get_unknown_device(self, tmp_path):
        state = VolumeState(tmp_path / "volumes.json")
        assert state.get_device("nonexistent") is None

    def test_persistence_across_instances(self, tmp_path):
        state_file = tmp_path / "volumes.json"

        first = VolumeState(state_file)
        first.save_device("Sony XM5", 72, True)

        second = VolumeState(state_file)
        result = second.get_device("Sony XM5")
        assert result == {"volume": 72, "mute": True}

    def test_update_existing_device(self, tmp_path):
        state = VolumeState(tmp_path / "volumes.json")

        state.save_device("Sony XM5", 80, False)
        state.save_device("Sony XM5", 60, True)

        result = state.get_device("Sony XM5")
        assert result == {"volume": 60, "mute": True}

    def test_multiple_devices(self, tmp_path):
        state = VolumeState(tmp_path / "volumes.json")

        state.save_device("Sony XM5", 80, False)
        state.save_device("ATH-HL7BT", 65, True)

        assert state.get_device("Sony XM5") == {"volume": 80, "mute": False}
        assert state.get_device("ATH-HL7BT") == {"volume": 65, "mute": True}

    def test_creates_parent_directories(self, tmp_path):
        state_file = tmp_path / "nested" / "dir" / "volumes.json"
        state = VolumeState(state_file)

        state.save_device("test", 50, False)
        assert state_file.exists()

    def test_handles_corrupt_state_file(self, tmp_path):
        state_file = tmp_path / "volumes.json"
        state_file.write_text("not valid json")

        state = VolumeState(state_file)
        assert state.get_device("anything") is None

    def test_handles_missing_state_file(self, tmp_path):
        state = VolumeState(tmp_path / "nonexistent.json")
        assert state.data == {}

    def test_no_temp_files_after_save(self, tmp_path):
        state_file = tmp_path / "volumes.json"
        state = VolumeState(state_file)

        state.save_device("Sony XM5", 80, False)

        files = list(tmp_path.iterdir())
        assert files == [state_file]

    def test_original_intact_on_write_failure(self, tmp_path):
        state_file = tmp_path / "volumes.json"
        state = VolumeState(state_file)
        state.save_device("Sony XM5", 80, False)

        state.data["Sony XM5"] = {"volume": 99, "mute": object()}
        try:
            state._save()
        except TypeError:
            pass

        reloaded = VolumeState(state_file)
        assert reloaded.get_device("Sony XM5") == {"volume": 80, "mute": False}
