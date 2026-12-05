import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import whispercpp


class ParseTest(unittest.TestCase):
    def test_parse_json_uses_offsets_in_seconds(self) -> None:
        data = {
            "result": {"language": "ru"},
            "transcription": [
                {"offsets": {"from": 0, "to": 5640}, "text": "  привет  "},
                {"offsets": {"from": 5640, "to": 10320}, "text": ""},
                {"offsets": {"from": 10320, "to": 12000}, "text": "как дела"},
            ],
        }
        segments = whispercpp.parse_json(data)
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0], {"start": 0.0, "end": 5.64, "text": "привет"})
        self.assertEqual(segments[1]["start"], 10.32)
        self.assertEqual(segments[1]["text"], "как дела")

    def test_parse_json_empty(self) -> None:
        self.assertEqual(whispercpp.parse_json({}), [])
        self.assertEqual(whispercpp.parse_json({"transcription": []}), [])


class DeviceTest(unittest.TestCase):
    def test_parse_devices(self) -> None:
        text = (
            "ggml_vulkan: Found 2 Vulkan devices:\n"
            "ggml_vulkan: 0 = AMD Radeon(TM) Graphics (AMD proprietary driver) "
            "| uma: 1 | fp16: 1\n"
            "ggml_vulkan: 1 = AMD Radeon RX 6600M (AMD proprietary driver) "
            "| uma: 0 | fp16: 1\n"
        )
        devices = whispercpp._parse_devices(text)
        self.assertEqual([d["index"] for d in devices], [0, 1])
        self.assertEqual(devices[1]["name"], "AMD Radeon RX 6600M")
        self.assertFalse(devices[1]["uma"])
        self.assertTrue(devices[0]["uma"])

    def test_pick_device_prefers_discrete_gpu(self) -> None:
        devices = [
            {"index": 0, "name": "AMD Radeon(TM) Graphics", "uma": True},
            {"index": 1, "name": "AMD Radeon RX 6600M", "uma": False},
        ]
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("WHISPER_CPP_DEVICE", None)
            self.assertEqual(whispercpp.pick_device(devices)["index"], 1)

    def test_pick_device_honours_env_override(self) -> None:
        devices = [
            {"index": 0, "name": "AMD Radeon(TM) Graphics", "uma": True},
            {"index": 1, "name": "AMD Radeon RX 6600M", "uma": False},
        ]
        with mock.patch.dict(os.environ, {"WHISPER_CPP_DEVICE": "0"}):
            self.assertEqual(whispercpp.pick_device(devices)["index"], 0)

    def test_pick_device_without_devices(self) -> None:
        self.assertIsNone(whispercpp.pick_device([]))


class ModelTest(unittest.TestCase):
    def test_cached_models_reads_ggml_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ggml-small.bin").write_bytes(b"x")
            (root / "ggml-large-v3-turbo.bin").write_bytes(b"x")
            (root / "other.bin").write_bytes(b"x")
            with mock.patch.object(whispercpp, "MODELS_DIR", root):
                self.assertEqual(sorted(whispercpp.cached_models()),
                                 ["large-v3-turbo", "small"])

    def test_unknown_model_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            whispercpp.model_path("nope")


if __name__ == "__main__":
    unittest.main()
