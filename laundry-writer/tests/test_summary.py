import copy
import json
import math
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from summary import build_entity


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "deviceId": "laundry-esp-paid", "sampleCount": 2,
            "temperature": 25.0, "pressure": 1016.0,
            "samples": [{"t": 0, "x": 1, "y": 2, "z": 3},
                        {"t": 20, "x": -1, "y": -2, "z": -1}],
        }
        self.now = datetime(2026, 10, 6, 16, 0, tzinfo=timezone.utc)

    def entity(self, payload=None, **kwargs):
        return build_entity(json.dumps(payload or self.payload).encode(),
                            "laundry-esp-paid", kwargs.get("time", self.now),
                            kwargs.get("seq", 42), kwargs.get("source", "new-hub"))

    def test_known_means_and_rms(self):
        row = self.entity()
        self.assertEqual([row[k] for k in ("XMean", "YMean", "ZMean")], [0, 0, 1])
        self.assertEqual([row[k] for k in ("XRms", "YRms", "ZRms")], [1, 2, 2])
        self.assertEqual(row["VibrationRms"], 3)

    def test_stationary_gravity_is_not_vibration(self):
        self.payload["samples"] = [{"t": 0, "x": 0.2, "y": -0.3, "z": 1.1},
                                   {"t": 20, "x": 0.2, "y": -0.3, "z": 1.1}]
        self.assertEqual(self.entity()["VibrationRms"], 0)

    def test_replay_has_same_key(self):
        self.assertEqual(self.entity(), self.entity())

    def test_different_event_has_different_key(self):
        row = self.entity()
        self.assertNotEqual(row["RowKey"], self.entity(seq=43)["RowKey"])
        self.assertNotEqual(row["RowKey"], self.entity(source="other-hub")["RowKey"])

    def test_utc_partition(self):
        time = datetime(2026, 10, 7, 0, 30, tzinfo=timezone(timedelta(hours=1)))
        self.assertEqual(self.entity(time=time)["PartitionKey"], "laundry-esp-paid|20261006")

    def test_naive_time_is_utc(self):
        self.assertEqual(self.entity(), self.entity(time=self.now.replace(tzinfo=None)))

    def test_row_key_sorts_by_time(self):
        self.assertLess(self.entity()["RowKey"], self.entity(time=self.now + timedelta(seconds=5))["RowKey"])

    def test_malformed_samples(self):
        for samples in ([], {}, [None], [{"t": 0, "x": True, "y": 0, "z": 1}],
                        [{"t": 0, "x": float("nan"), "y": 0, "z": 1}],
                        [{"t": 0, "x": float("inf"), "y": 0, "z": 1}]):
            payload = copy.deepcopy(self.payload)
            payload["samples"] = samples
            payload["sampleCount"] = len(samples)
            with self.subTest(samples=samples), self.assertRaises(ValueError):
                self.entity(payload)

    def test_device_spoof_rejected(self):
        self.payload["deviceId"] = "another-device"
        with self.assertRaises(ValueError): self.entity()

    def test_sample_count_and_order(self):
        self.payload["sampleCount"] = 250
        with self.assertRaises(ValueError): self.entity()
        self.payload["sampleCount"] = 2
        self.payload["samples"][1]["t"] = -1
        with self.assertRaises(ValueError): self.entity()

    def test_invalid_auxiliary_sensor(self):
        for value in ("25", True, None, float("nan")):
            self.payload["temperature"] = value
            with self.subTest(value=value), self.assertRaises(ValueError): self.entity()

    def test_real_batch_size(self):
        self.payload["samples"] = [dict(t=i*20, x=math.sin(i), y=0.0, z=1.0) for i in range(250)]
        self.payload["sampleCount"] = 250
        row = self.entity()
        self.assertEqual(row["SampleCount"], 250)
        self.assertGreater(row["VibrationRms"], 0)
        self.assertLess(row["VibrationRms"], 1)


if __name__ == "__main__": unittest.main()
