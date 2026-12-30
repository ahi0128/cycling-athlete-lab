"""Local-only browser UI. Uploaded bytes stay in memory, are not persisted or transmitted."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse, base64, json, re, secrets, webbrowser
from .fit_input import parse_fit
from .analysis import analyze, MODES, num, iso_day
from .comparative import clean_measurements, number, day, capture_time

ROOT = Path(__file__).resolve().parents[1]
TOKEN = secrets.token_urlsafe(24)
MAX_BODY = 64 * 1024 * 1024
ID = re.compile(r"(?:i[0-9]{1,15}|local-[A-Za-z0-9_-]{1,32}|demo)")
METRIC_FIELDS = {"moving_seconds","elapsed_seconds","distance_m","mean_power_w","np_w","training_load","platform_ftp_w","platform_intensity","pmax_w","w_prime_j","cp_w","mean_hr_bpm","mean_cadence_rpm","decoupling","trimp"}
WELLNESS_FIELDS = {"resting_hr_bpm","hrv_rmssd_ms","hrv_sdnn_ms","weight_kg","sleep_seconds","platform_ctl","platform_atl","platform_vo2max","sleep_score"}
COVERAGE_FIELDS = {"authorization","listing_complete","streams","snapshot_as_of","activity_count","restricted_activity_count","wellness_day_count","curve_count","activity_first_day","activity_last_day","missing_files","source_coverage_start","source_coverage_end"}

def clean_envelope(data, aid):
    if not isinstance(data,dict) or data.get("schema_version")!=1 or data.get("athlete_id")!=aid:raise ValueError("Intervals 檔案與目前選手 ID 不符")
    def row_id(r):
        if not isinstance(r,dict) or r.get("athlete_id")!=aid:raise ValueError("混入不同選手資料")
    activities=[];wellness=[];curves=[]
    for r in data.get("activities",[]):
        row_id(r)
        if r.get("records"):raise ValueError("Intervals 摘要不能當逐秒資料")
        if not isinstance(r.get("metrics"),dict):raise ValueError("活動摘要格式錯誤")
        if not isinstance(r.get("activity_id"),str) or not r["activity_id"]:raise ValueError("活動 ID 遺失")
        restricted=r.get("signal_quality")=="restricted"
        activities.append({"athlete_id":aid,"activity_id":r["activity_id"],"date":iso_day(r["date"]).isoformat(),
                           "source":"intervals_summary","signal_quality":"restricted" if restricted else "summary_only",
                           "metrics":{k:None if restricted else num(r["metrics"].get(k)) for k in METRIC_FIELDS},"records":[]})
    for r in data.get("wellness",[]):
        row_id(r)
        wellness.append({"athlete_id":aid,"date":iso_day(r["date"]).isoformat(),"source":"intervals_wellness",
                         **{k:num(r.get(k)) for k in WELLNESS_FIELDS}})
    if len({r["date"] for r in wellness})!=len(wellness):raise ValueError("重複恢復日期")
    history=[]
    for r in list(data.get("power_curves",[]))+list(data.get("historical_curves",[])):
        row_id(r)
        if r.get("kind") not in {"normal","fatigued"}:raise ValueError("功率曲線分類錯誤")
        points=[]
        for p in r.get("points",[]):
            sec=num(p.get("duration_seconds"))
            if sec is not None and sec>0:
                points.append({"duration_seconds":sec,"watts":number(p.get("watts"),3500),"watts_per_kg":number(p.get("watts_per_kg"),100)})
        models=[{"model_type":p["model_type"],**{k:num(p.get(k)) for k in ("cp_w","w_prime_j","pmax_w","ftp_w")}}
                for p in r.get("models",[]) if p.get("model_type") in {"MS_2P","MORTON_3P","FFT_CURVES","ECP"}]
        pm=r.get("platform_metrics",{});pm=pm if isinstance(pm,dict) else {}
        historical=r in data.get("historical_curves",[])
        start=day(r["start"]) if r.get("start") else None;end=day(r["end"]) if r.get("end") else None
        if historical:
            period=r.get("period");snap=r["snapshot_at"];_,capture_day=capture_time(snap)
            if period not in {"all","90d","42d","weekly"} or (end and end>capture_day) or (start and start>capture_day) or (start and end and start>end):raise ValueError("歷史期間錯誤")
            boundary_days=(iso_day(end)-iso_day(start)).days+1 if start and end else None
        else:
            if start is None or end is None or start>end:raise ValueError("週期日期錯誤")
        row={"athlete_id":aid,"start":start,"end":end,
                       "kind":r["kind"],"source":"intervals_platform_curve","classification":"platform_reference",
                       "status":"available" if any(x["watts"] is not None or x["watts_per_kg"] is not None for x in points) else "unavailable","points":points,"models":models,
                       "platform_metrics":clean_measurements(pm)}
        if historical:
            if r.get("status")=="unavailable":row.update(status="unavailable",points=[],models=[],platform_metrics=clean_measurements({}))
            row.update(period=period,snapshot_at=snap,capture_date=capture_day,source="explicit_private_history",boundary_days=boundary_days);history.append(row)
        else:curves.append(row)
    if len({(r["period"],r["start"],r["end"],r["snapshot_at"]) for r in history})!=len(history):raise ValueError("重複歷史期間")
    snap=data.get("profile_snapshot",{});snap=snap if isinstance(snap,dict) else {}
    weight=number(snap.get("weight_kg"),160)
    snapshot={"snapshot_at":day(snap["snapshot_at"]) if snap.get("snapshot_at") else None,"weight_kg":weight if weight and weight>=25 else None,"ride_ftp_w":number(snap.get("ride_ftp_w"),1000),"source":"current_profile_snapshot_not_historical_measurement","weight_source":snap.get("weight_source") if snap.get("weight_source") in {"profile.icu_weight","profile.weight"} else None,"ftp_source":"profile.sportSettings.Ride.ftp" if snap.get("ftp_source")=="profile.sportSettings.Ride.ftp" else None}
    coverage=data.get("coverage",{})
    return {"schema_version":1,"athlete_id":aid,"activities":activities,"wellness":wellness,"power_curves":curves,"historical_curves":history,"profile_snapshot":snapshot,
            "coverage":{k:coverage.get(k) for k in COVERAGE_FIELDS} if isinstance(coverage,dict) else {}}

def demo():
    aid="demo"
    dates=("2026-12-01","2026-12-08","2026-12-15")
    rides=[];well=[]
    for j,d in enumerate(dates):
        # Deterministic synthetic series, deliberately not plausible athlete records.
        records=[{"t":i,"power":float(180+j*12+(600 if i%300<5 else 200 if i%300<20 else 0)),
                  "cadence":90.+(i%25),"hr":120.+(i%30),"speed":None,"altitude":None} for i in range(1200)]
        rides.append({"athlete_id":aid,"activity_id":f"synthetic-{j}","date":d,"source":"synthetic","records":records})
        well.append({"athlete_id":aid,"date":d,"source":"synthetic","weight_kg":65.0,"hrv_rmssd_ms":50.+j*2,"resting_hr_bpm":55.-j,
                     "platform_ctl":None,"platform_atl":None})
    return {"schema_version":1,"athlete_id":aid,"activities":[],"wellness":well,"power_curves":[],"coverage":{"authorization":"synthetic_demo"}},rides

def payload_analysis(body):
    aid=body.get("athlete_id","")
    mode=body.get("mode")
    if mode not in MODES:raise ValueError("請選擇分析專項")
    if body.get("demo") is True:
        data,rides=demo()
        result=analyze(data,mode,rides)
        result["demo"]=True
    else:
        if not isinstance(aid,str) or not ID.fullmatch(aid) or aid=="demo":raise ValueError("請輸入 i開頭的Intervals ID 或 local-代碼")
        if body.get("confirm_bind") is not True:raise ValueError("請先確認全部資料屬於同一位選手")
        data={"schema_version":1,"athlete_id":aid,"activities":[],"wellness":[],"power_curves":[],"coverage":{}}
        rides=[]; files=body.get("files",[])
        if not isinstance(files,list) or len(files)>24:raise ValueError("單次最多24個檔案")
        json_seen=False
        for f in files:
            content=base64.b64decode(f["data"],validate=True)
            if f["kind"]=="json":
                if json_seen:raise ValueError("一次只允許一份單人 Intervals 匯出")
                data=clean_envelope(json.loads(content),aid);json_seen=True
            elif f["kind"]=="fit":
                rides.append(parse_fit(content,aid,body.get("timezone","Asia/Taipei")))
            else:raise ValueError("不支援的資料格式")
        if not files:raise ValueError("請選擇 FIT 或 Intervals 匯出 JSON")
        weights=[]
        if body.get("weight") is not None:
            value=num(body["weight"]);day=body.get("weight_date")
            if value is None or not 25<=value<=160 or not day:raise ValueError("體重需有實測日期和合理數值")
            weights=[{"date":iso_day(day).isoformat(),"weight_kg":value}]
        tests=[]
        for t in body.get("tests",[]):
            if not isinstance(t,dict):raise ValueError("測驗格式不符")
            if t.get("athlete_id",aid)!=aid:raise ValueError("測驗選手 ID 不符")
            metric=t.get("metric")
            if metric not in {"max_effort","ftp_w","cp_w","w_prime_j","wprime_tau_s","map_w","pmax_w","f200_s","standing250_s","standing333_s","standing1km_s","ip3km_s","ip4km_s","itt20km_s","vo2max_ml_kg_min","lactate_mmol_l"}:raise ValueError("未知測驗指標")
            tests.append({"athlete_id":aid,"metric":metric,"date":iso_day(t["date"]).isoformat(),
                          "value":num(t.get("value")),"duration_s":num(t.get("duration_s")),"watts":num(t.get("watts")),
                          "activity_id":str(t.get("activity_id",""))[:128],"confirmed":t.get("confirmed") is True,
                          "confirmed_max":t.get("confirmed_max") is True,
                          "evidence":str(t.get("evidence",""))[:100] if t.get("evidence") else None,
                          "recovery_power_w":num(t.get("recovery_power_w")),"recovery_tolerance_w":num(t.get("recovery_tolerance_w"))})
        result=analyze(data,mode,rides,body.get("date_from") or None,body.get("date_to") or None,weights,tests)
    result["references"]=json.loads((ROOT/"reference"/"sources.json").read_text(encoding="utf-8"))
    return result

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,status,body,ctype):
        self.send_response(status);self.send_header("Content-Type",ctype)
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
    def json_reply(self,status,data):
        self.reply(status,json.dumps(data,ensure_ascii=False,allow_nan=False).encode(),"application/json; charset=utf-8")
    def local_host(self):
        port=self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}",f"localhost:{port}"}
    def do_GET(self):
        if not self.local_host():return self.json_reply(403,{"error":"僅允許本機"})
        if self.path=="/":
            self.reply(200,(ROOT/"athlete_lab"/"index.html").read_text(encoding="utf-8").replace("__TOKEN__",TOKEN).encode(),"text/html; charset=utf-8")
        elif self.path=="/health":self.json_reply(200,{"status":"local_only"})
        else:self.json_reply(404,{"error":"not_found"})
    def do_POST(self):
        if self.path!="/api/analyze" or self.headers.get("X-Lab-Token")!=TOKEN:
            return self.json_reply(403,{"error":"未授權本機請求"})
        # Host validation prevents DNS rebinding; the UI is intentionally not a public service.
        port=self.server.server_port
        if self.headers.get("Host") not in {f"127.0.0.1:{port}",f"localhost:{port}"}:
            return self.json_reply(403,{"error":"僅允許本機"})
        if self.headers.get("Origin") not in (None,f"http://127.0.0.1:{port}",f"http://localhost:{port}"):
            return self.json_reply(403,{"error":"僅允許本機同源"})
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 1<=length<=MAX_BODY:raise ValueError("檔案總大小超過限制")
            data=payload_analysis(json.loads(self.rfile.read(length)))
            self.json_reply(200,data)
        except (ValueError,KeyError,TypeError,ImportError) as e:
            self.json_reply(400,{"error":str(e)[:180]})
        except Exception:
            # Don't expose filenames, paths, payload or stack traces from an uploaded dataset.
            self.json_reply(400,{"error":"資料解析失敗；確認檔案格式、完整性及 FIT 依賴"})

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--port",type=int,default=8765);p.add_argument("--open",action="store_true")
    args=p.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as s:
        print(f"個人分析工作站（只限本機） http://127.0.0.1:{s.server_port}")
        if args.open:webbrowser.open(f"http://127.0.0.1:{s.server_port}")
        s.serve_forever()

if __name__=="__main__":main()
