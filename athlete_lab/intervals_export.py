from datetime import date
from math import isfinite
import hashlib
import json
import re
from .comparative import profile_snapshot, platform_measurements, normalize_history

RAW_FILES = ("profile.json", "activities.json", "wellness.json", "events.json", "power_curves.json")
ACTIVITY_FIELDS = {"moving_time":"moving_seconds","elapsed_time":"elapsed_seconds","distance":"distance_m","icu_average_watts":"mean_power_w","icu_weighted_avg_watts":"np_w","icu_training_load":"training_load","icu_ftp":"platform_ftp_w","icu_intensity":"platform_intensity","p_max":"pmax_w","icu_w_prime":"w_prime_j","icu_pm_cp":"cp_w","average_heartrate":"mean_hr_bpm","average_cadence":"mean_cadence_rpm","decoupling":"decoupling","trimp":"trimp"}
WELLNESS_FIELDS = {"restingHR":"resting_hr_bpm","hrv":"hrv_rmssd_ms","hrvSDNN":"hrv_sdnn_ms","weight":"weight_kg","sleepSecs":"sleep_seconds","ctl":"platform_ctl","atl":"platform_atl","vo2max":"platform_vo2max","sleepScore":"sleep_score"}

def valid_num(x):
    return x if not isinstance(x, bool) and isinstance(x,(int,float)) and isfinite(x) else None

def day(x):
    if not isinstance(x, str):
        raise ValueError("Missing date")
    return date.fromisoformat(x[:10]).isoformat()

def checked_list(x):
    if not isinstance(x,list) or any(not isinstance(y,dict) for y in x):
        raise ValueError("Invalid collection")
    return x

def project(row, fields):
    return {dest: valid_num(row.get(src)) for src,dest in fields.items()}

def identity_check(row, athlete_id):
    for key in ("athlete_id","athleteId"):
        if key in row and row[key] is not None and str(row[key]) != athlete_id:
            raise ValueError("Cross-athlete payload")

