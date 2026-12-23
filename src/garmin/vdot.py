from math import exp, isfinite, sqrt

from .metrics import fmt_pace, num, parse_time_str


DISTANCES = {"1500": 1500, "5000": 5000, "10000": 10000,
             "half": 21097.5, "full": 42195}


def _race_vdot(metres, seconds):
    if not seconds or seconds <= 0:
        return None
    minutes = seconds / 60
    velocity = metres / minutes
    oxygen = -4.6 + 0.182258 * velocity + 0.000104 * velocity**2
    fraction = 0.8 + 0.1894393 * exp(-0.012778 * minutes) + 0.2989558 * exp(-0.1932605 * minutes)
    vdot = oxygen / fraction
    return vdot if 15 <= vdot <= 100 else None


def _pace(fitness, fraction):
    oxygen = fitness * fraction + 4.6
    velocity = 2 * oxygen / (0.182258 + sqrt(0.182258**2 + 0.000416 * oxygen))
    return fmt_pace(60000 / velocity)


def pace_reference(pbs, season_bests, garmin_vo2max):

    recent, personal = [], []
    for key, metres in DISTANCES.items():
        best = (season_bests.get("items") or {}).get(key) or {}
        if best.get("valid") and not best.get("front_km"):
            seconds = num(best.get("time_sec")) or parse_time_str(best.get("time"))
            if (value := _race_vdot(metres, seconds)) is not None:
                recent.append((value, key, best.get("time") or ""))
        pb = pbs.get(key)
        if (value := _race_vdot(metres, parse_time_str(pb))) is not None:
            personal.append((value, key, pb))
    watch = num(garmin_vo2max)
    watch = watch if watch and isfinite(watch) and 15 <= watch <= 100 else None
    if recent or personal:
        fitness, key, result = max(recent or personal)
        basis = f"{'近期完整 SB' if recent else 'PB（暂定）'} {DISTANCES[key]:g} 米 {result}，VDOT {fitness:.1f}"
    elif watch:
        fitness, basis = watch, "仅按 Garmin VO₂max 暂估"
    else:
        return "Daniels 配速参考：缺少有效成绩和 Garmin VO₂max，按近期同条件实跑校准。"
    zones = [f"E {_pace(fitness, 0.74)}–{_pace(fitness, 0.65)}"]
    zones.extend(f"{label} {_pace(fitness, fraction)}"
                 for label, fraction in (("M", 0.80), ("T", 0.86), ("I", 0.98), ("R", 1.08)))
    context = [basis]
    if recent and personal:
        context.append(f"PB 对照 VDOT {max(personal)[0]:.1f}")
    if watch:
        context.append(f"Garmin VO₂max {watch:g}，与成绩交叉核对")
    return "Daniels 配速估算（分:秒/km）：" + "｜".join(zones) + "。依据：" + "；".join(context) + "。"
