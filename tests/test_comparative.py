import unittest
from athlete_lab.comparative import normalize_history, comparative_profile, profile_snapshot, clean_measurements
from athlete_lab.app import clean_envelope
from athlete_lab.analysis import analyze
from athlete_lab.intervals_export import normalize_raw
def item(power):
    return {"secs":[30,60,180,300,600,1200,3600,7200],"watts":[power]*8,"watts_per_kg":[power/60]*8,
        "mapPlot":{"mapWatts":320,"map":5.1,"mapSecs":240,"poR2":0.9},"vo2max_5m":55,
        "powerModels":[{"type":"FFT_CURVES","criticalPower":200,"wPrime":10000,"ftp":210,"pMax":800},{"type":"MORTON_3P","criticalPower":245,"wPrime":15000,"ftp":230,"pMax":900}]}
def row(period,start,end,power=300,status="available"):
    return {"period":period,"snapshot_at":"2026-02-12","period_start":start,"period_end":end,"payload":{"list":[item(power)]},"source_status":status}
class ComparativeTest(unittest.TestCase):
    def test_history_and_snapshot(self):
        raw={"profile.json":{"id":"i123","icu_weight":60,"sportSettings":[{"types":["Ride"],"ftp":220},{"types":["Run"],"ftp":500}]}}
        d=normalize_raw("i123",raw)
        history={"schema_version":1,"athlete_id":"i123","history":[row("all",None,"2026-02-12",200),row("42d","2026-01-01","2026-02-12",300),row("90d",None,None,status="unavailable")]}
        d["historical_curves"]=normalize_history(history,"i123")
        res=analyze(clean_envelope(d,"i123"),"road")["comparative"]
        self.assertEqual(res["snapshot"]["ride_ftp_w"],220)
        self.assertEqual(res["snapshot"]["weight_kg"],60)
        self.assertEqual(res["coverage"],{"all":1,"90d":0,"42d":1,"weekly":0})
        m=res["periods"][0]["models"][0]
        self.assertAlmostEqual(m["cp_wkg_snapshot"],3.333)
        self.assertAlmostEqual(m["cp_map_ratio_pct"],62.5)
        self.assertTrue(any(w["reason"]=="engineering_cross_model_review" for w in res["warnings"]))
        self.assertTrue(any(w["reason"]=="recent_exceeds_alltime_source_conflict" for w in res["warnings"]))
        self.assertTrue(any(w["reason"]=="nominal_window_vs_inclusive_dates" for w in res["warnings"]))
        self.assertEqual(res["periods"][1]["boundary_days"],43)
    def test_cli_http_history(self):
        import tempfile, subprocess, sys, json, threading, base64
        from pathlib import Path
        from urllib.request import Request,urlopen
        from http.server import ThreadingHTTPServer
        from athlete_lab.app import Handler,TOKEN
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); raw=root/"raw"; folder=raw/"i123";folder.mkdir(parents=True)
            (folder/"profile.json").write_text(json.dumps({"id":"i123","icu_weight":60}))
            hist=root/"history.json";out=root/"private.json"
            hist.write_text(json.dumps({"schema_version":1,"athlete_id":"i123","history":[row("all",None,None)]}))
            subprocess.run([sys.executable,"-m","athlete_lab.intervals_export","--raw-dir",str(raw),"--athlete-id","i123","--history-export",str(hist),"--output",str(out)],check=True,capture_output=True)
            with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                body={"mode":"road","athlete_id":"i123","confirm_bind":True,"files":[{"kind":"json","data":base64.b64encode(out.read_bytes()).decode()}]}
                request=Request(f"http://127.0.0.1:{server.server_port}/api/analyze",data=json.dumps(body).encode(),headers={"X-Lab-Token":TOKEN,"Content-Type":"application/json"})
                with urlopen(request,timeout=5) as resp:
                    result=json.load(resp)
                    self.assertEqual(result["comparative"]["coverage"]["all"],1)
                    self.assertEqual(result["comparative"]["periods"][0]["platform_metrics"]["map_watts"],320)
                server.shutdown();thread.join()
    def test_same_day_captures_and_taipei_cutoff(self):
        first=row("all",None,None,400);first["snapshot_at"]="2026-02-11T18:10:00+00:00"
        second=row("all",None,None,300);second["snapshot_at"]="2026-02-12T08:05:00+08:00"
        recent=row("42d","2026-01-01","2026-02-12",350);recent["snapshot_at"]="2026-02-11T18:10:00+00:00"
        raw={"schema_version":1,"athlete_id":"i123","history":[first,second,recent]}
        r=analyze(clean_envelope({"schema_version":1,"athlete_id":"i123","historical_curves":normalize_history(raw,"i123")},"i123"),"road")["comparative"]
        self.assertEqual(len(r["historical_observations"]),3)
        self.assertEqual(len([p for p in r["periods"] if p["period"]=="all"]),1)
        self.assertEqual(next(p for p in r["periods"] if p["period"]=="all")["snapshot_at"],second["snapshot_at"])
        self.assertTrue(any(w["reason"]=="alltime_correction_review" for w in r["warnings"]))
        self.assertTrue(any(w["reason"]=="recent_exceeds_alltime_source_conflict" for w in r["warnings"]))
    def test_map_weight_mismatch(self):
        raw=item(300);raw["weight"]=60;raw["mapPlot"]["map"]=4
        a=row("all",None,None);a["payload"]["list"]=[raw]
        d={"schema_version":1,"athlete_id":"i123","historical_curves":normalize_history({"schema_version":1,"athlete_id":"i123","history":[a]},"i123")}
        r=analyze(clean_envelope(d,"i123"),"road")["comparative"]
        self.assertTrue(any(w["reason"]=="map_weight_unit_mismatch_review" for w in r["warnings"]))
        self.assertIsNone(r["periods"][0]["models"][0]["cp_map_ratio_pct"])
    def test_legacy_not_watts(self):
        p=clean_measurements({"map_plot_w":5.2})
        self.assertIsNone(p["map_watts"]);self.assertIsNone(p["map_wkg"])
        self.assertEqual(p["legacy_map_plot_unverified"],5.2)
        self.assertIsNone(clean_measurements({"map_watts":0})["map_watts"])
    def test_identity_and_duplicate(self):
        with self.assertRaises(ValueError):normalize_history({"schema_version":1,"athlete_id":"i999","history":[]},"i123")
        a=row("all",None,None)
        with self.assertRaises(ValueError):normalize_history({"schema_version":1,"athlete_id":"i123","history":[a,a]},"i123")
    def test_fit_relative_separate(self):
        d={"athlete_id":"local-test","power_curves":[]}
        r=analyze(d,"road",fit_activities=[{"athlete_id":"local-test","activity_id":"a","date":"2026-01-01","records":[{"t":i,"power":300} for i in range(301)]},{"athlete_id":"local-test","activity_id":"b","date":"2026-02-02","records":[{"t":i,"power":270} for i in range(301)]}],manual_weights=[{"date":"2026-01-01","weight_kg":75},{"date":"2026-02-02","weight_kg":60}])["comparative"]["fit_observation"]
        self.assertEqual(next(x for x in r["absolute"] if x["duration_s"]==300)["watts"],300)
        self.assertEqual(next(x for x in r["relative"] if x["duration_s"]==300)["wkg"],4.5)
if __name__=="__main__":unittest.main()
