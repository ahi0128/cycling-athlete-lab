"""Transparent analysis of observed data; no invented physiological measurements."""
from collections import defaultdict, deque
from datetime import date, timedelta
import math
import statistics
from .fit_input import num
from .comparative import comparative_profile
from .physiology import durability, physiology, wprime_trajectory

DURATIONS = (1, 5, 10, 15, 30, 60, 120, 180, 300, 600, 720, 1200, 2400, 3600, 7200)
MODES = {
    "track_sprint": {"name":"場地短距離", "windows":[1,5,10,15,30,60],
                     "focus":["神經肌肉峰值／5–10 秒","15–30 秒速度耐力","30–60 秒長衝刺與衰減","功率－迴轉關係","200m、250m、333m 起跑：僅採明確測驗記錄"]},
    "track_endurance": {"name":"場地中長距離", "windows":[15,30,60,120,180,300,600,720,1200],
                        "focus":["30–60 秒無氧功率","2–5 分鐘追逐能力與功率衰減","CP／W′：須經確認極限努力","MAP：實測值，5分鐘MMP不代替","團追分段／1km 起跑、重複高強度恢復：須有專項測驗／區間"]},
    "road": {"name":"公路", "windows":[5,30,60,300,600,1200,2400,3600,7200],
              "focus":["5–60分鐘持續功率","爬坡 W/kg 與耐力","耗能後 10／20／30 kJ/kg 的功率","負荷、強度與恢復趨勢","ITT、長距離耐力及賽事節奏"]}
}
def iso_day(x):
    return date.fromisoformat(str(x)[:10])

def weight_for(day, values):
    """Use latest prior dated measurement within 30 days; never extrapolate backwards."""
    d = iso_day(day)
    candidates = [(iso_day(x["date"]), num(x.get("weight_kg"))) for x in values
                  if x.get("date") and num(x.get("weight_kg")) is not None]
    candidates = [(t,w) for t,w in candidates if 25 <= w <= 160 and timedelta(0) <= d-t <= timedelta(days=30)]
    if not candidates: return None, None
    t,w = max(candidates, key=lambda x:x[0])
    return w,t.isoformat()

def mmp(records, durations=DURATIONS, weight=None):
    """Highest observed N consecutive 1-second samples; no bridging gaps/nulls or rides."""
    ds = sorted({int(n) for n in durations if isinstance(n,int) and n>0})
    q = {n:deque() for n in ds}; sums = dict.fromkeys(ds,0.0)
    best = dict.fromkeys(ds,None); starts = dict.fromkeys(ds,None)
    fatigue_best = {b:dict.fromkeys(ds,None) for b in (10,20,30)}
    fatigue_q = {b:{n:deque() for n in ds} for b in (10,20,30)}
    fatigue_s = {b:dict.fromkeys(ds,0.0) for b in (10,20,30)}
    prev=None; joules=0.0; energy_reliable=True; valid=0
    for row in records:
        t,p = num(row.get("t")), num(row.get("power"))
        contiguous = prev is None or (t is not None and abs(t-prev-1) < 0.00001)
        if t is None or p is None or not contiguous or p<0 or p>3500:
            if t is None or p is None or (prev is not None and not contiguous) or (p is not None and not 0<=p<=3500):
                energy_reliable=False
            for n in ds: q[n].clear(); sums[n]=0.0
            for b in fatigue_q:
                for n in ds: fatigue_q[b][n].clear(); fatigue_s[b][n]=0.0
        prev=t
        if t is None or p is None or not 0<=p<=3500: continue
        valid+=1
        # Energy before the current sample. Any gap invalidates later thresholds.
        work_before = joules/(1000*weight) if energy_reliable and weight else None
        if energy_reliable: joules+=p
        for n in ds:
            q[n].append(p); sums[n]+=p
            if len(q[n])>n: sums[n]-=q[n].popleft()
            if len(q[n])==n:
                avg=sums[n]/n
                if best[n] is None or avg>best[n]: best[n]=avg; starts[n]=t-n+1
            for b in fatigue_q:
                fq=fatigue_q[b][n]
                if work_before is None or work_before<b:
                    fq.clear(); fatigue_s[b][n]=0
                    continue
                fq.append(p); fatigue_s[b][n]+=p
                if len(fq)>n: fatigue_s[b][n]-=fq.popleft()
                if len(fq)==n:
                    avg=fatigue_s[b][n]/n
                    if fatigue_best[b][n] is None or avg>fatigue_best[b][n]: fatigue_best[b][n]=avg
    points=[{"duration_s":n,"watts":round(best[n],2) if best[n] is not None else None,
             "wkg":round(best[n]/weight,3) if best[n] is not None and weight else None,
             "start_s":starts[n],"kind":"observed_mmp"} for n in ds]
    return {"points":points, "fatigue":[{"threshold_kj_per_kg":b,"points":[{"duration_s":n,
                 "watts":round(fatigue_best[b][n],2) if fatigue_best[b][n] is not None else None,
                 "wkg":round(fatigue_best[b][n]/weight,3) if fatigue_best[b][n] is not None and weight else None}
                 for n in ds]} for b in (10,20,30)],
            "valid_power_samples":valid,"record_count":len(records),
            "complete_energy":bool(energy_reliable and records), "measured_kj":round(joules/1000,3) if energy_reliable and records else None}

