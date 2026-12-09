#!/usr/bin/env python3
"""
check_eta.py — Cruce ETA Fullcargo vs VesselFinder (AIS) by IMO

VesselFinder official API (https://api.vesselfinder.com/vessels):
  requires userkey + imo and/or mmsi (not free-text name).

Set key (never commit it):
  export VESSELFINDER_API_KEY=...
  or put VESSELFINDER_API_KEY=... in:
    <APP_DIR>/.env   (p. ej. /opt/socios-por-nave-template/.env)
    /etc/socios-por-nave-template.env

Without a key the script runs in OFFLINE mode:
  - Migrates schema (eta_fullcargo, eta_vesselfinder, last_check, diferencia_horas)
  - Sets last_check; leaves eta_vesselfinder / diferencia_horas as null
  - Logs that a paid API key is required for live ETAs

--demo: invents a small simulated VesselFinder ETA (±0–12h) for UI testing only.
Timezone for stamps / diffs: Asia/Shanghai.
Does NOT modify eta or eta_fullcargo.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

DIR = Path(__file__).resolve().parent
DATA = DIR / "data.json"
LOG = DIR / "eta_check.log"
VF_FOUND = DIR / "vf_etas_found.json"
VF_VESSELS = DIR / "vf_vessels.json"
ENV_CANDIDATES = [DIR / ".env", Path("/etc/socios-por-nave-template.env")]

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Asia/Shanghai")
except Exception:
    TZ = timezone(timedelta(hours=8))  # Asia/Shanghai fallback

VF_API = "https://api.vesselfinder.com/vessels"
UTC = timezone.utc

# Naves marítimas de la hoja de seguimiento → IMO.
# Se carga desde vf_vessels.json (mismo directorio): [{"vessel": "MV Sample Star", "imo": 9000001, "prefer_port": "Shanghai"}, ...]
# Si prefieres, puedes escribir la lista aquí directamente.
def _load_imo_map() -> dict[str, int]:
    out: dict[str, int] = {}
    if VF_VESSELS.is_file():
        try:
            items = json.loads(VF_VESSELS.read_text(encoding="utf-8"))
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, dict) and it.get("vessel") and it.get("imo"):
                        out[str(it["vessel"]).upper()] = int(it["imo"])
        except Exception:
            pass
    return out


IMO_MAP: dict[str, int] = _load_imo_map()

SOUTH_CHINA_HINTS = (
    "NANSHA",
    "SHENZHEN",
    "YANTIAN",
    "SHEKOU",
    "GUANGZHOU",
    "HONG KONG",
    "HONGKONG",
    "HKG",
    "CNSHK",
    "CNYTN",
    "CNSWA",
    "CNNSA",
    "CNGGZ",
)


def now_sh() -> datetime:
    return datetime.now(TZ)


def log(msg: str) -> None:
    # Never include API keys in logs
    safe = re.sub(r"(userkey=)[^&\s]+", r"\1[REDACTED]", msg, flags=re.I)
    safe = re.sub(r"(VESSELFINDER_API_KEY[=:\s]+)(\S+)", r"\1[REDACTED]", safe, flags=re.I)
    line = f"{now_sh().isoformat(timespec='seconds')} {safe}"
    print(line)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def load_env() -> None:
    for p in ENV_CANDIDATES:
        if not p.is_file():
            continue
        try:
            for raw in p.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
        except OSError as e:
            log(f"WARN: could not read env {p}: {e}")


def norm_vessel(name: str) -> str:
    """Uppercase, strip punctuation/spaces for matching ARRIBOS ↔ data.json."""
    s = (name or "").upper()
    s = s.replace(".", " ")
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_eta(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    # Strip trailing " UTC"
    if s.upper().endswith(" UTC"):
        s = s[:-4].strip() + "+00:00"
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=TZ)
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            # VesselFinder AIS ETA without TZ is UTC per docs
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(TZ)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime(s[:19] if len(s) >= 19 else s, fmt).replace(tzinfo=UTC).astimezone(TZ)
            except ValueError:
                continue
        return None


def iso_out(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.astimezone(TZ).isoformat(timespec="seconds")


def migrate_record(r: dict) -> None:
    if not r.get("eta_fullcargo") and r.get("eta"):
        r["eta_fullcargo"] = r["eta"]
    r.setdefault("eta_vesselfinder", None)
    r.setdefault("last_check", None)
    r.setdefault("diferencia_horas", None)


def hours_diff(vf: datetime, fc: datetime) -> float:
    return round((vf - fc).total_seconds() / 3600.0, 2)


def is_south_china(dest: str) -> bool:
    d = (dest or "").upper()
    return any(h in d for h in SOUTH_CHINA_HINTS)


def is_shanghai(dest: str) -> bool:
    d = (dest or "").upper()
    return "SHANGHAI" in d or "CNSHA" in d or d.strip() in {"SHA", "CNSHG"}


def load_prefer_ports() -> dict[str, str]:
    out: dict[str, str] = {}
    if VF_VESSELS.is_file():
        try:
            items = json.loads(VF_VESSELS.read_text(encoding="utf-8"))
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, dict) and it.get("vessel"):
                        out[norm_vessel(str(it["vessel"]))] = str(it.get("prefer_port") or "")
        except Exception as e:
            log(f"WARN: could not read vf_vessels.json: {e}")
    return out


def fetch_vf_by_imos(api_key: str, imos: list[int]) -> dict[int, dict[str, Any]]:
    """Query VesselFinder Vessels API by IMO list. Returns imo → parsed AIS info.
    Never logs the raw key.
    """
    result: dict[int, dict[str, Any]] = {}
    if not imos:
        return result
    # Batch to keep URL reasonable; API accepts comma-separated IMOs
    batch_size = 20
    for i in range(0, len(imos), batch_size):
        batch = imos[i : i + batch_size]
        params = urllib.parse.urlencode(
            {
                "userkey": api_key,
                "imo": ",".join(str(x) for x in batch),
                "format": "json",
            }
        )
        url = f"{VF_API}?{params}"
        # Redacted URL for logs
        log_url = f"{VF_API}?userkey=[REDACTED]&imo={','.join(str(x) for x in batch)}&format=json"
        req = urllib.request.Request(url, headers={"User-Agent": "socios-por-nave-template-eta/1.1"})
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                bal = resp.headers.get("X-API-BALANCE-NEW")
                cost = resp.headers.get("X-API-CREDIT-COST")
                if bal or cost:
                    log(f"VF API batch ok cost={cost} balance_new={bal} url={log_url}")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:400]
            body = re.sub(r"(userkey[=:\s]+)(\S+)", r"\1[REDACTED]", body, flags=re.I)
            log(f"VF API HTTP {e.code}: {body}")
            continue
        except Exception as e:
            log(f"VF API error: {type(e).__name__}: {e}")
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            log("VF API non-JSON response")
            continue
        if isinstance(data, dict) and "error" in data:
            err = str(data.get("error"))
            err = re.sub(r"(userkey[=:\s]+)(\S+)", r"\1[REDACTED]", err, flags=re.I)
            log(f"VF API error field: {err}")
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            ais = item.get("AIS") if isinstance(item.get("AIS"), dict) else item
            if not isinstance(ais, dict):
                continue
            imo_raw = ais.get("IMO") or item.get("IMO")
            try:
                imo = int(imo_raw)
            except (TypeError, ValueError):
                continue
            if imo <= 0:
                continue
            dest = ais.get("DESTINATION") or ais.get("destination") or ""
            eta_raw = ais.get("ETA") or ais.get("eta") or ""
            eta_ais = ais.get("ETA_AIS") or ""
            name = ais.get("NAME") or ais.get("name") or ""
            locode = ais.get("LOCODE") or ""
            ts = ais.get("TIMESTAMP") or ""
            dt = parse_eta(eta_raw) if eta_raw else None
            result[imo] = {
                "imo": imo,
                "name_ais": name,
                "destination": dest,
                "locode": locode,
                "eta_raw": eta_raw,
                "eta_ais": eta_ais,
                "timestamp": ts,
                "eta_dt": dt,
                "raw_ais_keys": sorted(ais.keys()),
            }
    return result


def try_public_fallback(vessel_name: str) -> Optional[datetime]:
    """Light public-page attempt. Usually bot-blocked; best-effort only."""
    q = urllib.parse.quote(vessel_name)
    url = f"https://www.vesselfinder.com/vessels?name={q}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; socios-por-nave-template/1.1)",
            "Accept": "text/html",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="replace")[:50000]
        m = re.search(r"ETA[^0-9]{0,40}(20\d{2}-\d{2}-\d{2}[ T]\d{2}:\d{2})", html, re.I)
        if m:
            return parse_eta(m.group(1))
        log(f"Public fallback: no ETA parsed for '{vessel_name}'")
    except Exception as e:
        log(f"Public fallback blocked/failed for '{vessel_name}': {type(e).__name__}: {e}")
    return None


def demo_eta(fc: datetime, vessel: str) -> datetime:
    offset_h = (sum(ord(c) for c in vessel) % 25) - 12  # -12 .. +12
    return fc + timedelta(hours=offset_h)


def atomic_write_json(path: Path, data: Any) -> None:
    fd, tmp = tempfile.mkstemp(prefix=path.stem + ".", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def backup_data() -> Optional[Path]:
    if not DATA.is_file():
        return None
    stamp = now_sh().strftime("%Y%m%d-%H%M%S")
    bak = DIR / f"data.json.bak.{stamp}"
    bak.write_bytes(DATA.read_bytes())
    log(f"BACKUP {bak}")
    return bak


def select_records_near(rows: list) -> list[int]:
    now = now_sh()
    out = []
    for i, r in enumerate(rows):
        migrate_record(r)
        fc = parse_eta(r.get("eta_fullcargo") or r.get("eta"))
        if fc is None:
            continue
        if now <= fc <= now + timedelta(hours=48):
            out.append(i)
    return out


def build_name_index(rows: list) -> dict[str, list[int]]:
    idx: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            continue
        key = norm_vessel(str(r.get("vessel") or ""))
        if key:
            idx.setdefault(key, []).append(i)
    return idx


def port_note(prefer: str, destination: str) -> str:
    """Note whether AIS destination matches preferred South China / Shanghai rule."""
    pref = (prefer or "").upper()
    dest = destination or ""
    if not dest:
        return "no AIS destination; using sole next ETA if any"
    if "SOUTH" in pref or "NANSHA" in pref or "HONG KONG" in pref:
        if is_south_china(dest):
            return f"AIS destination matches South China prefer ({prefer}): {dest}"
        if is_shanghai(dest):
            return f"prefer South China but AIS next port is Shanghai: {dest} (sole ETA used)"
        return f"prefer South China; AIS next port other: {dest} (sole ETA used)"
    if "SHANGHAI" in pref:
        if is_shanghai(dest):
            return f"AIS destination matches Shanghai prefer: {dest}"
        return f"prefer Shanghai; AIS next port other: {dest} (sole ETA used)"
    return f"AIS destination: {dest}"


def main() -> int:
    ap = argparse.ArgumentParser(description="Cross-check Fullcargo ETA vs VesselFinder (by IMO)")
    ap.add_argument("--weekly", action="store_true", help="Check sea vessels listed in vf_vessels.json by IMO (default)")
    ap.add_argument("--near", action="store_true", help="Only vessels with Fullcargo ETA within next 48h")
    ap.add_argument("--dry-run", action="store_true", help="Do not write data.json / vf_etas_found.json")
    ap.add_argument("--demo", action="store_true", help="Simulate VesselFinder ETAs for UI testing")
    ap.add_argument("--try-public", action="store_true", help="Attempt fragile public HTML scrape (usually blocked)")
    args = ap.parse_args()
    mode = "near" if args.near else "weekly"

    load_env()
    api_key = os.environ.get("VESSELFINDER_API_KEY", "").strip()

    if not DATA.is_file():
        log(f"ERROR: missing {DATA}")
        return 1

    try:
        rows = json.loads(DATA.read_text(encoding="utf-8"))
    except Exception as e:
        log(f"ERROR: cannot parse data.json: {e}")
        return 1
    if not isinstance(rows, list):
        log("ERROR: data.json root must be a list")
        return 1

    for r in rows:
        if isinstance(r, dict):
            migrate_record(r)

    prefer_ports = load_prefer_ports()
    name_index = build_name_index(rows)
    stamp = iso_out(now_sh())

    # Canonical vessel list for weekly: IMO_MAP (+ prefer_port from vf_vessels)
    weekly_vessels = [
        {
            "vessel": name,
            "imo": imo,
            "prefer_port": prefer_ports.get(norm_vessel(name), ""),
            "norm": norm_vessel(name),
        }
        for name, imo in IMO_MAP.items()
    ]

    log(
        f"START mode={mode} dry_run={args.dry_run} demo={args.demo} "
        f"api_key={'yes' if api_key else 'no'} weekly_vessels={len(weekly_vessels)}"
    )
    if not api_key and not args.demo:
        log("NOTE: VESSELFINDER_API_KEY not set — OFFLINE mode. Paid VesselFinder API required for live ETAs.")

    # Fetch AIS for weekly list (or near subset)
    targets = weekly_vessels
    if mode == "near":
        near_idxs = select_records_near(rows)
        near_norms = {norm_vessel(str(rows[i].get("vessel") or "")) for i in near_idxs}
        targets = [v for v in weekly_vessels if v["norm"] in near_norms]
        # Also include near vessels that are not in IMO_MAP? Skip — API needs IMO.
        log(f"NEAR filter: {len(targets)} of {len(weekly_vessels)} ARRIBOS vessels in 48h window")

    vf_by_imo: dict[int, dict[str, Any]] = {}
    if args.demo:
        pass
    elif api_key:
        imos = [int(v["imo"]) for v in targets]
        vf_by_imo = fetch_vf_by_imos(api_key, imos)
        log(f"VF API returned AIS for {len(vf_by_imo)}/{len(imos)} IMOs")
    elif args.try_public:
        log("Public fallback per vessel (no API key)")

    found_rows: list[dict[str, Any]] = []
    updated_records = 0
    got_eta = 0
    failed = 0

    for v in targets:
        vessel = v["vessel"]
        imo = int(v["imo"])
        prefer = v["prefer_port"]
        idxs = name_index.get(v["norm"], [])
        # Also try without trailing single letters quirks (p. ej. "MV DEMO R" vs "MV DEMO R.")
        if not idxs and v["norm"].endswith(" R"):
            idxs = name_index.get(v["norm"][:-2].strip(), [])

        vf_dt: Optional[datetime] = None
        destination = ""
        note = ""
        error = None
        name_ais = ""
        eta_raw = ""

        if args.demo:
            # Use first matching record's Fullcargo ETA as base, else now+7d
            base = None
            if idxs:
                base = parse_eta(rows[idxs[0]].get("eta_fullcargo") or rows[idxs[0]].get("eta"))
            if base is None:
                base = now_sh() + timedelta(days=7)
            vf_dt = demo_eta(base, vessel)
            destination = "(demo)"
            note = "demo ETA"
            log(f"DEMO ETA for '{vessel}' IMO {imo}: {iso_out(vf_dt)}")
        elif api_key:
            info = vf_by_imo.get(imo)
            if not info:
                error = "no AIS record returned for IMO"
                failed += 1
                log(f"FAIL '{vessel}' IMO {imo}: {error}")
            else:
                name_ais = str(info.get("name_ais") or "")
                destination = str(info.get("destination") or "")
                eta_raw = str(info.get("eta_raw") or "")
                vf_dt = info.get("eta_dt")
                note = port_note(prefer, destination)
                if vf_dt is None:
                    error = f"AIS present but no parseable ETA (raw={eta_raw!r} dest={destination!r})"
                    failed += 1
                    log(f"FAIL '{vessel}' IMO {imo}: {error}")
                else:
                    got_eta += 1
                    log(
                        f"OK '{vessel}' IMO {imo} eta_vf={iso_out(vf_dt)} "
                        f"dest={destination!r} prefer={prefer!r}"
                    )
        elif args.try_public:
            vf_dt = try_public_fallback(vessel)
            if vf_dt:
                got_eta += 1
                note = "public scrape"
            else:
                failed += 1
                error = "public scrape failed"
        else:
            failed += 1
            error = "offline: no API key"
            # Still stamp last_check on matching records below

        entry = {
            "vessel": vessel,
            "imo": imo,
            "prefer_port": prefer,
            "in_data_json": bool(idxs),
            "data_json_rows": len(idxs),
            "name_ais": name_ais or None,
            "destination": destination or None,
            "eta_raw_utc": eta_raw or None,
            "eta_vesselfinder": iso_out(vf_dt),
            "note": note or None,
            "error": error,
            "checked_at": stamp,
        }
        found_rows.append(entry)

        # Apply to matching data.json records (do NOT change eta / eta_fullcargo)
        for i in idxs:
            r = rows[i]
            migrate_record(r)
            r["last_check"] = stamp
            fc_i = parse_eta(r.get("eta_fullcargo") or r.get("eta"))
            if vf_dt is not None:
                r["eta_vesselfinder"] = iso_out(vf_dt)
                if fc_i is not None:
                    r["diferencia_horas"] = hours_diff(vf_dt, fc_i)
                else:
                    r["diferencia_horas"] = None
            else:
                if not r.get("eta_vesselfinder"):
                    r["diferencia_horas"] = None
            updated_records += 1

    found_rows.sort(key=lambda x: x["vessel"])

    if args.dry_run:
        log(f"DRY-RUN done; would update records={updated_records} got_eta={got_eta} failed={failed}")
        log(f"DRY-RUN sample found: {json.dumps(found_rows[:3], ensure_ascii=False)}")
    else:
        try:
            backup_data()
            atomic_write_json(DATA, rows)
            atomic_write_json(VF_FOUND, found_rows)
            log(
                f"WROTE {DATA} updated_records={updated_records}; "
                f"WROTE {VF_FOUND} vessels={len(found_rows)} got_eta={got_eta} failed={failed}"
            )
        except Exception as e:
            log(f"ERROR writing outputs: {e}")
            return 1

    log("DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
