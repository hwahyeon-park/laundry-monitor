"""외부 SDK 경계는 대체한다. Azure 트리거/인증 실동작 테스트는 아니다."""
import importlib.util
import json
import os
import sys
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class FakeApp:
    def __getattr__(self, _):
        return lambda **kwargs: lambda function: function


def load_handler():
    sdk = types.ModuleType("azure.functions")
    sdk.FunctionApp = FakeApp
    sdk.EventHubEvent = object
    tables = types.ModuleType("azure.data.tables")
    tables.TableClient = object
    tables.UpdateMode = types.SimpleNamespace(REPLACE="replace")
    identity = types.ModuleType("azure.identity")
    identity.ManagedIdentityCredential = object
    modules = {"azure": types.ModuleType("azure"), "azure.functions": sdk,
               "azure.data": types.ModuleType("azure.data"), "azure.data.tables": tables,
               "azure.identity": identity}
    with patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location("writer_under_test", ROOT / "function_app.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.module = load_handler()
        self.rows = {}
        self.module.table_client = lambda: self
        self.event = types.SimpleNamespace(
            iothub_metadata={"connection-device-id": "laundry-esp-paid"}, metadata={},
            enqueued_time=datetime(2026, 10, 6, tzinfo=timezone.utc), sequence_number=1,
            get_body=lambda: json.dumps({"deviceId": "laundry-esp-paid", "sampleCount": 1,
                "temperature": 25, "pressure": 1000,
                "samples": [{"t": 0, "x": 0, "y": 0, "z": 1}]}).encode())
        self.env = patch.dict(os.environ, {"DEVICE_ID": "laundry-esp-paid", "IOTHUB_EVENTHUB_NAME": "hub"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def upsert_entity(self, *, entity, mode):
        self.rows[(entity["PartitionKey"], entity["RowKey"])] = entity

    def test_duplicate_delivery_upserts_one_row(self):
        self.module.store_telemetry(self.event)
        self.module.store_telemetry(self.event)
        self.assertEqual(len(self.rows), 1)

    def test_storage_failure_propagates_for_retry(self):
        self.module.table_client = lambda: (_ for _ in ()).throw(RuntimeError("storage down"))
        with self.assertRaisesRegex(RuntimeError, "storage down"):
            self.module.store_telemetry(self.event)

    def test_different_authenticated_device_ignored(self):
        self.event.iothub_metadata = {"connection-device-id": "another-device"}
        self.module.store_telemetry(self.event)
        self.assertFalse(self.rows)

    def test_payload_device_id_not_trusted(self):
        self.event.iothub_metadata = {}
        with self.assertRaises(RuntimeError): self.module.store_telemetry(self.event)

    def test_system_properties_fallback(self):
        self.event.iothub_metadata = {}
        self.event.metadata = {"SystemProperties": json.dumps({"iothub-connection-device-id": "laundry-esp-paid"})}
        self.module.store_telemetry(self.event)
        self.assertEqual(len(self.rows), 1)

    def test_bad_payload_is_skipped(self):
        self.event.get_body = lambda: b"not json"
        with self.assertLogs(level="WARNING"):
            self.module.store_telemetry(self.event)
        self.assertFalse(self.rows)


if __name__ == "__main__": unittest.main()
