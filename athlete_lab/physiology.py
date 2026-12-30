"""Independent, evidence-labelled physiology summaries and durability observations."""
from collections import deque
from .comparative import clean_measurements
from datetime import date, timedelta
import math
from .fit_input import num

DURABILITY_WINDOWS=(5,30,60,300,1200)
MODEL_FIELDS=("ftp_w","cp_w","w_prime_j","pmax_w")
def positive(value, lower=0, upper=math.inf):
    v=num(value)
    return v if v is not None and lower<v<=upper else None

def durability(records, weight, windows=DURABILITY_WINDOWS):
    """Same-ride, same-duration fresh (<10) vs after 10/20/30 kJ/kg observed bests.
    Full one-second energy history required; unknown samples invalidate subsequent bins.
    This is opportunity-dependent, not a controlled fatigue test.
    """
    thresholds=(0,10,20,30)
    weight=positive(weight,25-1e-6,160)
    q={s:deque() for s in windows}; sums=dict.fromkeys(windows,0.)
    best={b:dict.fromkeys(windows,None) for b in thresholds}
    work=0.; previous=None; reliable=bool(weight)
    for row in records:
        t,p=num(row.get("t")),num(row.get("power"))
        if not reliable or t is None or p is None or not 0<=p<=3500 or (previous is not None and abs(t-previous-1)>1e-5):
            reliable=False;break
        previous=t
        end_work=(work+p)/(1000*weight)
        start_work=work/(1000*weight)
        for s in windows:
            q[s].append((p,start_work));sums[s]+=p
            if len(q[s])>s:sums[s]-=q[s].popleft()[0]
            if len(q[s])<s:continue
            before=q[s][0][1]; avg=sums[s]/s
            for b in thresholds:
                eligible=end_work<10 if b==0 else before>=b
                if eligible and (best[b][s] is None or avg>best[b][s]):best[b][s]=avg
        work+=p
    rows=[]
    for s in windows:
        fresh=best[0][s]
        for b in thresholds[1:]:
            late=best[b][s]
            rows.append({"duration_s":s,"threshold_kj_per_kg":b,
                         "fresh_w":round(fresh,2) if reliable and fresh is not None else None,
                         "fatigued_w":round(late,2) if reliable and late is not None else None,
                         "retention_pct":round(100*late/fresh,2) if reliable and fresh is not None and fresh>0 and late is not None else None})
    return {"status":"observed" if reliable and records else "unavailable",
            "rows":rows,"note":"同次騎乘、同時窗；新鮮窗完整位於 <10 kJ/kg，疲勞窗開始前已達門檻。觀測最高值、非標準化極限測驗；可超過100%，不等同能力衰退。"}

