from athlete_lab.intervals_export import normalize_raw
import json

profile={"id":"i123","name":"SECRET","email":"SECRET"}
raw={"profile.json":profile,"activities.json":[{"id":"a1","athlete_id":"i123","start_date_local":"2026-01-01T09:00:00","icu_average_watts":0,"name":"SECRET","latlng":"SECRET"},{"id":"a2","start_date":"2026-01-02T09:00:00Z","note":"not available via the api","icu_average_watts":100}],"wellness.json":[{"id":"2026-01-01","hrv":42,"hrvSDNN":30,"comments":"SECRET"}],"power_curves.json":{"periods":[{"start":"2026-01-01","end":"2026-01-07","data":{"list":[{"secs":[5,60],"watts":[900,None],"powerModels":[{"type":"MORTON_3P","criticalPower":200}]}]},"fatigued_data":{"_error":"SECRET"}}]}}
result=normalize_raw("i123",raw)
assert result["activities"][0]["metrics"]["mean_power_w"]==0
assert result["activities"][1]["metrics"]["mean_power_w"] is None
assert result["activities"][0]["records"]==[]
assert result["wellness"][0]["hrv_rmssd_ms"]==42 and result["wellness"][0]["hrv_sdnn_ms"]==30
assert result["power_curves"][0]["points"][1]["watts"] is None
assert result["power_curves"][1]["status"]=="unavailable"
assert "SECRET" not in json.dumps(result)
for mutation in ({"profile.json":{"id":"i888"}},{"activities.json":[{"id":"a3","athlete_id":"i888","start_date":"2026-01-01"}]},{"activities.json":raw["activities.json"]*2}):
    try: normalize_raw("i123",{**raw,**mutation})
    except ValueError: pass
    else: raise AssertionError("Bad identity/duplicate not rejected")
try: normalize_raw("i123",raw,roster={"schema_version":1,"source":"live_authorization","entries":[{"athlete_id":"i123","status":"failed"}]})
except ValueError: pass
else: raise AssertionError("failed roster accepted")
print("10 source contract checks pass")


from pathlib import Path
import tempfile
import hashlib
from athlete_lab.intervals_export import read_athlete_directory, RAW_FILES
with tempfile.TemporaryDirectory() as temp:
    folder=Path(temp)/"i123";folder.mkdir()
    raw2={**raw,"events.json":[]}
    for f,v in raw2.items():
        (folder/f).write_text(json.dumps(v),encoding="utf-8")
    hashes={f:hashlib.sha256((folder/f).read_bytes()).hexdigest() for f in RAW_FILES}
    roster={"schema_version":1,"source":"live_authorization","as_of":"2026-01-07","entries":[{"athlete_id":"i123","status":"success","raw_sha256":hashes}]}
    result=read_athlete_directory(folder,"i123",roster=roster)
    assert result["coverage"]["authorization"]=="historical_roster_verified"
    (folder/"events.json").write_text("[{}]")
    try: read_athlete_directory(folder,"i123",roster=roster)
    except ValueError: pass
    else: raise AssertionError("changed raw file accepted")
    try: read_athlete_directory(folder,"i999")
    except ValueError: pass
    else: raise AssertionError("other athlete folder accepted")
print("3 additional folder/roster contract checks pass")


import subprocess,sys
with tempfile.TemporaryDirectory() as temp:
    base=Path(temp); root=base/"raw";root.mkdir(); folder=root/"i123";folder.mkdir()
    for f,v in {**raw,"events.json":[]}.items():
        (folder/f).write_text(json.dumps(v),encoding="utf-8")
    hashes={f:hashlib.sha256((folder/f).read_bytes()).hexdigest() for f in RAW_FILES}
    roster={"schema_version":1,"source":"live_authorization","as_of":"2026-01-07","entries":[{"athlete_id":"i123","status":"success","raw_sha256":hashes}]}
    rp=base/"weekly_roster.json";rp.write_text(json.dumps(roster))
    out=base/"export.json"
    cmd=[sys.executable,"-B","-m","athlete_lab.intervals_export","--raw-dir",str(root),"--athlete-id","i123","--roster",str(rp),"--output",str(out)]
    def run(extra=()):return subprocess.run([*cmd,*extra],capture_output=True,text=True)
    assert run(["--expected-as-of","2026-01-08"]).returncode!=0
    assert not out.exists()
    assert run(["--expected-as-of","2026-01-07"]).returncode==0
    payload=json.loads(out.read_text())
    assert payload["coverage"]["source_coverage_end"]=="2026-01-07" and payload["activities"][0]["metrics"]["mean_power_w"]==0
    assert out.stat().st_mode&0o777==0o600
    assert run().returncode!=0
    assert (folder/"profile.json").exists()
print("4 additional CLI export/freshness/no-overwrite/private-mode checks pass")

