"""5초 telemetry를 Table의 한 행으로 변환. Azure와 무관한 계산 부분."""
import hashlib
import json
import math
from datetime import timezone
from urllib.parse import quote


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("numeric field required")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


def build_entity(body, device, received, sequence, source):
    payload = json.loads(body)
    if not isinstance(payload, dict) or payload.get("deviceId") != device:
        raise ValueError("payload device mismatch")
    samples = payload.get("samples")
    if not isinstance(samples, list) or not 1 <= len(samples) <= 1000:
        raise ValueError("invalid sample list")
    count = payload.get("sampleCount")
    if type(count) is not int or count != len(samples):
        raise ValueError("sampleCount mismatch")

    axes = {axis: [] for axis in "xyz"}
    previous_time = None
    for sample in samples:
        if not isinstance(sample, dict):
            raise ValueError("invalid sample")
        sample_time = number(sample.get("t"))
        if sample_time < 0 or (previous_time is not None and sample_time < previous_time):
            raise ValueError("invalid sample time order")
        previous_time = sample_time
        for axis in axes:
            axes[axis].append(number(sample.get(axis)))

    means = {axis: math.fsum(values) / count for axis, values in axes.items()}
    variances = {
        axis: math.fsum((value - means[axis]) ** 2 for value in values) / count
        for axis, values in axes.items()
    }
    rms = {axis: math.sqrt(variance) for axis, variance in variances.items()}
    total_rms = number(math.sqrt(math.fsum(variances.values())))
    # Functions의 EnqueuedTimeUtc는 UTC. 시간대가 생략된 값도 UTC로 처리.
    received = received.replace(tzinfo=timezone.utc) if received.tzinfo is None else received
    received = received.astimezone(timezone.utc)
    iso_time = received.isoformat(timespec="microseconds").replace("+00:00", "Z")
    # 같은 이벤트를 재처리하면 같은 키가 생성되어 upsert로 중복을 방지한다.
    event_key = hashlib.sha256(
        json.dumps([source, device, iso_time, str(sequence)], separators=(",", ":")).encode()
        + b"\0" + body
    ).hexdigest()[:24]
    return {
        "PartitionKey": quote(device, safe="") + "|" + received.strftime("%Y%m%d"),
        "RowKey": received.strftime("%Y%m%dT%H%M%S%fZ") + "-" + event_key,
        "SchemaVersion": 1,
        "DeviceId": device,
        "Source": source,
        "ReceivedAt": iso_time,
        "SequenceNumber": str(sequence),
        "SampleCount": count,
        "XMean": means["x"], "YMean": means["y"], "ZMean": means["z"],
        "XRms": rms["x"], "YRms": rms["y"], "ZRms": rms["z"],
        "VibrationRms": total_rms,
        "Temperature": number(payload.get("temperature")),
        "Pressure": number(payload.get("pressure")),
    }