def normalize_raw(athlete_id, payload, *, hashes=None, roster=None):
    """Caller explicitly chooses one coach-authorized athlete folder; no network or writes.
    payload maps original JSON filenames to parsed values; hashes map filenames to original byte SHA256.
    Optional roster must match success and hashes, else data is manual offline snapshot.
    """
    if not isinstance(athlete_id,str) or not re.fullmatch(r"i[0-9]+", athlete_id):
        raise ValueError("Invalid explicit athlete ID")
    profile = payload.get("profile.json")
    if not isinstance(profile,dict) or str(profile.get("id")) != athlete_id:
        raise ValueError("Profile identity mismatch")
    if roster is not None:
        if roster.get("schema_version") != 1 or roster.get("source") != "live_authorization":
            raise ValueError("Invalid roster")
        entries = [e for e in roster.get("entries",[]) if e.get("athlete_id")==athlete_id]
        if len(entries)!=1 or entries[0].get("status")!="success" or not hashes or set(hashes)!=set(RAW_FILES) or entries[0].get("raw_sha256") != hashes:
            raise ValueError("Snapshot authorization or integrity mismatch")
    coverage = {"authorization": "historical_roster_verified" if roster is not None else "manual_offline_snapshot",
                "listing_complete": False, "streams": "not_supplied", "snapshot_as_of": roster.get("as_of") if roster is not None else None}
    activities=[]
    ids=set()
    for a in checked_list(payload.get("activities.json",[])):
        identity_check(a,athlete_id)
        aid=a.get("id")
        if aid is None or isinstance(aid,bool) or str(aid) in ids: raise ValueError("Missing or duplicate activity ID")
        ids.add(str(aid))
        restricted = "not available via the api" in str(a.get("_note",a.get("note",""))).lower()
        metrics = {k: None for k in ACTIVITY_FIELDS.values()} if restricted else project(a, ACTIVITY_FIELDS)
        activities.append({"athlete_id":athlete_id,"activity_id":str(aid),"date":day(a.get("start_date_local") or a.get("start_date")),
                           "start_date_local":a.get("start_date_local"),"sport":a.get("type"),"source":"intervals_summary",
                           "signal_quality":"restricted" if restricted else "summary_only", "coverage":{"signal_quality":"restricted" if restricted else "summary_only","records_available":False},"records":[], "metrics":metrics})
    wellness=[]
    days=set()
    for w in checked_list(payload.get("wellness.json",[])):
        identity_check(w,athlete_id)
        d=day(w.get("id",w.get("date")))
        if d in days: raise ValueError("Duplicate wellness day")
        days.add(d)
        wellness.append({"athlete_id":athlete_id,"date":d,"source":"intervals_wellness",**project(w,WELLNESS_FIELDS)})
    curves=[]
    curve_payload=payload.get("power_curves.json",{})
    if not isinstance(curve_payload,dict): raise ValueError("Invalid power curves")
    for period in checked_list(curve_payload.get("periods",[])):
        pstart,pend=day(period["start"]),day(period["end"])
        if pstart>pend: raise ValueError("Invalid curve period")
        for kind,key in (("normal","data"),("fatigued","fatigued_data")):
            row={"athlete_id":athlete_id,"start":pstart,"end":pend,"kind":kind,
                 "source":"intervals_platform_curve","classification":"platform_reference","points":[],"models":[],"platform_metrics":platform_measurements({}),"status":"unavailable"}
            value=period.get(key)
            if isinstance(value,dict) and not value.get("_error"):
                items=checked_list(value.get("list",[]))
                if items:
                    item=items[0]
                    row["platform_metrics"]=platform_measurements(item)
                    sec=item.get("secs"); watts=item.get("watts"); wkg=item.get("watts_per_kg")
                    if isinstance(sec,list) and isinstance(watts,list) and len(sec)==len(watts):
                        row["points"]=[{"duration_seconds":s,"watts":valid_num(w),"watts_per_kg":valid_num(wkg[idx]) if isinstance(wkg,list) and len(wkg)==len(sec) else None}
                                       for idx,(s,w) in enumerate(zip(sec,watts)) if valid_num(s) is not None and s>0]
                        row["status"]="available" if any(p["watts"] is not None for p in row["points"]) else "unavailable"
                    for m in checked_list(item.get("powerModels") or []):
                        if m.get("type") in {"MS_2P","MORTON_3P","FFT_CURVES","ECP"}:
                            row["models"].append({"model_type":m["type"],"cp_w":valid_num(m.get("criticalPower")),
                                                  "w_prime_j":valid_num(m.get("wPrime")),"pmax_w":valid_num(m.get("pMax")),"ftp_w":valid_num(m.get("ftp"))})
            curves.append(row)
    coverage.update({"activity_count":len(activities),"restricted_activity_count":sum(a["signal_quality"]=="restricted" for a in activities),
                     "wellness_day_count":len(wellness),"curve_count":sum(c["status"]=="available" for c in curves),
                     "activity_first_day":min((a["date"] for a in activities),default=None),"activity_last_day":max((a["date"] for a in activities),default=None),
                     "missing_files":[f for f in RAW_FILES if f not in payload]})
    # No personal identifiers other than explicit local athlete ID, no location or free-text.
    return {"schema_version":1,"athlete_id":athlete_id,"coverage":coverage,"profile_snapshot":profile_snapshot(profile,coverage["snapshot_as_of"]),"activities":activities,"wellness":wellness,"power_curves":curves}


def read_athlete_directory(athlete_dir, athlete_id, *, roster=None, max_file_bytes=64*1024*1024):
    """Offline direct folder only; explicit path name must match selected athlete.
    Extract a coach-authorized artifact manually; this function never enumerates other athletes.
    """
    from pathlib import Path
    folder = Path(athlete_dir)
    if not isinstance(athlete_id,str) or not re.fullmatch(r"i[0-9]+", athlete_id):
        raise ValueError("Invalid explicit athlete ID")
    if folder.name != athlete_id or not folder.is_dir() or folder.is_symlink():
        raise ValueError("Selected folder must match athlete ID and cannot be a symlink")
    payload, hashes = {}, {}
    for name in RAW_FILES:
        candidate=folder/name
        if candidate.is_symlink(): raise ValueError("Symlink input not permitted")
        if not candidate.exists(): continue
        if not candidate.is_file() or candidate.stat().st_size > max_file_bytes:
            raise ValueError("Invalid or excessive raw JSON file")
        with candidate.open("rb") as stream:
            content=stream.read(max_file_bytes+1)
        if len(content)>max_file_bytes: raise ValueError("Excessive raw JSON file")
        hashes[name]=hashlib.sha256(content).hexdigest()
        payload[name]=json.loads(content)
    return normalize_raw(athlete_id,payload,hashes=hashes,roster=roster)