def metrics_from_fit(records, ftp=None):
    powers=[num(x.get("power")) for x in records]
    powers=[p for p in powers if p is not None and 0<=p<=3500]
    hrs=[h for x in records if (h:=num(x.get("hr"))) is not None]
    cds=[c for x in records if (c:=num(x.get("cadence"))) is not None]
    contiguous=bool(records) and len(powers)==len(records) and all(abs(records[i]["t"]-records[i-1]["t"]-1)<1e-5 for i in range(1,len(records)))
    npw=None
    if contiguous and len(powers)>=600:
        window=deque(); total=0; fourth=0; count=0
        for p in powers:
            window.append(p);total+=p
            if len(window)>30:total-=window.popleft()
            if len(window)==30: fourth+=(total/30)**4;count+=1
        npw=(fourth/count)**.25
    ifactor=npw/ftp if npw is not None and ftp and ftp>0 else None
    return {"recorded_samples":len(records),"elapsed_s":round(records[-1]["t"]-records[0]["t"],2) if records else None,
            "mean_observed_w":round(statistics.mean(powers),1) if powers else None,
            "mean_hr_bpm":round(statistics.mean(hrs),1) if hrs else None,
            "peak_cadence_rpm":round(max(cds),1) if cds else None,
            "np_estimate_w":round(npw,1) if npw is not None else None,
            "if_estimate":round(ifactor,3) if ifactor is not None else None,
            "load_estimate":round(ifactor**2*len(records)/3600*100,1) if ifactor is not None else None,
            "power_coverage":round(len(powers)/len(records),3) if records else None,
            "continuous_power":contiguous,
            "np_note":"30秒rolling power四次方平均；僅連續完整≥10分鐘，非平台官方值"}

