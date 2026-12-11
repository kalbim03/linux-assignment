"""Shared algorithm definitions ported from the verified Phase 7/9/10/12 baseline."""
from datetime import datetime
from decimal import Decimal
import json
import math
from statistics import fmean,pstdev
def quality(status, raw, configs, equal_time=False):
    if status != "OK":
        return "SENSOR_ERROR", None, None, "SENSOR_" + status
    if len(configs) != 1 or configs[0][-1] not in ("APPROVED", "DRAFT"):
        return "SUSPECT", None, None, "CALIBRATION_UNAVAILABLE"
    if raw is None:
        return "INVALID", None, None, "MISSING_DISTANCE"
    _, height, offset, dmin, dmax, lmin, lmax, _ = configs[0]
    corrected = Decimal(str(raw)) + Decimal(str(offset))
    level = Decimal(str(height)) - corrected
    if not (Decimal(str(dmin)) <= corrected <= Decimal(str(dmax))
            and Decimal(str(lmin)) <= level <= Decimal(str(lmax))):
        return "INVALID", str(corrected), None, "PHYSICAL_RANGE"
    if equal_time:
        return "SUSPECT", str(corrected), None, "EQUAL_EVENT_TIME"
    return "VALID", str(corrected), str(level), None

NAMES = ("water_level_cm", "delta_level_cm", "rate_cm_per_sec", "mean_30s", "mean_60s",
         "std_60s", "max_60s", "trend_60s", "high_level_duration_s")

def extract_run(run, member, manifest, threshold, *, device_id, sensor_id):
    history = []
    previous_key = None
    newest = None
    for sample in run["samples"]:
        t = datetime.fromisoformat(sample["measured_at"])
        level = sample["water_level_cm"]
        mid = sample["message_id"]
        device = json.loads(sample["wire_utf8"])["device_id"]
        key = (device, sample["calibration_id"], sample["continuity_key"])
        row = dict(run_id=run["run_id"], split=member["split"], sensor_id=sensor_id if device == device_id else None,
                   calibration_id=key[1], calibration_version=manifest["calibration_version"],
                   continuity_key=key[2], measured_at=sample["measured_at"], target_id=mid,
                   status="NOT_READY", features=dict.fromkeys(NAMES), input_ids=[])
        if newest is not None and t <= newest:
            row["reason"] = "NON_INCREASING_TIME"
            yield row
            continue
        if previous_key != key or (newest is not None and (t-newest).total_seconds() > 10):
            history.clear()
        newest, previous_key = t, key
        if (sample["quality"] != "VALID" or type(level) not in (int, float) or not math.isfinite(level)
                or device != device_id or key[1] is None or not key[2]):
            history.clear()
            row["reason"] = "INELIGIBLE_TARGET"
            yield row
            continue
        history.append((t, level, mid))
        window = [p for p in history if (t-p[0]).total_seconds() <= 60]
        recent = [p for p in window if (t-p[0]).total_seconds() <= 30]
        row["input_ids"] = [p[2] for p in window]
        if ((t-history[0][0]).total_seconds() < 60 or len(window) < 11 or len(recent) < 6
                or (t-window[0][0]).total_seconds() < 55
                or (t-recent[0][0]).total_seconds() < 25):
            row["reason"] = "INSUFFICIENT_WINDOW"
            yield row
            continue
        times = [(p[0]-window[0][0]).total_seconds() for p in window]
        levels = [p[1] for p in window]
        mean_time, mean_level = fmean(times), fmean(levels)
        trend = sum((x-mean_time)*(y-mean_level) for x, y in zip(times, levels)) / sum(
            (x-mean_time)**2 for x in times)
        delta = level-levels[-2]
        duration = None
        if threshold is not None:
            first = len(history)
            while first and history[first-1][1] >= threshold:
                first -= 1
            duration = (t-history[first][0]).total_seconds() if first < len(history) else 0.0
            earliest = min(len(history)-len(window), max(0, first-1))
            row["input_ids"] = [p[2] for p in history[earliest:]]
        row["features"] = dict(zip(NAMES, (level, delta, delta/(times[-1]-times[-2]),
                                           fmean(p[1] for p in recent), mean_level, pstdev(levels),
                                           max(levels), trend, duration)))
        row.update(status="READY" if threshold is not None else "NOT_READY",
                   reason=None if threshold is not None else "NO_HIGH_LEVEL_THRESHOLD")
        yield row

def evaluate(rules, values):
    matched = [name for name, terms in rules.items()
               if all(values[field] >= limit for field, limit in terms)]
    return dict(status="ANOMALY" if matched else "NORMAL", executed=True, matched=matched,
                observed={field: values[field] for terms in rules.values() for field, _ in terms})

def unavailable(reason):
    return dict(status="NOT_READY", executed=False, reason=reason, matched=None)

def history_features(history, plateau_level, plateau_range, swing):
    end = history[-1][0]
    low = high = history[-1][1]
    seconds = 0.0
    for t, level in reversed(history):
        low, high = min(low, level), max(high, level)
        if low < plateau_level or high-low > plateau_range:
            break
        seconds = (end-t).total_seconds()
    recent = [level for t, level in history if (end-t).total_seconds() <= 30]
    directions = [b > a for a, b in zip(recent, recent[1:]) if abs(b-a) >= swing]
    return dict(stable_elevated_seconds=seconds,
                large_reversals_30s=sum(a != b for a, b in zip(directions, directions[1:])))

TYPES = {"HIGH_WATER_LEVEL": "HIGH_LEVEL", "RAPID_RISE": "RAPID_RISE",
         "SUSTAINED_HIGH": "SUSTAINED_HIGH_LEVEL", "DRAINAGE_DELAY": "DRAINAGE_DELAY_SUSPECTED",
         "IRREGULAR_PATTERN": "IRREGULAR_PATTERN"}

def fusion(models):
    if set(models) != {"A","B","C"}:
        raise ValueError("Incomplete model set")
    for data in models.values():
        if data["status"] not in ("NORMAL","ANOMALY","ERROR","UNAVAILABLE","NOT_READY"):
            raise ValueError("Invalid model status")
        if data["status"] in ("NORMAL","ANOMALY") and not data["executed"]:
            raise ValueError("Unexecuted decision")
        score = data.get("decision_function")
        if score is not None and (not data["executed"] or not math.isfinite(score)):
            raise ValueError("Invalid model score")
    states = [m["status"] for m in models.values()]
    if "ANOMALY" in states:
        kinds = {TYPES[k] for m in models.values() for k in (m.get("matched") or [])}
        return "ANOMALY", sorted(kinds or {"UNKNOWN_ANOMALY"})
    for blocked in ("ERROR", "UNAVAILABLE", "NOT_READY"):
        if blocked in states:
            return blocked, []
    if states != ["NORMAL"]*3:
        raise ValueError("Unexpected model states")
    return "NORMAL", []
