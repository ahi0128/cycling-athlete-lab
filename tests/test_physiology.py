import unittest
from athlete_lab.physiology import durability, platform_trends, wprime_trajectory
from athlete_lab.analysis import analyze
from athlete_lab.intervals_export import normalize_raw
from athlete_lab.app import clean_envelope

def records(power):
    return [{"t":i,"power":p,"hr":140,"cadence":90} for i,p in enumerate(power)]
class PhysiologyTests(unittest.TestCase):
    def test_durability_same_ride(self):
        r=durability(records([300]*1000+[200]*5000),60,(30,))
        self.assertEqual(r["rows"][0]["fresh_w"],300)
        self.assertEqual(r["rows"][0]["fatigued_w"],200)
        self.assertAlmostEqual(r["rows"][0]["retention_pct"],66.67)
        self.assertIsNone(r["rows"][2]["retention_pct"])
    def test_missing_power(self):
        r=durability(records([300]*1000+[None]+[200]*5000),60,(30,))
        self.assertEqual(r["status"],"unavailable")
        self.assertIsNone(r["rows"][0]["retention_pct"])
    def test_platform_quality(self):
        curve={"start":"2026-01-01","end":"2026-01-07","kind":"fatigued","points":[{"duration_seconds":300,"watts":300,"watts_per_kg":5}],"models":[{"model_type":"MORTON_3P","ftp_w":280,"cp_w":300,"pmax_w":200,"w_prime_j":-20}]}
        r=platform_trends([curve],(300,60))
        self.assertEqual(r["pdc"][0]["fatigue_threshold"],"unknown")
        self.assertIsNone(r["pdc"][1]["watts"])
        self.assertEqual(r["models"][0]["status"],"quality_warning")
        self.assertIsNone(r["models"][0]["w_prime_j"])
    def test_adjacent_model_change_review(self):
        def c(start,end,cp,wp,kind="normal",model="MORTON_3P"):
            return {"start":start,"end":end,"kind":kind,"models":[{"model_type":model,"cp_w":cp,"w_prime_j":wp}],"points":[]}
        a=c("2026-01-01","2026-01-07",200,10000)
        b=c("2026-01-08","2026-01-14",245,14000)
        flags=platform_trends([a,b],(300,))["warnings"]
        self.assertEqual({x["fields"][0] for x in flags if x["reason"]=="engineering_weekly_change_review"},{"cp_w","w_prime_j"})
        absent=c("2026-01-08","2026-01-14",None,None)
        after=c("2026-01-15","2026-01-21",300,18000)
        self.assertFalse(any(x["reason"]=="engineering_weekly_change_review" for x in platform_trends([a,absent,after],(300,))["warnings"]))
        self.assertFalse(any(x["reason"]=="engineering_weekly_change_review" for x in platform_trends([a,after],(300,))["warnings"]))
    def test_wprime_requires_evidence(self):
        fit={"cp_w":250,"w_prime_j":20000}
        t=[{"metric":"max_effort","date":"2026-01-01","confirmed_max":True}]
        ride=records([350]*30+[100]*60)
        r=wprime_trajectory(ride,"2026-01-03",t,fit)
        self.assertEqual(r["status"],"expenditure_only")
        self.assertEqual(r["gross_expenditure_j"],3000)
        self.assertEqual(r["points"],[])
        t.append({"metric":"wprime_tau_s","date":"2026-01-02","value":100,"confirmed":True,"evidence":"synthetic calibration","activity_id":"sim","recovery_power_w":100,"recovery_tolerance_w":10})
        r=wprime_trajectory(ride,"2026-01-03",t,fit)
        self.assertEqual(r["status"],"calibrated_model")
        self.assertGreater(r["points"][-1]["wprime_bal_j"],17000)
        self.assertEqual(wprime_trajectory(records([350]*30+[200]*60),"2026-01-03",t,fit)["points"],[])
        self.assertEqual(wprime_trajectory(ride,"2026-07-01",t,fit)["status"],"unavailable")
    def test_platform_vo2_map_ingest(self):
        raw={"profile.json":{"id":"i123"},"power_curves.json":{"periods":[{"start":"2026-01-01","end":"2026-01-07","data":{"list":[{"secs":[300],"watts":[310],"vo2max_5m":60,"mapPlot":{"mapWatts":330,"map":5.1,"mapSecs":240,"poR2":0.9}}]}}]}}
        d=clean_envelope(normalize_raw("i123",raw),"i123")
        estimates=analyze(d,"road")["physiology"]["platform"]["physiology_estimates"]
        self.assertEqual(next(t for t in estimates if t["kind"]=="normal" and t["metric"]=="vo2max_5m")["value"],60)
        self.assertEqual(next(t for t in estimates if t["kind"]=="normal" and t["metric"]=="map_watts")["value"],330)
        self.assertIsNone(next(t for t in estimates if t["kind"]=="fatigued" and t["metric"]=="vo2max_5m")["value"])
    def test_analyze_platform_separation(self):
        d={"athlete_id":"local-test","activities":[],"wellness":[{"athlete_id":"local-test","date":"2026-01-01","platform_vo2max":55}],"power_curves":[{"athlete_id":"local-test","start":"2026-01-01","end":"2026-01-07","kind":"normal","points":[{"duration_seconds":300,"watts":300,"watts_per_kg":5}],"models":[]}]}
        r=analyze(d,"road",tests=[{"athlete_id":"local-test","date":"2026-01-01","metric":"map_w","value":400,"confirmed":False}])
        self.assertIsNone(r["physiology"]["measured"][0]["value"])
        self.assertEqual(r["physiology"]["platform_vo2max"][0]["value"],55)
        self.assertEqual(next(p for p in r["physiology"]["platform"]["pdc"] if p["duration_s"]==300)["watts"],300)
        self.assertIsNone(next(p for p in r["observed_mmp"] if p["duration_s"]==300)["watts"])
if __name__=="__main__":unittest.main()
