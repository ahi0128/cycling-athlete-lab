import base64
import json
import struct
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from fitparse.records import Crc
from athlete_lab.analysis import mmp, cp_fit, weight_for, metrics_from_fit, analyze
from athlete_lab.fit_input import parse_fit
from athlete_lab.app import Handler, TOKEN, payload_analysis, clean_envelope

def ride(powers, times=None):
    return [{"t":t,"power":p,"hr":140,"cadence":110} for t,p in zip(times if times is not None else range(len(powers)),powers)]

def synthetic_fit():
    fields=[(253,4,0x86),(7,2,0x84),(3,1,0x02),(4,1,0x02)]
    data=struct.pack("<BBBHB",0x40,0,0,20,len(fields))+b"".join(bytes(f) for f in fields)
    data+=b"".join(struct.pack("<BIHBB",0,1100000000+i,250+i,140,110) for i in range(10))
    head=struct.pack("<BBHI4s",12,16,2100,len(data),b".FIT")
    return head+data+struct.pack("<H",Crc.calculate(head+data))

class LabTests(unittest.TestCase):
    def test_fit(self):
        a=parse_fit(synthetic_fit(),"local-test")
        self.assertEqual(len(a["records"]),10)
        self.assertEqual(a["records"][0]["power"],250)
        self.assertEqual(a["records"][9]["power"],259)
        self.assertEqual(a["records"][9]["t"],9)
        self.assertNotIn("gps",str(a).lower())
    def test_bad_crc(self):
        b=bytearray(synthetic_fit()); b[-1]^=255
        with self.assertRaises(Exception):parse_fit(bytes(b),"local-test")
    def test_mmp_contiguous(self):
        m=mmp(ride([100,200,300,400,500]),(1,3,5),50)
        self.assertEqual([x["watts"] for x in m["points"]],[500,400,300])
        self.assertEqual(m["points"][1]["wkg"],8)
    def test_gap(self):
        m=mmp(ride([100]*6,[0,1,2,5,6,7]),(3,5),50)
        self.assertEqual(m["points"][0]["watts"],100)
        self.assertIsNone(m["points"][1]["watts"])
        self.assertIsNone(m["measured_kj"])
    def test_zero_and_missing(self):
        m=mmp(ride([0,0,None,0]),(1,2,3))
        self.assertEqual(m["points"][1]["watts"],0)
        self.assertIsNone(m["points"][2]["watts"])
    def test_fatigue(self):
        m=mmp(ride([1000]*510),(5,),50)
        self.assertEqual(m["fatigue"][0]["points"][0]["watts"],1000)
        self.assertIsNone(m["fatigue"][1]["points"][0]["watts"])
    def test_weight(self):
        rows=[{"date":"2026-01-01","weight_kg":60},{"date":"2026-02-01","weight_kg":62}]
        self.assertEqual(weight_for("2026-01-31",rows),(60,"2026-01-01"))
        self.assertEqual(weight_for("2026-01-01",rows),(60,"2026-01-01"))
        self.assertEqual(weight_for("2025-12-31",rows),(None,None))
        self.assertEqual(weight_for("2026-03-04",rows),(None,None))
    def test_cp(self):
        e=[{"duration_s":t,"watts":250+14000/t,"activity_id":str(t),"confirmed_max":True} for t in (120,300,720)]
        r=cp_fit(e)
        self.assertEqual(r["status"],"model_estimate")
        self.assertAlmostEqual(r["cp_w"],250)
        self.assertAlmostEqual(r["w_prime_j"],14000)
        self.assertIsNone(cp_fit(e[:2])["cp_w"])
    def test_np(self):
        r=metrics_from_fit(ride([200]*600),250)
        self.assertEqual(r["np_estimate_w"],200)
        self.assertEqual(r["if_estimate"],.8)
        self.assertIsNone(metrics_from_fit(ride([200]*599))["np_estimate_w"])
        self.assertIsNone(metrics_from_fit(ride([200]*600))["load_estimate"])
    def test_modes(self):
        for mode in ("track_sprint","track_endurance","road"):
            r=payload_analysis({"demo":True,"mode":mode})
            self.assertEqual(r["mode"],mode)
            self.assertEqual(r["coverage"]["fit_sessions"],3)
            self.assertTrue(r["demo"])
            json.dumps(r,allow_nan=False)
    def test_fit_upload(self):
        f={"kind":"fit","data":base64.b64encode(synthetic_fit()).decode()}
        payload={"mode":"track_sprint","athlete_id":"local-test","confirm_bind":True,"files":[f]}
        r=payload_analysis(payload)
        self.assertEqual(r["observed_mmp"][1]["watts"],257)
        with self.assertRaises(ValueError):payload_analysis({**payload,"confirm_bind":False})
        with self.assertRaises(ValueError):payload_analysis({**payload,"files":[f,f]})
    def test_id_and_summary(self):
        a={"schema_version":1,"athlete_id":"i123","activities":[{"athlete_id":"i456","activity_id":"a","date":"2026-01-01","metrics":{}}]}
        with self.assertRaises(ValueError):clean_envelope(a,"i123")
        a["activities"][0]["athlete_id"]="i123"
        r=analyze(clean_envelope(a,"i123"),"road")
        self.assertIsNone(r["observed_mmp"][0]["watts"])
        self.assertIsNone(r["daily_load"][0]["platform_training_load"])
    def test_no_cross_ride_window(self):
        a={"athlete_id":"local-test","activities":[]}
        rides=[{"athlete_id":"local-test","activity_id":str(i),"date":"2026-01-01","records":ride([200]*3)} for i in range(2)]
        self.assertIsNone(analyze(a,"road",rides)["observed_mmp"][1]["watts"])
    def test_http(self):
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            base=f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(base+"/health",timeout=3) as r:self.assertEqual(json.load(r)["status"],"local_only")
                with urlopen(base,timeout=3) as r:self.assertIn("CYCLING ATHLETE LAB",r.read().decode())
                data=json.dumps({"demo":True,"mode":"road"}).encode()
                with self.assertRaises(HTTPError) as e:urlopen(Request(base+"/api/analyze",data=data),timeout=3)
                self.assertEqual(e.exception.code,403)
                with self.assertRaises(HTTPError) as e:urlopen(Request(base,headers={"Host":"external.example"}),timeout=3)
                self.assertEqual(e.exception.code,403)
                with urlopen(Request(base+"/api/analyze",data=data,headers={"X-Lab-Token":TOKEN,"Content-Type":"application/json"}),timeout=3) as r:self.assertTrue(json.load(r)["demo"])
            finally:server.shutdown();thread.join()

if __name__=="__main__":unittest.main()
