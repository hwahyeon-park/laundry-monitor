import json
import logging
import os
from datetime import datetime, timezone
from functools import lru_cache

import azure.functions as func
from azure.data.tables import TableClient, UpdateMode
from azure.identity import ManagedIdentityCredential

from summary import build_entity

app = func.FunctionApp()


@lru_cache(maxsize=1)
def table_client():
    # Azure에 배포된 이 Function의 system-assigned identity로 인증.
    return TableClient(
        endpoint=os.environ["TABLE_ACCOUNT_URL"],
        table_name=os.environ["TABLE_NAME"],
        credential=ManagedIdentityCredential(),
    )


def trusted_device_id(event):
    # payload.deviceId가 아니라 IoT Hub가 제공한 인증된 기기 ID 사용.
    identity = (event.iothub_metadata or {}).get("connection-device-id")
    if identity is None:
        metadata = event.metadata or {}
        properties = metadata.get("SystemProperties", {})
        if isinstance(properties, str):
            properties = json.loads(properties)
        identity = metadata.get("iothub-connection-device-id")
        if identity is None and isinstance(properties, dict):
            identity = properties.get("iothub-connection-device-id")
    if not isinstance(identity, str) or not identity:
        raise RuntimeError("IoT Hub device metadata missing")
    return identity


@app.function_name(name="store_telemetry")
@app.event_hub_message_trigger(
    arg_name="event",
    event_hub_name="%IOTHUB_EVENTHUB_NAME%",
    connection="IOTHUB_CONNECTION",
    consumer_group="%IOTHUB_CONSUMER_GROUP%",
    cardinality="one",
)
@app.retry(
    strategy="exponential_backoff",
    max_retry_count="-1",
    minimum_interval="00:00:05",
    maximum_interval="00:01:00",
)
def store_telemetry(event: func.EventHubEvent):
    device = trusted_device_id(event)
    if device != os.environ["DEVICE_ID"]:
        return
    if event.enqueued_time is None or event.sequence_number is None:
        raise RuntimeError("IoT Hub event time or sequence missing")

    try:
        entity = build_entity(
            event.get_body(), device, event.enqueued_time,
            event.sequence_number, os.environ["IOTHUB_EVENTHUB_NAME"],
        )
    except (ValueError, TypeError, OverflowError, UnicodeError):
        # 잘못된 데이터가 파티션 전체를 영구 차단하지 않도록 건너뛴다.
        # 원본 보관은 별도 IoT Hub → Blob route가 담당한다.
        logging.warning("Invalid telemetry skipped: sequence=%s", event.sequence_number)
        return

    # 저장 실패는 잡아 숨기지 않는다. Functions가 재시도한다.
    table_client().upsert_entity(entity=entity, mode=UpdateMode.REPLACE)
    logging.info("Telemetry stored: received=%s sequence=%s",
                 entity["ReceivedAt"], entity["SequenceNumber"])


def detect_telemetry(event):
    """Separate consumer group: detector failures cannot block history storage."""
    device = trusted_device_id(event)
    if device != os.environ['DEVICE_ID']:
        return
    if event.enqueued_time is None or event.sequence_number is None:
        raise RuntimeError('IoT Hub event time or sequence missing')
    at = event.enqueued_time
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    activation = os.getenv('CYCLE_DETECTOR_START_AT')
    if activation and at < datetime.fromisoformat(activation.replace('Z', '+00:00')):
        # A new consumer group may initially traverse retained events. Do not read/write
        # cycle state for pre-migration history; the existing storage trigger keeps it.
        return
    from cycle_detector import summarize
    try:
        payload = json.loads(event.get_body())
        if payload.get('deviceId') != device:
            raise ValueError('device mismatch')
        record = {'payload': payload, 'enqueuedTime': at.astimezone(timezone.utc).isoformat(),
                  'deviceId': device, 'sequenceNumber': event.sequence_number}
        summarize(record)
    except (ValueError, TypeError, OverflowError, UnicodeError, AttributeError):
        logging.warning('Invalid detector telemetry skipped: sequence=%s', event.sequence_number)
        return
    from cycle_worker import process_telemetry
    # Propagate processing/storage errors so the checkpoint is retried, not silently lost.
    process_telemetry(record)


if os.getenv('CYCLE_DETECTOR_ENABLED', 'false').lower() == 'true':
    if not os.getenv('DETECTOR_CONSUMER_GROUP') or os.environ['DETECTOR_CONSUMER_GROUP'] == os.getenv('IOTHUB_CONSUMER_GROUP'):
        raise ValueError('Detector requires its own consumer group')
    activation = datetime.fromisoformat(os.environ['CYCLE_DETECTOR_START_AT'].replace('Z', '+00:00'))
    if activation.tzinfo is None:
        raise ValueError('Detector activation requires a timezone')

    @app.function_name(name='detect_cycle_completion')
    @app.event_hub_message_trigger(
        arg_name='event', event_hub_name='%IOTHUB_EVENTHUB_NAME%',
        connection='IOTHUB_CONNECTION', consumer_group='%DETECTOR_CONSUMER_GROUP%',
        cardinality='one',
    )
    @app.retry(strategy='exponential_backoff', max_retry_count='-1',
               minimum_interval='00:00:05', maximum_interval='00:01:00')
    def detect_cycle_completion(event: func.EventHubEvent):
        detect_telemetry(event)
