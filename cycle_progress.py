"""Track dashboard estimates from telemetry without changing SMS decisions."""
from math import isfinite

QUIET_RMS = 0.008
ACTIVE_RMS = 0.012
SPIN_RMS = 0.04
IDLE_SECONDS = 60


def observe_idle(state, timestamp, rms, gap):
    if gap:
        state.pop('idle_since', None)
        state.pop('idle_exit', None)
    if rms < QUIET_RMS:
        state.setdefault('idle_since', timestamp)
        return
    idle_since = state.pop('idle_since', None)
    if idle_since is not None and timestamp - idle_since >= IDLE_SECONDS:
        state['idle_exit'] = timestamp


def knows_start(state, timestamp):
    idle_exit = state.get('idle_exit')
    return idle_exit is not None and 0 <= timestamp - idle_exit <= 60


def observe_stage(detection, timestamp, rms, temperature, started_at, gap):
    if detection.get('drying_started_at') is not None:
        return
    progress = detection.setdefault('progress', {})
    if gap:
        progress.clear()
    minute = int(timestamp // 60)
    buckets = progress.setdefault('minutes', [])
    if not buckets or buckets[-1][0] != minute:
        buckets.append([minute, 0, 0, 0, 0.0, 0])
    buckets[:] = [bucket for bucket in buckets if bucket[0] >= minute - 23]
    bucket = buckets[-1]
    bucket[1] += 1
    bucket[2] += rms >= SPIN_RMS
    bucket[3] += rms >= ACTIVE_RMS
    if type(temperature) in (int, float) and isfinite(temperature) and -40 <= temperature <= 85:
        bucket[4] += temperature
        bucket[5] += 1

    completed = buckets[:-1]
    if not completed:
        return
    previous = completed[-1]
    if (previous[1] >= 8 and previous[2] / previous[1] >= 0.75
            and (not detection.get('start_known') or previous[0] * 60 - started_at >= 70 * 60)):
        earlier_spin = progress.get('spin_minute', minute)
        readings = [b[4] / b[5] for b in completed if b[0] > earlier_spin and b[5] >= 8]
        warming = len(readings) >= 4 and readings[-1] - min(readings) >= 0.4
        if not progress.get('transition_at') or not warming:
            progress['spin_minute'] = previous[0]
            progress.pop('transition_at', None)
    spin_minute = progress.get('spin_minute')
    if spin_minute is None or minute - spin_minute > 24:
        progress.pop('spin_minute', None)
        progress.pop('transition_at', None)
        return

    after_spin = [b for b in completed if b[0] > spin_minute and b[1] >= 8]
    movement = [b for b in after_spin if b[3] >= 3 and b[2] / b[1] < 0.5]
    if len(movement) >= 2:
        transition_at = max(started_at, movement[0][0] * 60)
        progress['transition_at'] = transition_at
    temperatures = [(b[0], b[4] / b[5]) for b in after_spin if b[5] >= 8]
    if len(movement) < 3 or len(temperatures) < 6 or movement[-1][0] < minute - 3:
        return
    baseline = min(t for _, t in temperatures[:-3])
    recent = [t for _, t in temperatures[-3:]]
    if recent[-1] - baseline >= 1.0 and recent[0] - baseline >= 0.4 and recent[-1] > recent[0]:
        detection['drying_started_at'] = transition_at
        detection.pop('progress', None)
