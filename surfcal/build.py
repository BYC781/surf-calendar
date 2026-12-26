"""產生每個浪點的 .ics 與首頁。用法：uv run python -m surfcal.build [輸出資料夾]"""
import html
import sys
import tomllib
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from icalendar import Calendar, Event

from . import score, sources

ROOT = Path(__file__).resolve().parent.parent
BASE_URL = "https://byc781.github.io/surf-calendar/"
WINDOWS = {"早": (6, 10), "午": (14, 17)}  # 含頭尾的整點


def load_spots(path=ROOT / "spots.toml"):
    return tomllib.loads(Path(path).read_text(encoding="utf-8"))["spot"]


def load_outlook(path=ROOT / "outlook" / "latest.md"):
    """格式：開頭 front matter 含 week_start: YYYY-MM-DD，之後是內文。檔案不存在或格式錯誤回傳 None。"""
    path = Path(path)
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8").lstrip("\ufeff")
    try:
        _, head, body = text.split("---", 2)
        meta = dict(line.split(":", 1) for line in head.strip().splitlines() if ":" in line)
        week_start = date.fromisoformat(meta["week_start"].strip())
    except (ValueError, KeyError) as e:
        print(f"展望：{path.name} 格式錯誤（{e}），略過", file=sys.stderr)
        return None
    return {"week_start": week_start, "text": body.strip()}


def _mean(xs):
    return round(sum(xs) / len(xs), 1) if xs else None


def _window(times, series, keys, day, h0, h1):
    """回傳該時段每個變數的非空值列表；主變數沒資料回傳 None。"""
    idx = [i for i, t in enumerate(times) if t[:10] == day and h0 <= int(t[11:13]) <= h1]
    vals = [[series[k][i] for i in idx if series[k][i] is not None] for k in keys]
    return vals if vals[0] and vals[1] else None


def _wave(times, s, day, h0, h1):  # → (高 m, 週期 s, 方向)
    v = _window(times, s, ("wave_height", "wave_direction", "wave_period"), day, h0, h1)
    return v and (_mean(v[0]), _mean(v[2]), score.circ_mean(v[1]))


def _wind(times, s, day, h0, h1):  # → (風速 kt, 方向, 最大陣風)
    v = _window(times, s, ("wind_speed_10m", "wind_direction_10m", "wind_gusts_10m"), day, h0, h1)
    return v and (_mean(v[0]), score.circ_mean(v[1]), max(v[2]) if v[2] else None)


def forecast_spot(spot, waves, winds, tides):
    """waves/winds 為 sources.open_meteo 的回傳值；tides 為該站的極值列表（可為空）。"""
    (wt, wave_models), (vt, wind_models) = waves, winds
    days = sorted({t[:10] for t in wt})
    out = []
    for day in days:
        d = date.fromisoformat(day)
        windows = {}
        for name, (h0, h1) in WINDOWS.items():
            wv = {m: v for m, s in wave_models.items() if (v := _wave(wt, s, day, h0, h1))}
            wd = {m: v for m, s in wind_models.items() if (v := _wind(vt, s, day, h0, h1))}
            c = score.consensus(wv, wd) if wv else None
            mid = datetime.combine(d, datetime.min.time()) + timedelta(hours=(h0 + h1) / 2)
            level, trend = score.tide_level(tides, mid) if tides else (None, None)
            st = score.stars(spot, c["h"], c["p"], c["wave_dir"], c["kt"], c["wind_dir"], level) if c else None
            windows[name] = {"stars": st, "waves": wv, "winds": wd, "consensus": c, "tide": (level, trend)}
        extremes = [e for e in tides if e[0].date() == d]
        out.append({"date": d, "windows": windows, "tide_extremes": extremes})
    return out


def star_str(n):
    return "－－" if n is None else "★" * n + "☆" * (5 - n)


def _dir(deg):
    return "—" if deg is None else f"{score.dir_name(deg)} {deg}°"


def _num(x, unit):
    return "—" if x is None else f"{x}{unit}"


