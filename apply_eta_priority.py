#!/usr/bin/env python3
"""Actualiza campos VesselFinder en data.json y calcula eta_display (prioridad VF > ARRIBOS 26-27 > Fullcargo).
No toca 'eta' ni 'eta_fullcargo'. Uso: python3 apply_eta_priority.py <data.json> <vf_run.json> <arribos_sheet.json> <vf_etas_found.json> <checked_at_iso> <today YYYY-MM-DD>
"""
import json, re, sys, datetime as dt
data_p, vf_p, arr_p, vfout_p, chk, today = sys.argv[1:7]
norm = lambda s: re.sub(r'[^A-Z0-9]', '', str(s).upper())
def iso(v):
    if not v: return None
    s = str(v).strip()
    m = re.match(r'^(\d{4})-(\d{2})-(\d{2})', s)
    if m: return f"{m[1]}-{m[2]}-{m[3]}"
    m = re.match(r'^(\d{1,2})[./-](\d{1,2})[./-](\d{4})', s)
    if m: return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}"
    return None

SOUTH_SH = ["NANSHA","SHENZHEN","YANTIAN","SHEKOU","GUANGZHOU","HONG KONG","HONGKONG","SHANGHAI","YANGSHAN","CNYSH","CNYSA"]
OTHER_CN = ["TIANJIN","XINGANG","QINGDAO","NINGBO","XIAMEN","CNXMN","DALIAN","EZHOU","ZHUHAI","ZHENGZHOU","BEIJING","LIUHENG","ZHOUSHAN","CNZOS","TAICANG"]
def port_class(port, destinos):
    p = str(port or "").upper()
    if not p: return "unknown"
    if "MEXICO" in p or "MÉXICO" in p: return "non_china"
    if any(k in p for k in SOUTH_SH): return "south_shanghai"
    if any(k in p for k in OTHER_CN) or "CHINA" in p:
        # mismo puerto que el destino Fullcargo de la nave (p.ej. Tianjin)
        for d in destinos:
            dn = norm(d)
            if dn and (dn in norm(p) or ("TIANJIN" in dn and "XINGANG" in p)):
                return "same_as_destino"
        return "other_china"
    return "non_china"

vf = json.load(open(vf_p))
arr = json.load(open(arr_p))["vessels"]
arr_n = {norm(k): v for k, v in arr.items()}
d = json.load(open(data_p))

dest_by_vessel = {}
for r in d:
    dest_by_vessel.setdefault(norm(r["vessel"]), set()).add(r.get("destino"))

vf_info = {}
for o in vf:
    k = norm(o["vessel"])
    o = dict(o)
    o["page_url"] = f"https://www.vesselfinder.com/vessels/details/{o['imo']}"
    o["checked_at"] = chk
    o["source"] = "WebFetch vesselfinder.com/vessels/details/<IMO>"
    cls = port_class(o["eta_port"], dest_by_vessel.get(k, set()))
    e = iso(o["eta_vesselfinder"])
    past = bool(e and e < today)
    usable = cls in ("south_shanghai", "same_as_destino") and not past
    reason = None
    if not usable:
        bits = []
        if past: bits.append("ETA VF ya pasada")
        if cls == "non_china": bits.append("puerto VF fuera de China")
        elif cls == "other_china": bits.append("puerto VF en China pero no Sur de China/Shanghai")
        elif cls == "unknown": bits.append("sin puerto VF")
        reason = "; ".join(bits)
    o.update(vf_port_class=cls, vf_usable=usable, vf_unusable_reason=reason, in_arribos_sheet=k in arr_n,
             arribos_etas=arr_n.get(k, {}).get("etas", []) if k in arr_n else [])
    vf_info[k] = o

json.dump([vf_info[norm(o["vessel"])] for o in vf], open(vfout_p, "w"), indent=1, ensure_ascii=False)

def arribos_eta(k):
    etas = sorted({iso(x) for x in arr_n[k].get("etas", []) if iso(x)})
    if not etas: return None
    fut = [x for x in etas if x >= today]
    return fut[0] if fut else etas[-1]

n_vf = 0
for r in d:
    k = norm(r["vessel"])
    o = vf_info.get(k)
    if o:
        r["eta_vesselfinder"] = o["eta_vesselfinder"]
        r["eta_vesselfinder_port"] = o["eta_port"]
        r["eta_vesselfinder_note"] = o["notes"] or None
        r["last_check"] = chk
        ef = r.get("eta_fullcargo")
        if ef:
            a = dt.datetime.fromisoformat(o["eta_vesselfinder"]); b = dt.datetime.fromisoformat(ef[:16])
            r["diferencia_horas"] = round((a - b).total_seconds()/3600, 1)
        n_vf += 1
    in_arr = k in arr_n
    r["in_arribos_sheet"] = in_arr
    r["eta_arribos"] = arribos_eta(k) if in_arr else None
    # prioridad
    if o and o["vf_usable"]:
        disp, src, note = iso(o["eta_vesselfinder"]), "VesselFinder", f"VF → {o['eta_port']}"
    elif in_arr and r["eta_arribos"]:
        disp, src = r["eta_arribos"], "ARRIBOS"
        note = ("VF descartado: " + o["vf_unusable_reason"]) if o else None
    else:
        disp, src = iso(r.get("eta_fullcargo") or r.get("eta")), "Fullcargo"
        bits = []
        if o and not o["vf_usable"]: bits.append("VF descartado: " + o["vf_unusable_reason"])
        elif not o: bits.append("sin dato VF")
        bits.append("en ARRIBOS 26-27 sin ETA" if in_arr else "no está en ARRIBOS 26-27")
        note = "; ".join(bits)
    r["eta_display"] = disp
    r["eta_display_source"] = src
    r["eta_display_note"] = note

json.dump(d, open(data_p, "w"), indent=1, ensure_ascii=False)
print("rows with VF:", n_vf)