def cadence_profile(records):
    bins=defaultdict(list)
    for r in records:
        p,c=num(r.get("power")),num(r.get("cadence"))
        if p is not None and c is not None and 0<=p<=3500 and 0<c<=250:
            bins[int(c//10)*10].append(p)
    return [{"rpm_from":b,"rpm_to":b+9,"max_w":round(max(v),1),"median_w":round(statistics.median(v),1),"samples":len(v)}
            for b,v in sorted(bins.items())]

def cp_fit(efforts):
    """Two-parameter work-time fit: W = CP*t + W'. Only independently confirmed max efforts."""
    valid=[]
    for e in efforts:
        t,p=num(e.get("duration_s")),num(e.get("watts"))
        if e.get("confirmed_max") is True and e.get("activity_id") and t is not None and p is not None and 120<=t<=1200 and 0<p<=2000:
            valid.append((t,p,str(e["activity_id"])))
    if len({x[2] for x in valid})!=len(valid) or len(valid)<3 or len({x[0] for x in valid})<3 or max(x[0] for x in valid)/min(x[0] for x in valid)<3:
        return {"status":"insufficient_confirmed_efforts","cp_w":None,"w_prime_j":None,"n":len(valid),
                "reason":"需至少三個不同活動的教練確認最大努力、120–1200秒、長短跨度至少3倍"}
    xs=[x[0] for x in valid]; ys=[x[0]*x[1] for x in valid]; xm=statistics.mean(xs);ym=statistics.mean(ys)
    denom=sum((x-xm)**2 for x in xs)
    cp=sum((x-xm)*(y-ym) for x,y in zip(xs,ys))/denom; wp=ym-cp*xm
    preds=[cp*x+wp for x in xs]; ss=sum((y-ym)**2 for y in ys)
    r2=1-sum((p-y)**2 for p,y in zip(preds,ys))/ss if ss>0 else 0
    maxerr=max(abs(p-y)/y for p,y in zip(preds,ys))
    if not (0<cp<min(x[1] for x in valid) and wp>0 and r2>=.95 and maxerr<=.08):
        return {"status":"fit_rejected","cp_w":None,"w_prime_j":None,"n":len(valid),"r2":round(r2,4),"max_relative_error":round(maxerr,4),"reason":"模型參數或配適品質未通過保守門檻"}
    return {"status":"model_estimate","cp_w":round(cp,1),"w_prime_j":round(wp,0),"n":len(valid),"r2":round(r2,4),"max_relative_error":round(maxerr,4),"model":"two_parameter_work_time","reason":"非實測 FTP/MAP/WKO mFTP"}

def analyze(dataset, mode, fit_activities=(), date_from=None, date_to=None, manual_weights=(), tests=()):
    """Do not sum FIT and Intervals duplicate summaries; each source stays traceable."""
    if mode not in MODES: raise ValueError("unknown analysis mode")
    aid=dataset["athlete_id"]
    all_summary=list(dataset.get("activities",[])); fit=list(fit_activities)
    wellness=list(dataset.get("wellness",[]))
    # Every row must be bound to a single exact athlete identity.
    for row in all_summary+fit+wellness+list(dataset.get("power_curves",[]))+list(dataset.get("historical_curves",[])):
        if row.get("athlete_id")!=aid:raise ValueError("cross-athlete input refused")
    if any(x.get("records") for x in all_summary):
        raise ValueError("Intervals summary input cannot include invented stream records")
    if len({x.get("activity_id") for x in fit})!=len(fit):raise ValueError("duplicate FIT files")
    if len({x.get("activity_id") for x in all_summary})!=len(all_summary):raise ValueError("duplicate summary IDs")
    low=iso_day(date_from) if date_from else date.min; high=iso_day(date_to) if date_to else date.max
    if low>high:raise ValueError("date range invalid")
    selected=lambda x:low<=iso_day(x["date"])<=high
    all_weight=wellness+list(manual_weights)
    rides=[]; best={n:None for n in DURATIONS}
    for a in sorted(filter(selected,fit),key=lambda x:x["date"]):
        w,wd=weight_for(a["date"],all_weight)
        rr=mmp(a["records"],weight=w)
        # FTP must be explicitly dated, coach-confirmed and not from the future.
        ftp_candidates=[(iso_day(t["date"]),num(t.get("value"))) for t in tests
             if t.get("athlete_id")==aid and t.get("metric")=="ftp_w" and t.get("confirmed") is True
             and t.get("date") and num(t.get("value")) is not None]
        d=iso_day(a["date"])
        ftp_candidates=[(day,v) for day,v in ftp_candidates if 30<=v<=600 and timedelta(0)<=d-day<=timedelta(days=60)]
        ftp=max(ftp_candidates,key=lambda x:x[0])[1] if ftp_candidates else None
        rides.append({"activity_id":a["activity_id"],"date":a["date"],"weight_kg":w,"weight_date":wd,
                      "power":rr,"durability":durability(a["records"],w),"cadence":cadence_profile(a["records"]),"metrics":metrics_from_fit(a["records"],ftp)})
        for p in rr["points"]:
            n=p["duration_s"]; old=best[n]
            if p["watts"] is not None and (old is None or p["watts"]>old["watts"]):
                best[n]={**p,"date":a["date"],"activity_id":a["activity_id"],"weight_date":wd}
    # Imported platform MMP is preserved separate from locally observed FIT MMP.
    platform=[]
    for c in dataset.get("power_curves",[]):
        if low<=iso_day(c["start"])<=iso_day(c["end"])<=high:
            platform.append({**c,"snapshot_at":dataset.get("coverage",{}).get("snapshot_as_of")})
    daily=defaultdict(list)
    for a in filter(selected,all_summary):
        if a.get("signal_quality")!="restricted" and num(a.get("metrics",{}).get("training_load")) is not None:
            daily[a["date"]].append(a["metrics"]["training_load"])
        else:
            daily[a["date"]].append(None)
    loads=[{"date":d,"platform_training_load":round(sum(v),2) if v and all(x is not None for x in v) else None,
            "known_activity_loads":sum(x is not None for x in v),"activity_count":len(v)} for d,v in sorted(daily.items())]
    accepted_tests=[]
    for t in tests:
        if t.get("athlete_id")!=aid:raise ValueError("cross-athlete test")
        if t.get("date") and selected(t): accepted_tests.append(t)
    max_effort=cp_fit([t for t in accepted_tests if t.get("metric")=="max_effort"])
    for ride, raw in zip(rides, sorted(filter(selected,fit),key=lambda x:x["date"])):
        ride["wprime"]=wprime_trajectory(raw["records"],ride["date"],accepted_tests,max_effort)
    phys=physiology(accepted_tests,[x for x in wellness if selected(x)],rides,platform,MODES[mode]["windows"],mode,max_effort)
    observed=[best[n] or {"duration_s":n,"watts":None,"wkg":None,"kind":"observed_mmp"} for n in DURATIONS]
    # Within-athlete power shape, not a population percentile or biological diagnosis.
    axes=[]
    for s1,s2,label in [(5,30,"短衝刺／速度耐力"),(30,300,"無氧高功率／有氧高功率"),(300,1200,"有氧高功率／持續輸出")]:
        first,second=best[s1],best[s2]
        axes.append({"axis":label,"numerator_s":s1,"denominator_s":s2,
                     "ratio":round(first["watts"]/second["watts"],3) if first and second and second["watts"]>0 else None,
                     "note":"區間觀測MMP比值，不代表天賦分型或生理實測"})
    comparison=comparative_profile(platform,dataset.get("historical_curves",[]),dataset.get("profile_snapshot",{}),observed,mode,rides)
    return {"schema_version":1,"athlete_id":aid,"mode":mode,"mode_name":MODES[mode]["name"],"focus":MODES[mode]["focus"],
            "focus_windows":MODES[mode]["windows"],"observed_mmp":observed,"platform_reference_curves":platform,
            "fit_rides":rides,"daily_load":loads,"wellness":[x for x in wellness if selected(x)],
            "cp_fit":max_effort,"physiology":phys,"comparative":comparison,"profile_axes":axes,"confirmed_tests":[t for t in accepted_tests if t.get("metric")!="max_effort"],
            "coverage":{"summary_sessions":sum(selected(a) for a in all_summary),"restricted_sessions":sum(selected(a) and a.get("signal_quality")=="restricted" for a in all_summary),
                        "fit_sessions":len(rides),"wellness_days":sum(selected(x) for x in wellness),"source":dataset.get("coverage",{}),
                        "source_note":"FIT與Intervals摘要分開，不合加同一騎乘；無資料不補0。"},
            "interpretation":"專項分析軸，不是天賦判決；努力是否極限、成熟度、訓練年齡與競賽成績須教練審核。"}