def main(argv=None):
    import argparse
    import os
    from pathlib import Path
    from datetime import datetime, timezone, timedelta
    parser=argparse.ArgumentParser(description="Export one explicitly selected athlete from authorized offline Intervals JSON")
    parser.add_argument("--raw-dir",required=True,help="Extracted artifact data/raw directory, or exactly selected athlete folder")
    parser.add_argument("--athlete-id",required=True)
    parser.add_argument("--roster",help="Optional original weekly_roster.json; validates selected success entry and hashes")
    parser.add_argument("--expected-as-of",help="Expected source snapshot date, e.g. 2026-12-27. Reject mismatched historical snapshots")
    parser.add_argument("--max-age-days",type=int,help="Optional freshness requirement for current operational use")
    parser.add_argument("--history-export",help="Explicit authorized single-athlete private history JSON (all/90d/42d/weekly); optional")
    parser.add_argument("--output",required=True,help="Private output JSON outside raw directory; refuses overwrite")
    args=parser.parse_args(argv)
    raw=Path(args.raw_dir)
    athlete_id=args.athlete_id
    if not re.fullmatch(r"i[0-9]+", athlete_id): parser.error("Invalid explicit athlete ID")
    if re.fullmatch(r"i[0-9]+",raw.name) and raw.name!=athlete_id:
        parser.error("Selected source folder identifies a different athlete")
    folder=raw if raw.name==athlete_id else raw/athlete_id
    roster=None
    if args.roster:
        roster_path=Path(args.roster)
        if roster_path.is_symlink() or roster_path.stat().st_size>8*1024*1024:
            parser.error("Invalid roster input")
        roster=json.loads(roster_path.read_text(encoding="utf-8"))
        as_of=date.fromisoformat(roster["as_of"])
        if args.expected_as_of and as_of!=date.fromisoformat(args.expected_as_of):
            parser.error("Snapshot as-of date does not match requested date")
        if args.max_age_days is not None:
            if args.max_age_days<0: parser.error("max-age-days must be nonnegative")
            age=(datetime.now(timezone.utc).date()-as_of).days
            if age<0 or age>args.max_age_days: parser.error("Snapshot date is stale or invalid")
    elif args.expected_as_of or args.max_age_days is not None:
        parser.error("Require a roster in order to verify freshness")
    result=read_athlete_directory(folder,athlete_id,roster=roster)
    if args.history_export:
        history_path=Path(args.history_export)
        if history_path.is_symlink() or not history_path.is_file() or history_path.stat().st_size>64*1024*1024:parser.error("Invalid private history input")
        result["historical_curves"]=normalize_history(json.loads(history_path.read_text(encoding="utf-8")),athlete_id)
        if args.expected_as_of and any(r["capture_date"]>args.expected_as_of for r in result["historical_curves"]):parser.error("History capture after requested as-of date")
    if roster is not None:
        if any(date.fromisoformat(a["date"]) > as_of for a in result["activities"]):
            parser.error("Activity date after snapshot as-of")
        result["coverage"]["source_coverage_start"]=(as_of-timedelta(days=42)).isoformat()
        result["coverage"]["source_coverage_end"]=as_of.isoformat()
    out=Path(args.output)
    if out.resolve().is_relative_to(raw.resolve()) or (out.exists() or out.is_symlink()):
        parser.error("Refusing overwrite or output within source directory")
    body=json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)
    # Exclusive creation; never replace an existing output.
    with os.fdopen(os.open(out,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="utf-8") as stream:
        stream.write(body+"\n")
    print("Selected single-athlete export complete; "+str(len(result["activities"]))+" summary activities. No true streams supplied.")

if __name__=="__main__":
    main()

