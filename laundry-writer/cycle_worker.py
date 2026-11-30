"""Event-driven detector adapter. No Flask app, receiver thread, or public SMS endpoint."""
import json
import logging
import os
import re
from functools import lru_cache

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def detector():
    from notifications import NotificationService, make_store, sms_configured
    from cycle_detector import CycleDetector
    env = dict(os.environ)
    # A Function shares durable state with the website, never a local file.
    env.setdefault('NOTIFICATION_STORAGE', 'table')
    if env['NOTIFICATION_STORAGE'] not in ('table', 'blob'):
        raise ValueError('Function requires shared durable state')
    rows = json.loads(env.get('NOTIFICATION_RECIPIENTS_JSON', '[]'))
    if not isinstance(rows, list) or len(rows) != 3:
        raise ValueError('exactly three recipients required')
    recipients = {}
    for row in rows:
        rid, name, phone = row['id'], row['name'], row['phone']
        if (not isinstance(rid, str) or not re.fullmatch(r'[a-z0-9_-]{1,40}', rid)
                or rid in recipients or not isinstance(name, str) or not 1 <= len(name.strip()) <= 60
                or not isinstance(phone, str)
                or (phone != '' and not re.fullmatch(r'\+[1-9][0-9]{7,14}', phone))):
            raise ValueError('invalid recipient configuration')
        recipients[rid] = {'name': name.strip(), 'phone': phone}
    if len({r['name'] for r in recipients.values()}) != 3:
        raise ValueError('recipient names must be distinct')
    if env.get('SMS_ENABLED', 'false').lower() == 'true' and (
            not sms_configured(env)):
        raise ValueError('SMS configuration missing')
    service = NotificationService(make_store(None, env), recipients, env)
    return CycleDetector(service, processor='function')


def process_telemetry(record):
    worker = detector()
    # Recover a FINISHED transaction if the host stopped before dispatch.
    # Durable recipient claims prevent duplicate network attempts on retry.
    worker.recover_finished()
    result = worker.process(record)
    log.info('Cycle batch processed: event=%s result=%s', record['enqueuedTime'], result)
    return result