def describe(spot, day, generated):
    lines = []
    for name, (h0, h1) in WINDOWS.items():
        w = day["windows"][name]
        lines.append(f"【{name} {h0:02d}–{h1:02d}】{star_str(w['stars'])}")
        c = w["consensus"]
        if not c:
            lines += ["無模式資料", ""]
            continue
        kind = score.WIND_KIND[score.wind_kind(c["wind_dir"], spot["offshore_wind"])] if c["wind_dir"] is not None else ""
        lines.append(f"共識（中位數）：浪 {_num(c['h'], 'm')} / {_num(c['p'], 's')} / {_dir(c['wave_dir'])}｜"
                     f"風 {_num(c['kt'], 'kt')} / {_dir(c['wind_dir'])} {kind}")
        level, trend = w["tide"]
        if level is not None:
            lines.append(f"潮汐：{trend}，潮位 {round(level * 100)}%（0%=乾潮 100%=滿潮）")
        lines.append("浪（各模式）：")
        lines += [f"  {sources.WAVE_MODELS[m]}: {_num(h, 'm')} / {_num(p, 's')} / {_dir(dr)}"
                  for m, (h, p, dr) in w["waves"].items()]
        lines.append("風（各模式）：")
        lines += [f"  {sources.WIND_MODELS[m]}: {_num(kt, 'kt')}（陣風 {_num(g, 'kt')}）/ {_dir(dr)}"
                  for m, (kt, dr, g) in w["winds"].items()]
        lines.append("")
    if day["tide_extremes"]:
        lines.append("潮汐預報：" + "、".join(
            f"{k} {t:%H:%M}" + (f"（{cm:+}cm）" if isinstance(cm, (int, float)) else "") for t, k, cm in day["tide_extremes"]))
    lines.append(f"產生時間：{generated:%Y-%m-%d %H:%M}（台北）")
    lines.append("資料：Open-Meteo 多模式預報" + ("、中央氣象署潮汐預報" if day["tide_extremes"] else "") + "。星等為規則計算，僅供參考。")
    return "\n".join(lines)


def build_calendar(spot, days, outlook, generated):
    cal = Calendar()
    cal.add("prodid", "-//surf-calendar//Taiwan Surf//ZH-TW")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", "PUBLISH")
    cal.add("x-wr-calname", f"🌊 {spot['name']} 衝浪預報")
    cal.add("x-wr-caldesc", f"{spot['name']} 每日早（06–10）午（14–17）衝浪星等，Open-Meteo 多模式共識")
    cal.add("x-wr-timezone", "Asia/Taipei")
    cal.add("refresh-interval", timedelta(hours=6), parameters={"VALUE": "DURATION"})
    cal.add("x-published-ttl", "PT6H")
    stamp = generated.astimezone(timezone.utc)
    for day in days:
        w = day["windows"]
        ev = Event()
        ev.add("uid", f"{spot['slug']}-{day['date']:%Y%m%d}@surf-calendar")
        ev.add("dtstamp", stamp)
        ev.add("dtstart", day["date"])
        ev.add("dtend", day["date"] + timedelta(days=1))
        ev.add("summary", f"🌊 早 {star_str(w['早']['stars'])}｜午 {star_str(w['午']['stars'])} {spot['short']}")
        ev.add("description", describe(spot, day, generated))
        ev.add("transp", "TRANSPARENT")
        cal.add_component(ev)
    if outlook:
        ev = Event()
        ev.add("uid", f"outlook-{spot['slug']}-{outlook['week_start']:%Y%m%d}@surf-calendar")
        ev.add("dtstamp", stamp)
        ev.add("dtstart", outlook["week_start"])
        ev.add("dtend", outlook["week_start"] + timedelta(days=7))
        ev.add("summary", "📅 下週天氣展望")
        ev.add("description", outlook["text"])
        ev.add("transp", "TRANSPARENT")
        cal.add_component(ev)
    return cal.to_ical()


