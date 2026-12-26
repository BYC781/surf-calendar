"""評分：純規則。門檻全部來自 spots.toml。"""
import math
from statistics import median

DIRS = "北 北北東 東北 東北東 東 東南東 東南 南南東 南 南南西 西南 西南西 西 西北西 西北 北北西".split()
DIRS8 = "北 東北 東 東南 南 西南 西 西北".split()
WIND_KIND = {"offshore": "離岸", "cross": "側風", "onshore": "向岸"}


def dir_name(deg):
    return DIRS[round(deg / 22.5) % 16]


def dir8(deg):
    return DIRS8[round(deg / 45) % 8]


def angdiff(a, b):
    d = abs(a - b) % 360
    return min(d, 360 - d)


def in_range(deg, rng):
    a, b = rng
    deg %= 360
    return a <= deg <= b if a <= b else deg >= a or deg <= b


def circ_mean(degs):
    degs = [d for d in degs if d is not None]
    if not degs:
        return None
    s = sum(math.sin(math.radians(d)) for d in degs)
    c = sum(math.cos(math.radians(d)) for d in degs)
    return round(math.degrees(math.atan2(s, c))) % 360


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(median(xs), 1) if xs else None


def wind_kind(deg, offshore):
    if in_range(deg, offshore):
        return "offshore"
    if in_range(deg, [(offshore[0] + 180) % 360, (offshore[1] + 180) % 360]):
        return "onshore"
    return "cross"


def wind_factor(kt, deg, offshore):
    if kt is None or deg is None:
        return 0.7
    if kt < 5:
        return 1.0
    kind = wind_kind(deg, offshore)
    steps = {  # (風速上限 kt, 係數)
        "offshore": [(15, 1.0), (22, 0.7)],
        "cross": [(8, 0.8), (14, 0.5)],
        "onshore": [(6, 0.6), (12, 0.3)],
    }[kind]
    for limit, f in steps:
        if kt <= limit:
            return f
    return {"offshore": 0.4, "cross": 0.2, "onshore": 0.1}[kind]


def tide_factor(level, pref):
    if level is None or not pref:
        return 1.0
    ok = {"low": level <= 0.4, "mid": 0.25 <= level <= 0.75, "high": level >= 0.6}[pref]
    return 1.0 if ok else 0.7


def stars(spot, h, period, wave_dir, wind_kt, wind_dir, tide_level=None):
    """回傳 1–5 星；沒有浪資料回傳 None。"""
    if h is None:
        return None
    lo, hi = spot["wave_height"]
    if h < lo:
        return 1
    # 剛到最小浪高算一半，高出 0.5m 才算滿分；超過最大浪高逐步扣到 0
    hs = min(1.0, 0.5 + (h - lo)) if h <= hi else max(0.0, 1 - (h - hi) / (hi * 0.5))
    mp = spot["min_period"]
    ps = 0.4 if period is None or period < mp else min(1.0, 0.7 + 0.3 * (period - mp) / 4)
    if wave_dir is None or in_range(wave_dir, spot["swell_dir"]):
        ds = 1.0
    else:
        edge = min(angdiff(wave_dir, spot["swell_dir"][0]), angdiff(wave_dir, spot["swell_dir"][1]))
        ds = 0.6 if edge <= 30 else 0.3
    q = hs * ps * ds * wind_factor(wind_kt, wind_dir, spot["offshore_wind"]) * tide_factor(tide_level, spot.get("tide"))
    return max(1, min(5, 1 + round(4 * q)))


def consensus(waves, winds):
    """waves: {model: (h, p, dir)}, winds: {model: (kt, dir, gust)} → 中位數（方向取圓平均）。"""
    w, v = list(waves.values()), list(winds.values())
    return {
        "h": med([x[0] for x in w]),
        "p": med([x[1] for x in w]),
        "wave_dir": circ_mean([x[2] for x in w]),
        "kt": med([x[0] for x in v]),
        "wind_dir": circ_mean([x[1] for x in v]),
        "gust": med([x[2] for x in v]),
    }


def tide_level(extremes, t):
    """extremes: 依時間排序的 [(datetime, '滿潮'|'乾潮', cm)]；回傳 (0=乾潮…1=滿潮, '漲潮'|'退潮') 或 (None, None)。"""
    for (t0, k0, _), (t1, k1, _) in zip(extremes, extremes[1:]):
        if t0 <= t <= t1 and k0 != k1:
            frac = (t - t0) / (t1 - t0)
            rise = (1 - math.cos(math.pi * frac)) / 2
            return (round(rise, 2), "漲潮") if k0 == "乾潮" else (round(1 - rise, 2), "退潮")
    return None, None
