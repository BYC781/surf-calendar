from datetime import date, datetime, timedelta

import pytest
from icalendar import Calendar

from surfcal import build, score, sources

SPOT = {"name": "金山中角", "short": "中角", "slug": "zhongjiao", "swell_dir": [320, 70],
        "offshore_wind": [150, 240], "wave_height": [0.6, 2.5], "min_period": 6, "tide": "mid"}


def fake_om(day0, models, vals):
    """產生 open_meteo 形式的假資料：7 天每小時固定值。"""
    times = [(datetime.combine(day0, datetime.min.time()) + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M")
             for i in range(24 * 7)]
    return times, {m: {k: [v] * len(times) for k, v in vals.items()} for m in models}


def test_scoring_rules():
    assert score.stars(SPOT, 1.2, 10, 30, 6, 200) == 5          # 好浪、離岸
    assert score.stars(SPOT, 1.2, 10, 30, 20, 20) == 1          # 強向岸風
    assert score.stars(SPOT, 0.3, 10, 30, 2, 200) == 1          # 太小
    assert score.stars(SPOT, None, 10, 30, 2, 200) is None
    assert score.stars(SPOT, 1.2, 10, 180, 3, 200) < score.stars(SPOT, 1.2, 10, 30, 3, 200)  # 浪向被擋
    assert score.stars(SPOT, 1.2, 10, 30, 3, 200, 0.0) < score.stars(SPOT, 1.2, 10, 30, 3, 200, 0.5)  # 偏好中潮
    assert score.stars(SPOT, 1.2, 10, 30, 3, 200, None) == 5    # 沒潮汐就不看潮汐


def test_directions_wrap():
    assert score.in_range(350, [320, 70]) and score.in_range(10, [320, 70]) and not score.in_range(180, [320, 70])
    assert score.wind_kind(200, [150, 240]) == "offshore"
    assert score.wind_kind(10, [150, 240]) == "onshore"
    assert score.wind_kind(100, [150, 240]) == "cross"
    assert score.circ_mean([350, 10]) == 0
    assert score.consensus({"a": (1.0, 8, 350), "b": (2.0, 9, 10), "c": (1.4, 7, 0)}, {})["h"] == 1.4


def test_tide_level_and_parse():
    sample = {"records": {"TideForecasts": [{"Location": {"LocationId": "O00100", "TimePeriods": {"Daily": [
        {"Date": "2026-12-28", "Time": [
            {"DateTime": "2026-12-28T03:00:00+08:00", "Tide": "乾潮", "TideHeights": {"AboveLocalMSL": -50}},
            {"DateTime": "2026-12-28T09:00:00+08:00", "Tide": "滿潮", "TideHeights": {"AboveLocalMSL": 60}}]}]}}}]}}
    ext = sources.parse_tides(sample)["O00100"]
    assert ext[0] == (datetime(2026, 12, 28, 3), "乾潮", -50)
    assert score.tide_level(ext, datetime(2026, 12, 28, 6)) == (0.5, "漲潮")
    assert score.tide_level(ext, datetime(2026, 12, 28, 12)) == (None, None)


def test_missing_tide_key_skips(monkeypatch):
    monkeypatch.delenv("CWA_API_KEY", raising=False)
    monkeypatch.setattr(sources, "get_json", lambda url: pytest.fail("不應呼叫網路"))
    assert sources.fetch_tides(["O00100"]) == {}


def test_outlook_file(tmp_path):
    assert build.load_outlook(tmp_path / "none.md") is None
    p = tmp_path / "latest.md"
    p.write_text("---\nweek_start: 2026-12-28\n---\n東北季風增強，週三起浪變大。\n", encoding="utf-8")
    assert build.load_outlook(p) == {"week_start": date(2026, 12, 28), "text": "東北季風增強，週三起浪變大。"}
    p.write_text("沒有 front matter", encoding="utf-8")
    assert build.load_outlook(p) is None


def test_full_build_produces_valid_ics(tmp_path, monkeypatch):
    day0 = date(2026, 12, 28)
    monkeypatch.setattr(build, "load_spots", lambda: [dict(SPOT, lat=25.27, lon=121.64, tide_station="O00100")])
    monkeypatch.setattr(build, "load_outlook", lambda: {"week_start": day0, "text": "下週好浪。"})
    monkeypatch.setattr(sources, "fetch_tides", lambda ids: {})
    waves = fake_om(day0, ["ecmwf_wam", "dwd_gwam"], {"wave_height": 1.2, "wave_period": 10, "wave_direction": 30})
    waves[1]["dwd_gwam"]["wave_height"] = [None] * len(waves[0])  # 模式缺資料要被略過
    monkeypatch.setattr(sources, "fetch_waves", lambda lat, lon: waves)
    monkeypatch.setattr(sources, "fetch_winds", lambda lat, lon: fake_om(
        day0, ["ecmwf_ifs025", "gfs_seamless"], {"wind_speed_10m": 6, "wind_direction_10m": 200, "wind_gusts_10m": 12}))

    build.main(tmp_path / "out")
    raw = (tmp_path / "out" / "zhongjiao.ics").read_bytes()
    cal = Calendar.from_ical(raw)
    assert str(cal["X-WR-CALNAME"]) == "🌊 金山中角 衝浪預報"
    assert str(cal["X-WR-TIMEZONE"]) == "Asia/Taipei"
    assert b"REFRESH-INTERVAL;VALUE=DURATION:PT6H" in raw and b"X-PUBLISHED-TTL:PT6H" in raw
    events = cal.walk("VEVENT")
    assert len(events) == 8  # 7 天 + 展望
    first = events[0]
    assert str(first["SUMMARY"]) == "🌊 早 ★★★★★｜午 ★★★★★ 中角"
    assert str(first["UID"]) == "zhongjiao-20261228@surf-calendar"
    assert first.decoded("DTSTART") == day0
    desc = str(first["DESCRIPTION"])
    for s in ("ECMWF: 1.2m / 10.0s / 北北東 30°", "GFS: 6.0kt（陣風 12kt）/ 南南西 200°", "共識", "產生時間", "離岸風"):
        assert s in desc
    assert "DWD" not in desc and "潮汐" not in desc
    outlook_ev = events[-1]
    assert str(outlook_ev["SUMMARY"]) == "📅 下週天氣展望"
    assert outlook_ev.decoded("DTSTART") == day0 and outlook_ev.decoded("DTEND") == day0 + timedelta(days=7)
    assert str(outlook_ev["DESCRIPTION"]) == "下週好浪。"

    # 重新產生時 UID 不變（日曆會更新而非重複）
    build.main(tmp_path / "out")
    again = Calendar.from_ical((tmp_path / "out" / "zhongjiao.ics").read_bytes())
    assert [str(e["UID"]) for e in again.walk("VEVENT")] == [str(e["UID"]) for e in events]

    index = (tmp_path / "out" / "index.html").read_text(encoding="utf-8")
    assert "webcal://byc781.github.io/surf-calendar/zhongjiao.ics" in index
    assert "https://byc781.github.io/surf-calendar/zhongjiao.ics" in index
    # 手機版不能直接連 Google（會被 App 攔截），只能複製；cid 要編碼
    assert "calendar/u/0/r?cid=https%3A%2F%2Fbyc781.github.io%2Fsurf-calendar%2Fzhongjiao.ics" in index
    assert 'class="mobile-only" type="button" data-url="https://calendar.google.com/calendar/u/0/r?cid=' in index


def test_real_spots_file_is_valid():
    spots = build.load_spots()
    assert len({s["slug"] for s in spots}) == len(spots) == 6
    for s in spots:
        lo, hi = s["wave_height"]
        assert 0 < lo < hi and s["min_period"] > 0 and s.get("tide") in (None, "low", "mid", "high")
        assert all(0 <= d < 360 for d in s["swell_dir"] + s["offshore_wind"])