def build_index(spots, base=BASE_URL):
    rows = []
    for s in spots:
        https = f"{base}{s['slug']}.ics"
        webcal = "webcal://" + https.split("://", 1)[1]
        # 手機上 calendar.google.com 的連結會被 Google 日曆 App 攔截，而 App 不支援訂閱網址又會把人彈回瀏覽器；
        # 所以手機改成「複製網址」，讓使用者自己貼到瀏覽器網址列（手動輸入的網址不會被 App 攔截）。
        google = "https://calendar.google.com/calendar/u/0/r?cid=" + urllib.parse.quote(https, safe="")
        rows.append(f"""<li><strong>{html.escape(s['name'])}</strong><br>
  <a class="desktop-only" href="{google}">加到 Google 日曆</a>
  <button class="mobile-only" type="button" data-url="{google}">📋 複製 Google 訂閱網址</button>
  <a class="ios-only" href="{webcal}">📅 用 iPhone 日曆訂閱</a>
  <a class="desktop-only" href="{webcal}">訂閱（Apple / Outlook）</a>
  · <a href="{https}">https 連結</a></li>""")
    return f"""<!doctype html>
<html lang="zh-Hant-TW"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>台灣衝浪日曆</title>
<style>body{{font-family:system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;line-height:1.7}}li{{margin:.8rem 0}}
button{{font:inherit;padding:.3rem .7rem;margin:.2rem 0}}
.mobile-only,.ios-only,.android-only{{display:none}}
body.ios .mobile-only,body.android .mobile-only,body.ios .ios-only,body.android .android-only{{display:revert}}
body.ios .desktop-only,body.android .desktop-only{{display:none}}</style>
</head><body>
<script>
const ua = navigator.userAgent;
const ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
document.body.className = ios ? "ios" : /Android/.test(ua) ? "android" : "desktop";
</script>
<h1>🌊 台灣衝浪日曆</h1>
<p>每個浪點一個可訂閱的日曆。每天一個全天事件，標題顯示早（06–10）與午（14–17）的 1–5 星評分，內容列出各家預報模式的浪高、週期、浪向、風速與風向，以及共識值與潮汐。資料每天約 04:30 與 16:30 更新。</p>
<p class="mobile-only"><strong>手機請先看下方「如何訂閱」。</strong>Google 日曆 App 不能用網址訂閱，直接點 Google 連結會在 App 和瀏覽器之間跳來跳去，所以這裡改成複製網址。</p>
<h2>浪點</h2>
<ul>
{chr(10).join(rows)}
</ul>
<h2>如何訂閱</h2>
<h3>Google 日曆（電腦）</h3>
<p>點「加到 Google 日曆」，在跳出的視窗按「新增」。或在 Google 日曆左側「其他日曆」旁按「＋」→「透過網址新增」，貼上 https 連結。</p>
<h3>Google 日曆（Android 手機）</h3>
<ol>
<li>按浪點下方的「📋 複製 Google 訂閱網址」。</li>
<li>打開 Chrome，按右上角「⋮」，勾選「電腦版網站」。</li>
<li>點網址列，<strong>貼上</strong>剛剛複製的網址後前往（用貼上的不會被 Google 日曆 App 攔截）。</li>
<li>登入 Google 帳號，出現「要新增這個日曆嗎？」時按「新增」。</li>
<li>回到 Google 日曆 App：左上角「☰」→「設定」→ 點新加入的日曆 → 打開「同步處理」，日曆才會出現在 App 裡。</li>
</ol>
<h3>iPhone</h3>
<p><strong>最簡單：</strong>按「📅 用 iPhone 日曆訂閱」→「訂閱」→「完成」，就會出現在 iPhone 內建「日曆」App。注意：這種訂閱只存在 iPhone / iCloud，不會同步到 Google 日曆。</p>
<p><strong>要放進 Google 日曆：</strong>按「📋 複製 Google 訂閱網址」→ 在 Safari 網址列貼上前往 → 按網址列左邊的「大小」圖示選「要求電腦版網站」→ 登入後按「新增」。之後在 iPhone 的「設定」→「日曆」→「帳號」加入 Google 帳號並開啟「行事曆」，就能在內建日曆 App 看到。</p>
<p><strong>注意：</strong>Google 對訂閱日曆的更新頻率由 Google 決定，通常每 12–24 小時才更新一次，所以看到的可能不是最新預報。想看較新的預報，用 iPhone 內建日曆訂閱更新較快。</p>
<h3>Mac</h3>
<p>點「訂閱（Apple / Outlook）」，或在日曆 App 選「檔案」→「新增行事曆訂閱」貼上 https 連結，並把自動重新整理設為每小時。</p>
<h2>說明</h2>
<p>星等是依浪高、週期、浪向、風向風速（離岸 / 側風 / 向岸）與潮汐的固定規則計算的多模式共識（中位數），不是 AI，僅供參考，下水前請自行確認現場狀況。海浪與風資料來自 <a href="https://open-meteo.com/">Open-Meteo</a>，潮汐來自中央氣象署開放資料。</p>
<script>
document.querySelectorAll("button[data-url]").forEach(b => b.onclick = async () => {{
  try {{ await navigator.clipboard.writeText(b.dataset.url); b.textContent = "✓ 已複製，請到瀏覽器網址列貼上"; }}
  catch (e) {{ prompt("請長按複製這個網址：", b.dataset.url); }}
}});
</script>
</body></html>
"""


def main(out="public"):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    spots = load_spots()
    outlook = load_outlook()
    tides = sources.fetch_tides([s.get("tide_station") for s in spots])
    generated = datetime.now(sources.TPE)
    for s in spots:
        waves, winds = sources.fetch_waves(s["lat"], s["lon"]), sources.fetch_winds(s["lat"], s["lon"])
        if not waves[1] or not winds[1]:
            raise SystemExit(f"{s['name']}：沒有任何模式回傳資料")
        print(f"{s['name']}：浪 {','.join(waves[1])}｜風 {','.join(winds[1])}")
        days = forecast_spot(s, waves, winds, tides.get(s.get("tide_station"), []))
        (out / f"{s['slug']}.ics").write_bytes(build_calendar(s, days, outlook, generated))
    (out / "index.html").write_text(build_index(spots), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
