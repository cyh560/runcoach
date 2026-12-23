from __future__ import annotations


W = "/wellness-service/wellness/"
M = "/metrics-service/metrics/"
B = "/biometric-service/biometric/"
ACT = "/activity-service/activity/{id}"
GEAR = "/gear-service/gear/filterGear"
DAILY = {
    "health": [
        ("summary", "/usersummary-service/usersummary/daily/{user}", {"calendarDate": "{day}"}),
        ("sleep", W+"dailySleepData/{user}", {"date": "{day}", "nonSleepBufferMinutes": "60"}),
        ("naps", "/sleep-service/sleep/naps/{day}", {"includeOverlaps": "true"}),
        ("heart_rate", W+"dailyHeartRate/{user}", {"date": "{day}"}),
        ("hrv", "/hrv-service/hrv/{day}", {}),
        ("steps", W+"dailySummaryChart/{user}", {"date": "{day}"}),
        ("floors", W+"floorsChartData/daily/{day}", {}),
        ("stress", W+"dailyStress/{day}", {}),
        ("body_battery", W+"bodyBattery/reports/daily", {"startDate": "{day}", "endDate": "{day}"}),
        ("battery_events", W+"bodyBattery/events/{day}", {}),
        ("respiration", W+"daily/respiration/{day}", {}),
        ("spo2", W+"daily/spo2/{day}", {}),
        ("intensity_minutes", W+"daily/im/{day}", {}),
        ("events", W+"dailyEvents", {"calendarDate": "{day}"}),
        ("hydration", "/usersummary-service/usersummary/hydration/daily/{day}", {}),
        ("health_status", "/healthstatus-service/healthstatus/summary/{day}", {}),
        ("lifestyle", "/lifestylelogging-service/dailyLog/{day}", {}),
    ],
    "training": [
        ("status", M+"trainingstatus/aggregated/{day}", {}),
        ("daily_status", M+"trainingstatus/daily/{day}", {}),
        ("readiness", M+"trainingreadiness/{day}", {}),
        ("load_balance", M+"trainingloadbalance/latest/{day}", {}),
        ("vo2max", M+"maxmet/daily/{day}/{day}", {}),
        ("endurance", M+"endurancescore", {"calendarDate": "{day}"}),
        ("hill", M+"hillscore", {"calendarDate": "{day}"}),
        ("fitness_age", "/fitnessage-service/fitnessage/{day}", {}),
    ],
}
RANGE = {
    "health": [
        ("snapshots", "/wellnessactivity-service/activity/summary/range/{start}/{end}", {}),
        ("resting_heart_rate", "/userstats-service/wellness/daily/{user}",
         {"fromDate": "{start}", "untilDate": "{end}", "metricId": "60"}),
    ],
    "body": [
        ("weight", "/weight-service/weight/range/{start}/{end}", {"includeAll": "true"}),
        ("composition", "/weight-service/weight/dateRange", {"startDate": "{start}", "endDate": "{end}"}),
        ("blood_pressure", "/bloodpressure-service/bloodpressure/range/{start}/{end}", {"includeAll": "true"}),
    ],
    "training": [
        ("race_predictions", M+"racepredictions/daily/{user}",
         {"fromCalendarDate": "{start}", "toCalendarDate": "{end}"}),
        ("running_tolerance", M+"runningtolerance/stats",
         {"startDate": "{start}", "endDate": "{end}", "aggregation": "daily"}),
        ("threshold_speed", "/biometric-service/stats/lactateThresholdSpeed/range/{start}/{end}",
         {"sport": "RUNNING", "aggregation": "daily", "aggregationStrategy": "LATEST"}),
        ("threshold_hr", "/biometric-service/stats/lactateThresholdHeartRate/range/{start}/{end}",
         {"sport": "RUNNING", "aggregation": "daily", "aggregationStrategy": "LATEST"}),
        ("cycling_power", "/biometric-service/stats/functionalThresholdPower/range/{start}/{end}",
         {"sport": "CYCLING", "aggregation": "daily", "aggregationStrategy": "LATEST"}),
    ],
    "workouts": [
        ("schedule", "/workout-service/schedule/workoutScheduleByPeriod", {"startDate": "{start}", "endDate": "{end}"}),
        ("calendar_events", "/calendar-service/events", {"startDate": "{start}", "endDate": "{end}"}),
    ],
}
SNAPSHOT = {
    "account": [
        ("settings", "/userprofile-service/userprofile/user-settings", {}),
        ("devices", "/device-service/deviceregistration/devices", {}),
        ("records", "/personalrecord-service/personalrecord/prs/{user}", {"includeHistory": "true"}),
        ("record_types", "/personalrecord-service/personalrecordtype/prtypes/{user}", {}),
        ("badges", "/badge-service/badge/earned", {}),
        ("heart_rate_zones", "/biometric-service/heartRateZones", {}),
        ("power_zones", "/biometric-service/powerZones/sports/all", {}),
        ("lactate_threshold", B+"latestLactateThreshold", {}),
        ("cycling_ftp", B+"latestFunctionalThresholdPower/CYCLING", {}),
        ("predictions_latest", M+"racepredictions/latest/{user}", {}),
    ],
    "workouts": [
        ("courses", "/course-service/course/owner/{user}", {}),
        ("active_plans", "/trainingplan-service/trainingplan/active-plans", {"startDate": "{end}"}),
    ],
}
DETAILS = [
    ("summary", ACT, {}),
    ("details", ACT+"/details", {"maxChartSize": "100000", "maxPolylineSize": "100000"}),
    ("splits", ACT+"/splits", {}),
    ("typed_splits", ACT+"/typedsplits", {}),
    ("split_summaries", ACT+"/split_summaries", {}),
    ("weather", ACT+"/weather", {}),
    ("heart_rate_zones", ACT+"/hrTimeInZones", {}),
    ("power_zones", ACT+"/powerTimeInZones", {}),
    ("gear", GEAR, {"activityId": "{id}"}),
    ("exercise_sets", ACT+"/exerciseSets", {}),
]
PAGES = {
    "activities": ("/activitylist-service/activities/search/activities", "activityId"),
    "favorites": ("/activitylist-service/activities/favorite", "activityId"),
    "workouts": ("/workout-service/workouts", "workoutId"),
}
FORMATS = ("original", "gpx", "tcx", "kml", "csv")
GROUPS = {
    "health": "每日汇总、睡眠与小睡、心率与静息心率、HRV、步数、楼层、压力、身体电量与事件、呼吸、血氧、强度分钟、全天事件、饮水、健康状态与快照、生活习惯",
    "body": "称重、体成分、血压",
    "training": "训练状态、准备度、负荷平衡、最大摄氧量、耐力、爬坡、体能年龄、比赛预测、跑步耐受度、历史阈值与骑行功率",
    "account": "当前设置、设备、个人纪录与历史、徽章、心率和功率区间、乳酸阈、骑行 FTP、最新预测、装备与统计、收藏",
    "workouts": "日程与赛事、在用计划、路线、训练库与训练步骤",
    "activities": "日期内所有运动类型的活动列表",
    "details": "活动概要、采样与轨迹、分圈与分类分段、天气、心率和功率区间、装备、力量组次（含活动列表）",
}
