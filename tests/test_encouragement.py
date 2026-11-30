import unittest
from unittest.mock import patch
from notifications import SMS_VARIANTS, completion_message, NotificationService
import test_textbee


GSM_BASIC = set('@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !"#¤%&\'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà')
GSM_EXTENSION = set('\f^{}\\[~]|€')


def sms_length(message):
    if all(c in GSM_BASIC or c in GSM_EXTENSION for c in message):
        return sum(2 if c in GSM_EXTENSION else 1 for c in message), 160
    return len(message.encode('utf-16-be')) // 2, 70


class EncouragementTests(unittest.TestCase):
    setUp = test_textbee.TextBeeTests.setUp

    def test_each_body_is_persisted_before_send_and_shared_by_recipients(self):
        for i, variant in enumerate(SMS_VARIANTS):
            with self.subTest(variant=variant['id']):
                self.service.begin_cycle('load-' + str(i))
                c = self.service.current()
                self.service.select(c['cycle_id'], ['wally', 'other'], c['revision'])
                self.post.reset_mock()
                message = completion_message(variant)
                def check_persisted(*args, **kwargs):
                    saved = self.service.current()
                    self.assertEqual(saved['sms_message'], message)
                    self.assertEqual(saved['sms_variant'], variant['id'])
                    self.assertEqual(saved['status'], 'claimed')
                    return self.post.return_value
                self.post.side_effect = check_persisted
                with patch('notifications.secrets.choice', return_value=variant) as choose:
                    self.assertEqual(self.service.on_state_transition(c['cycle_id'], 'RUNNING', 'FINISHED'), 'accepted')
                    choose.assert_called_once_with(SMS_VARIANTS)
                self.assertEqual(self.post.call_count, 2)
                self.assertTrue(all(call.kwargs['json']['message'] == message
                                    for call in self.post.call_args_list))
                restarted = NotificationService(self.service.store, self.service.recipients, self.env, self.post)
                self.assertEqual(restarted.on_state_transition(c['cycle_id'], 'RUNNING', 'FINISHED'), 'skipped')
                self.assertEqual(self.post.call_count, 2)
                self.assertEqual(restarted.current()['sms_message'], message)

    def test_complete_messages_use_expected_format_and_segment_budget(self):
        self.assertEqual(len(SMS_VARIANTS), 13)
        self.assertEqual(len({v['id'] for v in SMS_VARIANTS}), 13)
        self.assertEqual(len({v['body'] for v in SMS_VARIANTS}), 13)
        for variant in SMS_VARIANTS:
            with self.subTest(variant=variant['id']):
                message = completion_message(variant)
                self.assertEqual(message, variant['body'])
                self.assertEqual(len(message.splitlines()), 3)
                self.assertTrue(message.splitlines()[1].startswith('“'))
                self.assertTrue(message.splitlines()[2].startswith('“'))
                units, limit = sms_length(message)
                self.assertEqual(limit, 70)
                self.assertLessEqual(units, 3 * 67)
        self.assertEqual(sms_length('^' * 80), (160, 160))
        self.assertEqual(sms_length('😀' * 35), (70, 70))

    def test_pending_cycles_replace_legacy_content(self):
        variant = SMS_VARIANTS[0]
        legacy_content = (
            {'encouragement': 'The washing machine believes in you.'},
            {'sms_message': '[SEtakgi KEY] Laundry is finished!', 'sms_variant': 'little-cat'},
        )
        for index, fields in enumerate(legacy_content):
            with self.subTest(fields=fields):
                cycle_id = f'legacy-{index}'
                self.service.begin_cycle(cycle_id)
                cycle = self.service.current()
                self.service.select(cycle_id, ['wally'], cycle['revision'])
                self.service.store.transact(lambda state: state['cycles'][cycle_id].update(fields))
                with patch('notifications.secrets.choice', return_value=variant):
                    self.assertEqual(self.service.on_state_transition(cycle_id, 'RUNNING', 'FINISHED'), 'accepted')
                self.assertEqual(self.post.call_args.kwargs['json']['message'], variant['body'])
                self.assertEqual(self.service.current()['sms_variant'], variant['id'])

    def test_connection_test_does_not_choose_art(self):
        with patch('notifications.secrets.choice') as choose:
            self.service.send_sms('wally', test=True)
            choose.assert_not_called()
        self.assertEqual(self.post.call_args.kwargs['json']['message'], '[TEST] Laundry Monitor SMS connection test.')
