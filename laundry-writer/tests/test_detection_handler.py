import sys,json,types,unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import Mock,patch
import test_handler
load_handler = test_handler.load_handler


class DetectionHandlerTests(unittest.TestCase):
    upsert_entity = test_handler.HandlerTests.upsert_entity
    def setUp(self):
        test_handler.HandlerTests.setUp(self)
        self.event.get_body=lambda:json.dumps({'deviceId':'laundry-esp-paid','sampleCount':250,
                'temperature':25,'pressure':1000,'samples':[
                    {'t':i*20,'x':.01 if i%2 else -.01,'y':0,'z':1} for i in range(250)]}).encode()
        self.process=Mock()
        module=types.ModuleType('cycle_worker');module.process_telemetry=self.process
        self.mods=patch.dict(sys.modules,{'cycle_worker':module});self.mods.start();self.addCleanup(self.mods.stop)

    def test_detection_calls_worker_without_writing_history(self):
        self.module.detect_telemetry(self.event)
        self.process.assert_called_once()
        self.assertFalse(self.rows)

    def test_detector_failure_is_retried_and_storage_still_works(self):
        self.process.side_effect=RuntimeError('state storage unavailable')
        with self.assertRaises(RuntimeError):self.module.detect_telemetry(self.event)
        self.module.store_telemetry(self.event)
        self.assertEqual(len(self.rows),1)

    def test_pre_activation_history_never_reads_state(self):
        with patch.dict('os.environ',{'CYCLE_DETECTOR_START_AT':'2026-10-07T00:00:00Z'}):
            self.module.detect_telemetry(self.event)
        self.process.assert_not_called()

    def test_foreign_device_never_calls_detector(self):
        self.event.iothub_metadata={'connection-device-id':'other'}
        self.module.detect_telemetry(self.event)
        self.process.assert_not_called()

    def test_incomplete_batch_never_calls_detector(self):
        self.event.get_body=lambda:b'{"deviceId":"laundry-esp-paid","sampleCount":0,"samples":[]}'
        with self.assertLogs(level='WARNING'):self.module.detect_telemetry(self.event)
        self.process.assert_not_called()

    def test_detector_registration_requires_separate_group(self):
        with patch.dict('os.environ',{'CYCLE_DETECTOR_ENABLED':'true','DETECTOR_CONSUMER_GROUP':'same',
                'IOTHUB_CONSUMER_GROUP':'same','CYCLE_DETECTOR_START_AT':'2026-10-09T00:00:00Z'}):
            with self.assertRaises(ValueError):load_handler()

    def test_detector_registration_enabled_with_distinct_group(self):
        with patch.dict('os.environ',{'CYCLE_DETECTOR_ENABLED':'true','DETECTOR_CONSUMER_GROUP':'detector',
                'IOTHUB_CONSUMER_GROUP':'writer','CYCLE_DETECTOR_START_AT':'2026-10-09T00:00:00Z'}):
            module=load_handler()
            self.assertTrue(callable(module.detect_cycle_completion))
