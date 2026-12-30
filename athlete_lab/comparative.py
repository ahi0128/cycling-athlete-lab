"""Source-labelled comparative power physiology; no private data or network access."""
from datetime import date, timedelta, datetime, timezone
from zoneinfo import ZoneInfo
from math import isfinite

ABS=(30,60,180,300,1200)
REL=(300,600,1200,3600,7200)
MODEL_TYPES={"MS_2P","MORTON_3P","FFT_CURVES","ECP"}
def number(x,maximum=1e9):
    return float(x) if isinstance(x,(int,float)) and not isinstance(x,bool) and isfinite(x) and 0<x<=maximum else None
def day(x):
    if not isinstance(x,str):raise ValueError("Missing snapshot date")
    return date.fromisoformat(x[:10]).isoformat()
def capture_time(x):
    """Keep exact offset-aware source timestamp and use Taiwan calendar date for cutoff."""
    if not isinstance(x,str):raise ValueError("Missing snapshot timestamp")
    if len(x)==10:
        dt=datetime.combine(date.fromisoformat(x),datetime.min.time(),tzinfo=ZoneInfo("Asia/Taipei"))
    else:
        dt=datetime.fromisoformat(x.replace("Z","+00:00"))
        if dt.tzinfo is None:raise ValueError("Snapshot timestamp must have an offset")
    return dt,dt.astimezone(ZoneInfo("Asia/Taipei")).date().isoformat()
def profile_snapshot(profile, as_of):
    settings=profile.get("sportSettings",[])
    ride=[s for s in settings if isinstance(s,dict) and ("Ride" in (s.get("types") or []) or s.get("type")=="Ride")] if isinstance(settings,list) else []
    ftp=number(ride[0].get("ftp"),1000) if len(ride)==1 else None
    w=number(profile.get("icu_weight"),160)
    if w is not None and w<25:w=None
    weight_field="icu_weight"
    if w is None:
        w=number(profile.get("weight"),160)
        if w is not None and w<25:w=None
        weight_field="weight"
    return {"snapshot_at":as_of,"weight_kg":w,"weight_source":"profile."+weight_field if w is not None else None,
            "ride_ftp_w":ftp,"ftp_source":"profile.sportSettings.Ride.ftp" if ftp is not None else None,
            "source":"current_profile_snapshot_not_historical_measurement"}
def platform_measurements(item):
    mp=item.get("mapPlot",{})
    mp=mp if isinstance(mp,dict) else {}
    return {"vo2max_5m": number(item.get("vo2max_5m"),150),
            "map_watts":number(mp.get("mapWatts"),1500),
            "map_wkg":number(mp.get("map"),40),
            "map_secs":number(mp.get("mapSecs",item.get("mapSecs")),7200),
            "curve_weight_kg":number(item.get("weight"),160),
            "map_po_r2":number(mp.get("poR2",item.get("poR2")),1),
            "legacy_map_plot_unverified":None}
def clean_measurements(pm):
    pm=pm if isinstance(pm,dict) else {}
    # v0.2 mislabelled mapPlot.map as map_plot_w; never reinterpret as watts.
    return {k:number(pm.get(k),v) for k,v in {"vo2max_5m":150,"map_watts":1500,"map_wkg":40,
            "map_secs":7200,"map_po_r2":1,"curve_weight_kg":160}.items()} | {"legacy_map_plot_unverified":number(pm.get("legacy_map_plot_unverified",pm.get("map_plot_w")))}
def normalized_curve(item):
    if not isinstance(item,dict):return {"points":[],"models":[],"platform_metrics":clean_measurements({})}
    s=item.get("secs");w=item.get("watts");kg=item.get("watts_per_kg")
    points=[]
    if isinstance(s,list) and isinstance(w,list) and len(s)==len(w):
        for i,(a,b) in enumerate(zip(s,w)):
            a=number(a,86400)
            if a is not None:points.append({"duration_seconds":a,"watts":number(b,3500),"watts_per_kg":number(kg[i],100) if isinstance(kg,list) and len(kg)==len(s) else None})
    models=[{"model_type":m["type"],"cp_w":number(m.get("criticalPower"),1000),"w_prime_j":number(m.get("wPrime"),150000),
             "pmax_w":number(m.get("pMax"),3500),"ftp_w":number(m.get("ftp"),1000)} for m in (item.get("powerModels") or []) if isinstance(m,dict) and m.get("type") in MODEL_TYPES]
    return {"points":points,"models":models,"platform_metrics":platform_measurements(item)}
