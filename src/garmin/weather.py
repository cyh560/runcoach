from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from datetime import date
from typing import Any

from .config import WEATHER_DIR

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY = ("temperature_2m,apparent_temperature,relative_humidity_2m,"
          "precipitation_probability,wind_speed_10m")


_WORDS: tuple[tuple[tuple[str, ...], int, int], ...] = (
    (("清早", "清晨", "早上", "晨跑", "早晨"), 6, 8),
    (("上午",), 8, 11),
    (("中午", "正午"), 11, 13),
    (("下午",), 14, 17),
    (("傍晚", "黄昏", "日落"), 17, 19),
    (("晚上", "晚间", "夜跑", "夜里"), 19, 21),
)


def _norm(text: str) -> str:

    table = str.maketrans("０１２３４５６７８９：～－—–至到",
                          "0123456789:~---~~")
    return (text or "").translate(table)


def parse_slot(text: str | None) -> tuple[int, int, str] | None:




    raw = _norm(text or "").strip()
    if not raw:
        return None
    pm = any(k in raw for k in ("下午", "傍晚", "晚上", "晚间", "夜"))

    colon = re.findall(r"(\d{1,2})\s*[:：]\s*(\d{2})", raw)
    nums = [h for h, _ in colon][:2] if colon else re.findall(r"\d{1,2}", raw)
    hours: list[int] = []
    for n in nums[:2]:
        h = int(n)
        if h > 24:
            continue
        if h <= 12 and pm and h != 12:
            h += 12
        hours.append(h)
    if len(hours) >= 2:
        a, b = sorted(hours[:2])
    elif len(hours) == 1:
        a, b = hours[0], min(23, hours[0] + 2)
    else:
        for keys, a0, b0 in _WORDS:
            if any(k in raw for k in keys):
                return a0, b0, f"{a0}–{b0} 时"
        return None
    if b <= a:
        b = min(23, a + 1)
    return a, b, f"{a}–{b} 时"


def _get_json(url: str, params: dict[str, Any], timeout: float = 12) -> Any:
    q = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{url}?{q}", headers={"User-Agent": "garmin-brief/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _place_query(place: str) -> str:

    head = re.split(r"[·,，\s/]+", (place or "").strip())[0]
    return re.sub(r"(市|区|县|省|镇|街道)$", "", head) or head


def geocode(place: str) -> dict[str, Any] | None:
    name = _place_query(place)
    if not name:
        return None
    for extra in ({"countryCode": "CN"}, {}):
        try:
            data = _get_json(GEO_URL, {"name": name, "count": 1, "language": "zh",
                                       "format": "json", **extra})
        except Exception:
            continue
        results = data.get("results") or []
        if results:
            r = results[0]
            return {"name": r.get("name") or name, "lat": r.get("latitude"),
                    "lon": r.get("longitude"), "admin": r.get("admin1") or ""}
    return None


def _cache_path(day: date):
    return WEATHER_DIR / f"{day.isoformat()}.json"


def _read_cache(day: date) -> dict[str, Any]:
    try:
        raw = json.loads(_cache_path(day).read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def cached(place: str, day: date, slot: str | None = None) -> dict[str, Any]:

    key = f"{(place or '').strip()}|{slot or ''}"
    hit = (_read_cache(day).get("queries") or {}).get(key)
    return hit or {"ok": False, "place": place, "reason": "重渲染未取新数据"}


def _write_cache(day: date, payload: dict[str, Any]) -> None:
    try:
        WEATHER_DIR.mkdir(parents=True, exist_ok=True)
        p = _cache_path(day)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)
    except OSError:
        pass


def _avg(vals: list[Any]) -> float | None:
    nums = [v for v in vals if isinstance(v, (int, float))]
    return round(sum(nums) / len(nums), 1) if nums else None