def platform_trends(curves, durations):
    """Exact duration lookup only; never interpolate, conflate W/kg or combine fatigued thresholds."""
    rows=[];models=[];warnings=[];phys=[]
    for curve in sorted(curves,key=lambda c:(c["start"],c["end"],c["kind"])):
        base={"start":curve["start"],"end":curve["end"],"kind":curve["kind"],"source":"intervals_platform_reference"}
        pm=clean_measurements(curve.get("platform_metrics",{}))
        for key,maximum in (("vo2max_5m",150),("map_watts",1500),("map_wkg",40),("map_secs",7200),("map_po_r2",1),("legacy_map_plot_unverified",1e9)):
            v=positive(pm.get(key),0,maximum) if curve.get("status")=="available" else None
            if pm.get(key) is not None and v is None:warnings.append({**base,"reason":"implausible_or_unavailable_platform_estimate","fields":[key]})
            phys.append({**base,"metric":key,"value":v,"status":("legacy_unit_unverified" if key=="legacy_map_plot_unverified" else "platform_estimate") if v is not None else "unavailable", "raw_field":{"vo2max_5m":"vo2max_5m（5min衍生估計）","map_watts":"mapPlot.mapWatts W","map_wkg":"mapPlot.map W/kg","map_secs":"mapPlot.mapSecs s","map_po_r2":"mapPlot.poR2","legacy_map_plot_unverified":"舊版map_plot_w（單位未核實）"}[key]})
        points={}
        for p in curve.get("points",[]):
            s=num(p.get("duration_seconds"))
            if s in points:
                warnings.append({**base,"reason":"duplicate_duration","duration_s":s})
                points[s]={}
            else:points[s]=p
        for d in durations:
            p=points.get(d,{})
            w=num(p.get("watts")); wk=num(p.get("watts_per_kg"))
            if curve.get("status")=="unavailable":w=wk=None
            if (w is not None and not 0<w<=3500) or (wk is not None and not 0<wk<=100):
                warnings.append({**base,"reason":"implausible_curve_point","duration_s":d})
                w=wk=None
            rows.append({**base,"duration_s":d,"watts":w,"wkg":wk,
                         "status":"available" if w is not None else "unavailable",
                         "fatigue_threshold":"unknown" if curve["kind"]=="fatigued" else None})
        for m in curve.get("models",[]):
            values={k:positive(m.get(k),0,{"ftp_w":1000,"cp_w":1000,"w_prime_j":150000,"pmax_w":3500}[k]) if curve.get("status")!="unavailable" else None for k in MODEL_FIELDS}
            bad=[k for k in MODEL_FIELDS if m.get(k) is not None and values[k] is None]
            cp=values["cp_w"];peak=values["pmax_w"]
            if cp is not None and peak is not None and cp>=peak:
                bad.append("cp_not_below_pmax")
            if bad:warnings.append({**base,"reason":"implausible_model_fields","fields":bad,"model_type":m["model_type"]})
            models.append({**base,"model_type":m["model_type"],**values,"status":"unavailable" if curve.get("status")=="unavailable" else "quality_warning" if bad else "platform_estimate",
                          "quality_flags":bad})
    # Engineering review flags only; never biological thresholds. Compare adjacent, equal-length,
    # same kind/model periods. A missing/nonphysical week breaks comparison.
    groups={}
    for m in models:
        groups.setdefault((m["kind"],m["model_type"]),[]).append(m)
    for group in groups.values():
        group.sort(key=lambda m:m["start"])
        for old,new in zip(group,group[1:]):
            os,oe=date.fromisoformat(old["start"]),date.fromisoformat(old["end"])
            ns,ne=date.fromisoformat(new["start"]),date.fromisoformat(new["end"])
            if ns-oe!=timedelta(days=1) or oe-os!=ne-ns:continue
            if old["status"]!="platform_estimate" or new["status"]!="platform_estimate":continue
            for field,limit in (("cp_w",15),("ftp_w",15),("w_prime_j",30)):
                before,after=old.get(field),new.get(field)
                if before is None or after is None or before<=0:continue
                change=100*(after-before)/before
                if abs(change)>limit:
                    warnings.append({"start":new["start"],"end":new["end"],"kind":new["kind"],
                                     "source":"intervals_platform_reference","reason":"engineering_weekly_change_review",
                                     "model_type":new["model_type"],"fields":[field],
                                     "change_pct":round(change,2),"engineering_threshold_pct":limit,
                                     "previous_start":old["start"],"previous_end":old["end"]})
    return {"pdc":rows,"models":models,"warnings":warnings,"physiology_estimates":phys}

def dated_test(tests, metric, day, max_age=60):
    """Only one unambiguous, dated, explicitly confirmed most recent test."""
    d=date.fromisoformat(day)
    candidates=[t for t in tests if t.get("metric")==metric and t.get("confirmed") is True
                and t.get("date") and timedelta(0)<=d-date.fromisoformat(t["date"])<=timedelta(days=max_age)]
    if not candidates:return None
    latest=max(t["date"] for t in candidates)
    matched=[t for t in candidates if t["date"]==latest]
    return matched[0] if len(matched)==1 else None