def normalize_history(data, aid):
    if not isinstance(data,dict) or data.get("schema_version")!=1 or data.get("athlete_id")!=aid:raise ValueError("Historical export athlete identity mismatch")
    out=[]; seen=set()
    for r in data.get("history",[]):
        if r.get("athlete_id",aid)!=aid:raise ValueError("Cross-athlete historical row")
        period=r.get("period")
        if period not in {"all","90d","42d","weekly"}:raise ValueError("Unsupported historical period")
        snap=r["snapshot_at"];_,capture_day=capture_time(snap)
        start=day(r["period_start"]) if r.get("period_start") else None
        end=day(r["period_end"]) if r.get("period_end") else None
        if (end and end>capture_day) or (start and start>capture_day) or (start and end and start>end):raise ValueError("Invalid historical period")
        boundary_days=(date.fromisoformat(end)-date.fromisoformat(start)).days+1 if start and end else None
        key=(period,start,end,snap)
        if key in seen:raise ValueError("Duplicate historical period")
        seen.add(key)
        status=r.get("source_status")
        if status not in {"available","unavailable"}:raise ValueError("Invalid historical status")
        payload=r.get("payload") or {}
        items=payload.get("list",[]) if isinstance(payload,dict) else []
        norm=normalized_curve(items[0] if status=="available" and isinstance(items,list) and items else None)
        out.append({"athlete_id":aid,"period":period,"snapshot_at":snap,"capture_date":capture_day,"start":start,"end":end,"kind":"normal",
                    "source":"explicit_private_history","boundary_days":boundary_days,"status":"available" if any(p["watts"] is not None or p["watts_per_kg"] is not None for p in norm["points"]) else "unavailable",**norm})
    return out
def paired_models(curve, weight):
    if curve.get("status")!="available":return [],[]
    p=curve.get("platform_metrics",{})
    models=[];warnings=[]
    map_w=number(p.get("map_watts"),1500);map_kg=number(p.get("map_wkg"),40);curve_weight=number(p.get("curve_weight_kg"),160)
    mismatch=bool(map_w and map_kg and curve_weight and abs(map_w/curve_weight-map_kg)>.02)
    if mismatch:warnings.append({"metric":"map_wkg","reason":"map_weight_unit_mismatch_review","threshold_wkg":.02})
    for m in curve.get("models",[]):
        if m.get("model_type") not in MODEL_TYPES:continue
        cp=number(m.get("cp_w"),1000);wp=number(m.get("w_prime_j"),150000)
        peak=number(m.get("pmax_w"),3500);ftp=number(m.get("ftp_w"),1000)
        quality="quality_warning" if cp and peak and cp>=peak else "platform_model_estimate"
        models.append({"model_type":m["model_type"],"cp_w":cp,"w_prime_j":wp,"eftp_w":ftp,"pmax_w":peak,
                       "cp_wkg_snapshot":round(cp/weight,3) if cp and weight else None,
                       "w_prime_jkg_snapshot":round(wp/weight,2) if wp and weight else None,
                       "cp_map_ratio_pct":round(100*cp/map_w,2) if cp and map_w and not mismatch else None,
                       "status":quality})
    for m in models:
        if m["cp_w"] and map_w and m["cp_w"]>=map_w and not mismatch:warnings.append({"metric":"cp_map_ratio_pct","model_type":m["model_type"],"reason":"cp_at_or_above_map_review"})
    fft=[m for m in models if m["model_type"]=="FFT_CURVES"]
    mort=[m for m in models if m["model_type"]=="MORTON_3P"]
    if len(fft)==len(mort)==1 and fft[0]["status"]==mort[0]["status"]=="platform_model_estimate":
        for key,limit in (("cp_w",15),("w_prime_j",30)):
            x,y=fft[0][key],mort[0][key]
            if x and y and abs(100*(y-x)/x)>limit:
                warnings.append({"metric":key,"change_pct":round(100*(y-x)/x,2),"threshold_pct":limit,"reason":"engineering_cross_model_review","baseline":"FFT_CURVES","comparison":"MORTON_3P"})
    return models,warnings
def points_for(c):
    result={}
    for p in c.get("points",[]):
        sec=number(p.get("duration_seconds"),86400)
        if sec is None:continue
        # duplicate durations are not resolved arbitrarily
        result[sec]=None if sec in result else p
    return result
