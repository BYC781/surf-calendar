"""資料來源：Open-Meteo（海浪、風）與中央氣象署潮汐預報。"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TPE = timezone(timedelta(hours=8))

# 模式代碼 → 顯示名稱。只列出實測在台灣有資料的模式（2026-12 檢查）。
WAVE_MODELS = {"ecmwf_wam": "ECMWF", "meteofrance_wave": "MeteoFrance", "dwd_gwam": "DWD", "ncep_gfswave016": "GFS"}
WIND_MODELS = {
    "ecmwf_ifs025": "ECMWF", "gfs_seamless": "GFS", "icon_seamless": "ICON", "jma_seamless": "JMA",
    "gem_seamless": "GEM", "ukmo_seamless": "UKMO", "meteofrance_seamless": "MeteoFrance", "cma_grapes_global": "CMA",
}


def get_json(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.load(r)
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def open_meteo(base, lat, lon, variables, models, extra=None):
    """回傳 (times, {model: {var: [values]}})；整個模式全是 null 的會被丟掉。"""
    q = {"latitude": lat, "longitude": lon, "hourly": ",".join(variables), "models": ",".join(models),
         "timezone": "Asia/Taipei", "forecast_days": 7, **(extra or {})}
    h = get_json(f"{base}?{urllib.parse.urlencode(q)}")["hourly"]
    out = {}
    for m in models:
        series = {v: h.get(f"{v}_{m}", [None] * len(h["time"])) for v in variables}
        if any(x is not None for x in series[variables[0]]):
            out[m] = series
    return h["time"], out


def fetch_waves(lat, lon):
    return open_meteo("https://marine-api.open-meteo.com/v1/marine", lat, lon,
                      ["wave_height", "wave_period", "wave_direction"], list(WAVE_MODELS))


def fetch_winds(lat, lon):
    return open_meteo("https://api.open-meteo.com/v1/forecast", lat, lon,
                      ["wind_speed_10m", "wind_direction_10m", "wind_gusts_10m"], list(WIND_MODELS),
                      {"wind_speed_unit": "kn"})


def parse_tides(data):
    """CWA F-A0021-001 JSON → {LocationId: [(datetime 台北時間無時區, '滿潮'|'乾潮', 潮高cm|None)]}"""
    out = {}
    for item in data.get("records", {}).get("TideForecasts", []):
        loc = item.get("Location", item)
        rows = []
        for day in loc.get("TimePeriods", {}).get("Daily", []):
            for t in day.get("Time", []):
                if t.get("Tide") not in ("滿潮", "乾潮") or not t.get("DateTime"):
                    continue
                dt = datetime.fromisoformat(t["DateTime"])
                if dt.tzinfo:
                    dt = dt.astimezone(TPE).replace(tzinfo=None)
                cm = (t.get("TideHeights") or {}).get("AboveLocalMSL")
                rows.append((dt, t["Tide"], cm))
        out[loc.get("LocationId")] = sorted(rows)
    return out


def fetch_tides(location_ids):
    """沒有 CWA_API_KEY 或 API 失敗時回傳 {}，評分就不看潮汐。"""
    key = os.environ.get("CWA_API_KEY", "").strip()
    ids = sorted({i for i in location_ids if i})
    if not key or not ids:
        print("潮汐：未設定 CWA_API_KEY，略過", file=sys.stderr)
        return {}
    q = urllib.parse.urlencode({"Authorization": key, "LocationId": ",".join(ids), "format": "JSON"})
    try:
        return parse_tides(get_json(f"https://opendata.cwa.gov.tw/api/v1/rest/datastore/F-A0021-001?{q}"))
    except Exception as e:  # 不印網址，避免金鑰進 log
        print(f"潮汐：CWA 取得失敗（{type(e).__name__}），略過", file=sys.stderr)
        return {}
