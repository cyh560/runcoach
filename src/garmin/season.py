from datetime import timedelta


def lookup(target, profile):
    return None


def guidance(s):
    s = s or {}
    return (f"近期少跑原因 {s.get('low_reason') or '未填'}，未来七天时间 {s.get('week_access') or '未填'}，当前恢复 {s.get('recovery_now') or '未填'}。"
            "区分时间限制与身体限制。无时间不补课，疲劳或伤病未愈取消重课，低跑量不代表恢复。按近期同段长实跑和组间恢复校准速度。")


def apply(text, name, day, profile, metrics=None, subjective=None):
    if name.startswith(("01_", "04_", "05_")):
        return text + "\n" + guidance(subjective)
    return text


def budget(start, profile, metrics, subjective):
    s = subjective or {}
    access = s.get("week_access")
    blocked = access == "无时间或场地"
    protect = s.get("recovery_now") in ("仍疲劳","伤病未愈")
    busy = access == "科研或出行忙"
    if not (blocked or protect or busy):
        return None
    from .metrics import num
    cap = num((profile.get("constraints") or {}).get("target_weekly_km"))
    return dict(blocked=[str(start+timedelta(days=i)) for i in range(7)] if blocked else [],
                busy=busy,ready=False,cap=0 if blocked else cap,calendar="",details=guidance(s),
                protect=protect,acute=s.get("energy") in (1,2) or s.get("joint_pain")=="有")


def weekly_text(text, start, profile, metrics, subjective):
    return text.split("## 排课与核算")[0]+"\n按实际时间和恢复缩减，不强求里程或跑步天数。"+guidance(subjective)