def comparative_profile(curves, history, snapshot, observed, mode, rides=()):
    weight=number(snapshot.get("weight_kg"),160) if snapshot else None
    if weight is not None and weight<25:weight=None
    rows=[];flags=[]
    for c in list(curves)+list(history):
        if c.get("kind")!="normal":continue
        period=c.get("period","weekly");base={k:c.get(k) for k in ("start","end","snapshot_at","capture_date","source","boundary_days")}
        valid=c.get("status")=="available"
        p=points_for(c) if valid else {}
        absolute=[{"duration_s":s,"watts":number((p.get(s) or {}).get("watts"),3500)} for s in ABS]
        relative=[{"duration_s":s,"wkg":number((p.get(s) or {}).get("watts_per_kg"),100)} for s in REL]
        models,warnings=paired_models(c,weight)
        row={**base,"period":period,"status":c.get("status"),"absolute":absolute,"relative":relative,"models":models,"platform_metrics":clean_measurements(c.get("platform_metrics")) if valid else clean_measurements({})}
        rows.append(row)
        if period in {"90d","42d"} and c.get("boundary_days") is not None and c["boundary_days"]!=int(period[:-1]):flags.append({**base,"period":period,"reason":"nominal_window_vs_inclusive_dates","metric":"boundary_days"})
        flags.extend({**base,"period":period,**w} for w in warnings)
    # Compare bounded observations against the all-time snapshot's capture cutoff.
    # Earlier snapshots still participate in correction review; no claim of physiological decline.
    def compare(a,r,reason):
        for key,val,limit in (("absolute","watts",1.),("relative","wkg",.02)):
            ap={x["duration_s"]:x[val] for x in a[key]}
            for point in r[key]:
                x=ap.get(point["duration_s"]);y=point[val]
                if x and y and y-x>limit:
                    flags.append({"period":r["period"],"start":r["start"],"end":r["end"],"snapshot_at":r.get("snapshot_at"),"alltime_snapshot_at":a.get("snapshot_at"),"metric":val,"duration_s":point["duration_s"],"reason":reason,"tolerance":limit})
    alltime=[r for r in rows if r["period"]=="all" and r["status"]=="available" and r.get("snapshot_at")]
    alltime.sort(key=lambda r:capture_time(r["snapshot_at"])[0])
    for a in alltime:
        cutoff=a.get("capture_date") or capture_time(a["snapshot_at"])[1]
        for r in rows:
            if r["period"]=="all" or not r.get("end") or r["end"]>cutoff:continue
            compare(a,r,"recent_exceeds_alltime_source_conflict")
    for older,newer in zip(alltime,alltime[1:]):
        compare(newer,older,"alltime_correction_review")
    # UI displays latest capture per nominal all/90d/42d; dated weekly rows retain distinct periods.
    selected={};weekly=[]
    for r in rows:
        if r["period"]=="weekly" and r.get("source")!="explicit_private_history":
            weekly.append(r);continue
        key=(r["period"],r["start"],r["end"]) if r["period"]=="weekly" else (r["period"],)
        old=selected.get(key)
        if old is None or capture_time(r["snapshot_at"])[0]>capture_time(old["snapshot_at"])[0]:selected[key]=r
    displayed=weekly+list(selected.values())
    obs={p["duration_s"]:p for p in observed}
    relative_best={}
    for ride in rides:
        for point in ride["power"]["points"]:
            v=number(point.get("wkg"),100);s=point["duration_s"]
            if v is not None and v>relative_best.get(s,{}).get("wkg",0):relative_best[s]={"wkg":v,"date":ride["date"],"weight_date":ride.get("weight_date")}
    fit={"absolute":[{"duration_s":s,"watts":number(obs.get(s,{}).get("watts"),3500)} for s in ABS],"relative":[{"duration_s":s,"wkg":None,**relative_best.get(s,{})} for s in REL]}
    notes={"track_sprint":"看絕對5–30秒、30–60秒衰減與迴轉；功率曲線不是天賦判決。",
           "track_endurance":"優先絕對 CP、30秒–5分鐘、W′容量；W′恢復只依個別校準，不可由容量反推。",
           "road":"分別看 CP/kg、5–120分鐘相對功率與平路ITT絕對瓦；耐久須核實疲勞窗，不以估值代替。"}[mode]
    return {"snapshot":snapshot or {},"periods":displayed,"historical_observations":rows,"coverage":{k:sum(r["period"]==k and r["status"]=="available" for r in displayed) for k in ("all","90d","42d","weekly")},
            "fit_observation":fit,"warnings":flags,"assessment":notes,
            "limitations":["CP/kg、W′ J/kg 使用目前快照體重，不代表歷史峰值體重。","FFT/ECP 非獨立驗證；跨模型差異只作工程審查。","VO₂max_5m 是5分鐘衍生估計，非直接生理測量或獨立證據。","MAP 取 mapPlot.mapWatts、mapPlot.map；不以5分鐘MMP代替。","全期/90d/42d 只呈現明確提供之資料，不從最近四週外推。"]}
