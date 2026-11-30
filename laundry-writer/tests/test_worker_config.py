import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import cycle_worker
from notifications import FileStore


class WorkerConfigTests(unittest.TestCase):
    def setUp(self):
        cycle_worker.detector.cache_clear();self.addCleanup(cycle_worker.detector.cache_clear)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=FileStore(Path(self.tmp.name)/'state.json')
        self.env={'NOTIFICATION_STORAGE_ACCOUNT':'exampleaccount','SMS_ENABLED':'true',
                  'PURESMS_API_KEY':'fake-test-only','PURESMS_SENDER':'Test',
                  'NOTIFICATION_RECIPIENTS_JSON':json.dumps([
                      {'id':f'user{i}','name':f'User {i}','phone':f'+44770090000{i}'} for i in range(3)])}

    def test_uses_shared_durable_store_without_web_login_secrets_or_threads(self):
        with patch.dict('os.environ',self.env,clear=True),patch('notifications.make_store',return_value=self.store) as make:
            worker=cycle_worker.detector()
        self.assertEqual(worker.processor,'function');self.assertIsNone(worker.thread)
        self.assertEqual(make.call_args.args[1]['NOTIFICATION_STORAGE'],'table')
        self.assertNotIn('NOTIFICATION_PASSWORD_HASH',make.call_args.args[1])

    def test_missing_sms_credentials_fail_before_processing(self):
        del self.env['PURESMS_API_KEY']
        with patch.dict('os.environ',self.env,clear=True):
            with self.assertRaises(ValueError):cycle_worker.detector()

    def test_malformed_recipients_fail(self):
        self.env['NOTIFICATION_RECIPIENTS_JSON']='[]'
        with patch.dict('os.environ',self.env,clear=True):
            with self.assertRaises(ValueError):cycle_worker.detector()

    def test_smsworks_credentials_work_without_puresms_keys(self):
        del self.env['PURESMS_API_KEY']
        del self.env['PURESMS_SENDER']
        self.env.update(SMS_PROVIDER='smsworks',SMSWORKS_JWT='fake.jwt.token',SMSWORKS_SENDER='SEtakgi')
        with patch.dict('os.environ',self.env,clear=True),patch('notifications.make_store',return_value=self.store):
            worker=cycle_worker.detector()
        self.assertTrue(worker.public_status()['sms_ready'])

    def test_textbee_credentials_work_without_previous_provider_keys(self):
        del self.env['PURESMS_API_KEY']
        del self.env['PURESMS_SENDER']
        self.env.update(SMS_PROVIDER='textbee', TEXTBEE_API_KEY='test-only-key', TEXTBEE_DEVICE_ID='a' * 24)
        with patch.dict('os.environ',self.env,clear=True),patch('notifications.make_store',return_value=self.store):
            worker=cycle_worker.detector()
        self.assertTrue(worker.public_status()['sms_ready'])

    def test_textbee_missing_device_fails_before_processing(self):
        self.env.update(SMS_PROVIDER='textbee', TEXTBEE_API_KEY='test-only-key')
        with patch.dict('os.environ',self.env,clear=True):
            with self.assertRaises(ValueError):cycle_worker.detector()
