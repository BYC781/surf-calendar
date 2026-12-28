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
    assert desc.splitlines()[:-1] == [  # 德國模式資料全空要顯示「—」；沒潮汐就不寫潮汐
        "早 ★★★★★ 浪 1.2m 10秒 北北東｜風 3.1m/s 南南西 離岸",
        "午 ★★★★★ 浪 1.2m 10秒 北北東｜風 3.1m/s 南南西 離岸",
        "",
        "各家浪高（早／午）",
        "ECMWF 1.2／1.2 · 法國 —／— · 德國 —／— · GFS —／—",
        "各家風速（早／午，m/s）",
        "ECMWF 3.1南／3.1南 · GFS 3.1南／3.1南 · ICON —／— · JMA —／—",
        "模式意見：浪一致、風一致",
        "",
    ]
    assert desc.splitlines()[-1].startswith("更新 ")
    outlook_ev = events[-1]
    assert str(outlook_ev["SUMMARY"]) == "Week 53 天氣展望"
    assert outlook_ev.decoded("DTSTART") == day0 and outlook_ev.decoded("DTEND") == day0 + timedelta(days=7)
    assert str(outlook_ev["DESCRIPTION"]) == "下週好浪。"

    # 重新產生時 UID 不變（日曆會更新而非重複）
    build.main(tmp_path / "out")
    again = Calendar.from_ical((tmp_path / "out" / "zhongjiao.ics").read_bytes())
    assert [str(e["UID"]) for e in again.walk("VEVENT")] == [str(e["UID"]) for e in events]

    index = (tmp_path / "out" / "index.html").read_text(encoding="utf-8")
    assert "webcal://byc781.github.io/surf-calendar/zhongjiao.ics" in index
    assert "https://byc781.github.io/surf-calendar/zhongjiao.ics" in index


def test_real_spots_file_is_valid():
    spots = build.load_spots()
    assert len({s["slug"] for s in spots}) == len(spots) == 6
    for s in spots:
        lo, hi = s["wave_height"]
        assert 0 < lo < hi and s["min_period"] > 0 and s.get("tide") in (None, "low", "mid", "high")
        assert all(0 <= d < 360 for d in s["swell_dir"] + s["offshore_wind"])


def test_describe_matches_approved_format():
    """業主核定的描述範例。"""
    def win(stars, c, waves, winds, tide):
        return {"stars": stars, "consensus": c, "waves": waves, "winds": winds, "tide": tide}
    day = {"date": date(2026, 12, 27), "tide_extremes": [(datetime(2026, 12, 27, h, m), k, 0) for h, m, k in
                                                     [(5, 12, "乾潮"), (11, 30, "滿潮"), (17, 40, "乾潮"), (23, 55, "滿潮")]], "windows": {
        "早": win(4, {"h": 0.9, "p": 8.4, "wave_dir": 61, "kt": 3.0, "wind_dir": 225, "gust": 5},
                  {"ecmwf_wam": (1.2, 8, 60), "meteofrance_wave": (1.0, 8, 60), "dwd_gwam": (0.8, 8, 60), "ncep_gfswave016": (0.7, 8, 60)},
                  {"ecmwf_ifs025": (4, 270, 6), "gfs_seamless": (1, 180, 2), "icon_seamless": (3, 225, 5), "jma_seamless": (7, 90, None),
                   "gem_seamless": (30, 0, 40)},  # 沒列出的模式不影響模式意見
                  (0.5, "漲潮")),
        "午": win(3, {"h": 0.8, "p": 7.8, "wave_dir": 75, "kt": 3.9, "wind_dir": 123, "gust": 6},
                  {"ecmwf_wam": (1.0, 8, 60), "meteofrance_wave": (0.8, 8, 60), "dwd_gwam": (0.7, 8, 60), "ncep_gfswave016": (0.6, 8, 60)},
                  {"ecmwf_ifs025": (2, 90, 3), "gfs_seamless": (3, 135, 4), "icon_seamless": (3, 135, 4), "jma_seamless": (8, 135, None)},
                  (0.05, "退潮")),
    }}
    spot = dict(SPOT, offshore_wind=[240, 330])
    assert build.describe(spot, day, datetime(2026, 12, 27, 4, 30)) == "\n".join([
        "早 ★★★★☆ 浪 0.9m 8秒 東北東｜風 1.5m/s 西南 側風｜漲潮",
        "午 ★★★☆☆ 浪 0.8m 8秒 東北東｜風 2.0m/s 東南東 向岸｜乾潮",
        "潮汐 乾 05:12 · 滿 11:30 · 乾 17:40 · 滿 23:55",
        "",
        "各家浪高（早／午）",
        "ECMWF 1.2／1.0 · 法國 1.0／0.8 · 德國 0.8／0.7 · GFS 0.7／0.6",
        "各家風速（早／午，m/s）",
        "ECMWF 2.1西／1.0東 · GFS 0.5南／1.5東南 · ICON 1.5西南／1.5東南 · JMA 3.6東／4.1東南",
        "模式意見：浪一致、風分歧",
        "",
        "更新 12/27 04:30",
    ])