def wprime_trajectory(records, day, tests, cpfit):
    """Modelled expenditure above CP and calibrated exponential recovery.
    CP/W' fit recent before ride; recovery tau only an individually documented calibration.
    No recovery inference beyond its measured load tolerance.
    """
    unavailable={"status":"unavailable","capacity_j":None,"gross_expenditure_j":None,"points":[],
                 "reason":"缺少連續功率、具日期的 CP/W′ 或個別恢復校準；不推定恢復率"}
    cp=positive(cpfit.get("cp_w"));wp=positive(cpfit.get("w_prime_j"))
    dates=[t["date"] for t in tests if t.get("metric")=="max_effort" and t.get("confirmed_max") is True]
    d=date.fromisoformat(day)
    if not cp or not wp or not dates or any(not timedelta(0)<=d-date.fromisoformat(s)<=timedelta(days=60) for s in dates):return unavailable
    if not records:return unavailable
    prev=None;expenditure=0.; depletion=wp;series=[];valid=True
    cal=dated_test(tests,"wprime_tau_s",day)
    tau=positive(cal.get("value"),1,3600) if cal else None
    rec=positive(cal.get("recovery_power_w"),-1,cp) if cal else None
    tol=positive(cal.get("recovery_tolerance_w"),0,30) if cal else None
    calibrated=bool(tau and rec is not None and tol and cal.get("evidence") and cal.get("activity_id"))
    for i,r in enumerate(records):
        t,p=num(r.get("t")),num(r.get("power"))
        if t is None or p is None or not 0<=p<=3500 or (prev is not None and abs(t-prev-1)>1e-5):return unavailable
        prev=t
        if p>cp:
            expenditure+=p-cp
            depletion-=p-cp
        elif p<cp:
            if not calibrated or abs(p-rec)>tol:valid=False
            elif valid:depletion=wp-(wp-depletion)*math.exp(-1/tau)
        if depletion<0:valid=False
        if i%5==0 or i==len(records)-1:series.append({"t":t,"wprime_bal_j":round(depletion,1)})
    return {"status":"calibrated_model" if calibrated and valid else "expenditure_only",
            "capacity_j":wp,"gross_expenditure_j":round(expenditure,1),
            "cp_w":cp,"tau_s":tau if calibrated else None,
            "recovery_power_w":rec if calibrated else None,
            "calibration_date":cal["date"] if calibrated else None,
            "points":series if calibrated and valid else [],
            "reason":"假設初始 W′ 全滿；個人校準功率範圍內的指數恢復模型，非實測 W′bal。" if calibrated and valid else "CP以上總耗用非淨缺額；未具相符個別恢復證據或模型超出容量，不顯示 W′bal。"}

def physiology(tests, wellness, rides, curves, durations, mode, cpfit):
    measured=[]
    limits={"ftp_w":1000,"cp_w":1000,"w_prime_j":150000,"pmax_w":3500,"map_w":1200,"vo2max_ml_kg_min":150,"wprime_tau_s":3600}
    for t in tests:
        if t.get("metric") in limits:
            v=positive(t.get("value"),0,limits[t["metric"]])
            measured.append({"metric":t["metric"],"date":t["date"],"value":v if t.get("confirmed") is True else None,
                             "status":"coach_confirmed_measurement" if t.get("confirmed") is True and v is not None else "unavailable",
                             "source":"coach_test"})
    # Same-period ratios; no cross-period substitution or population claim.
    shapes=[]
    pairs={"road":[(5,60,"衝刺／短時"),(60,300,"短時／五分鐘"),(300,1200,"五分鐘／20分鐘"),(1200,3600,"20分鐘／巡航")],"track_sprint":[(5,15,"瞬發／15秒"),(15,30,"15秒／30秒"),(30,60,"30秒／60秒")],"track_endurance":[(30,120,"30秒／2分鐘"),(60,300,"1分鐘／5分鐘"),(300,1200,"5分鐘／20分鐘")]}[mode]
    for c in curves:
        if c["kind"]!="normal":continue
        by={p["duration_seconds"]:positive(p["watts"]) for p in c.get("points",[])}
        for a,b,label in pairs:
            x,y=by.get(a),by.get(b)
            shapes.append({"start":c["start"],"end":c["end"],"axis":label,"ratio":round(x/y,3) if x and y else None,"source":"intervals_platform_observation"})
    return {"platform_shapes":shapes,"measured":measured,"platform_vo2max":[{"date":w["date"],"value":positive(w.get("platform_vo2max"),0,150),"source":"intervals_platform_estimate"} for w in wellness],
            "platform":platform_trends(curves,durations),
            "notes":["FTP 與 CP 分開；W′ 為高於CP的有限工作容量（J），不是純無氧能量。",
                     "MAP、VO₂max 需明確教練確認測驗，不由5分鐘MMP或功率直接換算。",
                     "平台疲勞曲線未有明確 kJ/kg 閾值，不用於 Durability 留存率。",
                     {"road":"公路：5/30秒衝刺、5分鐘高強度、20/60分鐘巡航、W/kg及耐力；請結合賽績再判分型。","track_sprint":"短距：峰值/5–10秒、15–60秒衰減與迴轉。","track_endurance":"中長距：1–5分鐘、CP/W′、MAP/VO₂max與高強度恢復。"}[mode]]}