def fetch(place: str, day: date, slot: str | None = None,
          use_cache: bool = True, verbose: bool = False) -> dict[str, Any]:

    place = (place or "").strip()
    if not place:
        return {"ok": False, "reason": "未填地点"}
    win = parse_slot(slot)
    key = f"{place}|{slot or ''}"
    cache = _read_cache(day)
    if use_cache and key in (cache.get("queries") or {}):
        return cache["queries"][key]

    out: dict[str, Any] = {"ok": False, "place": place,
                           "window": win[2] if win else "全天"}
    try:
        geo = geocode(place)
        if not geo:
            out["reason"] = "地名没解析出来"
            return out
        data = _get_json(FORECAST_URL, {
            "latitude": geo["lat"], "longitude": geo["lon"],
            "hourly": HOURLY, "timezone": "Asia/Shanghai",
            "start_date": day.isoformat(), "end_date": day.isoformat(),
        })
        hourly = data.get("hourly") or {}
        times = hourly.get("time") or []
        if not times:
            out["reason"] = "接口没返回逐小时数据"
            return out

        def pick(arr: list[Any], lo: int, hi: int) -> list[Any]:
            return [v for t, v in zip(times, arr) if lo <= int(str(t)[11:13]) < hi]

        if win:
            lo, hi = win[0], win[1]
        else:
            lo, hi = 0, 24
        temps = pick(hourly.get("temperature_2m") or [], lo, hi)
        if not temps:
            lo, hi = 0, 24
            temps = pick(hourly.get("temperature_2m") or [], lo, hi)
            out["window"] = "全天"
        precip_vals = [v for v in pick(hourly.get("precipitation_probability") or [], lo, hi)
                       if isinstance(v, (int, float))]
        out.update({
            "ok": bool(temps),
            "lat": geo["lat"], "lon": geo["lon"], "resolved": geo.get("name"),
            "hour_from": lo, "hour_to": hi,
            "temp": _avg(temps),
            "temp_min": min([v for v in temps if isinstance(v, (int, float))], default=None),
            "temp_max": max([v for v in temps if isinstance(v, (int, float))], default=None),
            "feels": _avg(pick(hourly.get("apparent_temperature") or [], lo, hi)),
            "rh": _avg(pick(hourly.get("relative_humidity_2m") or [], lo, hi)),
            "wind": _avg(pick(hourly.get("wind_speed_10m") or [], lo, hi)),
            "precip": max(precip_vals) if precip_vals else None,
            "source": "open-meteo",
        })
        if not out.get("reason"):
            out.pop("reason", None)
    except Exception as e:
        out["reason"] = f"{type(e).__name__}"
        if verbose:
            print(f"   ⚠️ 天气抓取失败（{type(e).__name__}）：{place}")
        return out

    if out.get("ok"):
        q = cache.get("queries") or {}
        q[key] = out
        cache["queries"] = q
        cache.setdefault("date", day.isoformat())
        _write_cache(day, cache)
        if verbose:
            print(f"   天气 {place} {out['window']}：{out.get('temp')}°C"
                  f"（体感 {out.get('feels')}），湿度 {out.get('rh')}%，"
                  f"风 {out.get('wind')} km/h，降水 {out.get('precip')}%")
    return out


def describe(wx: dict[str, Any] | None) -> str:

    wx = wx or {}
    place = wx.get("place") or ""
    if not wx.get("ok"):
        why = wx.get("reason") or "未取到"
        return (f"{place or '未填地点'}（天气接口未取到：{why}；"
                f"请按该地今日与训练时段自行判断，雨则改跑步机或挪到雨停）")
    bits = [f"{place} {wx.get('window')}"]
    t = wx.get("temp")
    if t is not None:
        seg = f"{t}°C"
        if wx.get("temp_min") is not None and wx.get("temp_max") is not None \
                and wx["temp_min"] != wx["temp_max"]:
            seg += f"（{wx['temp_min']}~{wx['temp_max']}）"
        bits.append(seg)
    if wx.get("feels") is not None:
        bits.append(f"体感 {wx['feels']}°C")
    if wx.get("rh") is not None:
        bits.append(f"湿度 {float(wx['rh']):.0f}%")
    if wx.get("wind") is not None:
        bits.append(f"风 {float(wx['wind']):.0f} km/h")
    if wx.get("precip") is not None:
        bits.append(f"降水概率 {wx['precip']}%")
    return "，".join(bits)
