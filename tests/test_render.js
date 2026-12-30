const fs=require("fs"), vm=require("vm"), assert=require("assert"), cp=require("child_process");
const page=fs.readFileSync("athlete_lab/index.html","utf8");
const ids=new Map([...page.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],{innerHTML:"",textContent:"",classList:{remove(){},add(){}}}]));
const context=vm.createContext({document:{getElementById:id=>{if(!ids.has(id))throw Error("Missing DOM id "+id);return ids.get(id)}},console});
vm.runInContext(page.split("<script>")[1].split("</script>")[0],context);
const py=`
import json
from athlete_lab.app import demo
from athlete_lab.analysis import analyze
d,rides=demo()
d["power_curves"]=[{"athlete_id":"demo","kind":"normal","status":"available","start":f"2026-12-{s:02d}","end":f"2026-12-{s+6:02d}","points":[{"duration_seconds":300,"watts":250+s,"watts_per_kg":4+s/100}],"platform_metrics":{"vo2max_5m":55+s/10,"map_watts":300+s,"map_wkg":5+s/100},"models":[{"model_type":"MORTON_3P","ftp_w":230+s,"cp_w":220+s,"pmax_w":800+s,"w_prime_j":10000+s}]} for s in (1,8,15)]
d["wellness"][0]["platform_vo2max"]=56
r=analyze(d,"road",rides);r["references"]=[];r["demo"]=True
r["fit_rides"][-1]["durability"]["rows"][0]["retention_pct"]=85
r["fit_rides"][-1]["wprime"]["points"]=[{"t":0,"wprime_bal_j":15000},{"t":5,"wprime_bal_j":14000}]
print(json.dumps(r))
`;
const r=cp.execFileSync(process.env.PYTHON||"python",["-B","-c",py],{encoding:"utf8"});
context.data=JSON.parse(r);vm.runInContext("render(data)",context);
for(const id of ["weeklyw","weeklykg","ftpcp","wpmodel","pmaxmodel","vo2plot","mapplot","mapkgplot","compareW","compareKG","retentionplot","wbalplot"])assert(ids.get(id).innerHTML.includes("<svg"),id+" rendered");
assert(ids.get("weeklytable").innerHTML.includes("300"));
console.log("12 SVG chart and table rendering checks passed using synthetic Python analysis");
