"""Decode only selected cycling FIT records; no GPS, serial or device metadata."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import hashlib
import io
import math

MAX_FIT_BYTES = 16 * 1024 * 1024
MAX_RECORDS = 500_000

def num(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None

def parse_fit(data, athlete_id, tz="Asia/Taipei"):
    """The operator must bind the FIT file to the selected athlete; FIT identity is not proof."""
    if not data or len(data) > MAX_FIT_BYTES:
        raise ValueError("FIT file empty or too large")
    from fitparse import FitFile
    zone = ZoneInfo(tz)
    records, sports = [], set()
    start = None
    fit = FitFile(io.BytesIO(data), check_crc=True)
    for message in fit.get_messages(("record", "session")):
        if message.name == "session":
            sport = message.get_value("sport")
            if sport is not None: sports.add(str(sport).lower())
            continue
        if len(records) >= MAX_RECORDS:
            raise ValueError("FIT record limit exceeded")
        values = message.get_values()
        ts = values.get("timestamp")
        if not isinstance(ts, datetime):
            continue  # can't use untimed samples; never fabricate timestamps
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        epoch = ts.timestamp()
        if start is None:
            start = epoch
        if records and epoch - start <= records[-1]["t"]:
            raise ValueError("duplicate or out-of-order FIT timestamp")
        power = num(values.get("power"))
        cadence = num(values.get("cadence"))
        hr = num(values.get("heart_rate"))
        speed = num(values.get("enhanced_speed"))
        if speed is None: speed = num(values.get("speed"))
        altitude = num(values.get("enhanced_altitude"))
        if altitude is None: altitude = num(values.get("altitude"))
        records.append({"t": epoch - start, "power": power if power is not None and 0 <= power <= 3500 else None,
                        "cadence": cadence if cadence is not None and 0 <= cadence <= 250 else None,
                        "hr": hr if hr is not None and 25 <= hr <= 260 else None,
                        "speed": speed if speed is not None and 0 <= speed <= 45 else None, "altitude": altitude})
    if sports and sports != {"cycling"}:
        raise ValueError("FIT is not a single cycling activity")
    if not records:
        raise ValueError("FIT has no timestamped records")
    start_dt = datetime.fromtimestamp(start, timezone.utc).astimezone(zone)
    return {"athlete_id": athlete_id, "activity_id": "fit_" + hashlib.sha256(data).hexdigest(),
            "date": start_dt.date().isoformat(), "start_date_local": start_dt.isoformat(),
            "source": "fit_manual", "sport": "cycling" if sports else "operator_bound_cycling",
            "signal_quality": "timestamped_records",
            "records": records, "metrics": {}}
