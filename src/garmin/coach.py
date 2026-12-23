from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests

from .config import LEGACY_ENV


PROVIDERS = {
    "deepseek": ("DEEPSEEK", "https://api.deepseek.com", "deepseek-flash"),
    "step": ("STEPFUN", "https://co.air-outer.com/v1", "step-5"),
}
PROVIDERS.update(
    {
        "pro": ("DEEPSEEK", "https://api.deepseek.com", "deepseek-v4-pro"),
        "openai": ("OPENAI", "https://api.openai.com/v1", "gpt-5"),
        "mini": ("OPENAI", "https://api.openai.com/v1", "gpt-5-mini"),
        "claude": ("ANTHROPIC", "https://api.anthropic.com/v1", "claude-sonnet-4-6"),
        "gemini": (
            "GEMINI",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-2.5-flash",
        ),
        "qwen": (
            "QWEN",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen-plus",
        ),
        "kimi": ("MOONSHOT", "https://api.moonshot.cn/v1", "kimi-k2.5"),
        "glm": ("ZHIPU", "https://open.bigmodel.cn/api/paas/v4", "glm-5"),
        "doubao": ("ARK", "https://ark.cn-beijing.volces.com/api/v3", ""),
        "grok": ("XAI", "https://api.x.ai/v1", "grok-4"),
        "mistral": ("MISTRAL", "https://api.mistral.ai/v1", "mistral-large-latest"),
        "custom": ("CUSTOM", "", ""),
    }
)
NAMES = dict(
    zip(
        PROVIDERS,
        [
            "DeepSeek Flash",
            "Step-5",
            "DeepSeek Pro",
            "GPT-5",
            "GPT-5 mini",
            "Claude Sonnet",
            "Gemini Flash",
            "通义千问",
            "Kimi",
            "智谱 GLM",
            "豆包",
            "Grok",
            "Mistral",
            "自定义兼容接口",
        ],
    )
)


def env_path():
    path = Path(os.getenv("GARMIN_LLM_ENV") or LEGACY_ENV)
    return path / ".env" if path.is_dir() else path


TASKS = {
    "01_daily_plan.md": "今日计划",
    "02_post_run_summary.md": "跑后总结",
    "03_cycle_analysis.md": "周期分析",
    "04_tomorrow_plan.md": "明日计划",
    "05_weekly_plan.md": "周计划",
}


def configuration(provider):
    prefix, default_url, model = PROVIDERS[provider]
    settings = {}
    if env_path().is_file():
        for line in env_path().read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.strip().removeprefix("export ").partition("=")
            if name.strip().startswith(prefix + "_"):
                settings[name.strip()] = value.split(" #", 1)[0].strip().strip("\"'")

    def option(suffix, default=""):
        name = prefix + "_" + suffix
        return os.environ.get(name, "").strip() or settings.get(name) or default

    url = option("BASE_URL", default_url).rstrip("/")
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.query
        or parts.fragment
    ):
        raise ValueError(f"请检查 {prefix}_BASE_URL，需要 HTTPS 地址。")
    suffix = {"deepseek": "FLASH_MODEL", "pro": "PRO_MODEL", "mini": "MINI_MODEL"}.get(
        provider, "MODEL"
    )
    model = option(suffix, model)
    if not model:
        raise ValueError(f"请设置 {prefix}_{suffix}")
    return url, model, option("API_KEY")


class Coach:
    def __init__(self, provider):
        self.provider = provider
        self.url, self.model, self.key = configuration(provider)
        if not self.key:
            raise ValueError(
                f"请在 {env_path()} 配置 {PROVIDERS[provider][0]}_API_KEY。"
            )

    def complete(self, messages, *, structured=False):
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "max_tokens": 8192 if self.provider == "step" else 4096,
        }
        if self.provider in ("deepseek", "pro"):
            payload["thinking"] = {"type": "disabled"}
            if structured:
                payload["response_format"] = {"type": "json_object"}
        if self.provider in ("mini", "openai"):
            payload["max_completion_tokens"] = payload.pop("max_tokens")
        try:
            response = requests.post(
                self.url + "/chat/completions",
                json=payload,
                headers={"Authorization": "Bearer " + self.key},
                timeout=(12, 180),
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise ValueError(
                f"模型连接失败（{type(exc).__name__}），请检查网络后重试。"
            ) from None
        if response.status_code != 200:
            hint = {
                401: "请检查密钥和服务地址",
                403: "请检查密钥是否启用及模型权限",
                402: "请检查可用余额",
                429: "请求受限，请稍后重试",
            }
            raise ValueError(
                f"HTTP {response.status_code} · "
                + hint.get(response.status_code, "请检查服务和模型配置")
            )
        try:
            choice = response.json()["choices"][0]
            answer = choice["message"]["content"]
            reason = choice.get("finish_reason")
        except (ValueError, IndexError, KeyError, TypeError, AttributeError):
            raise ValueError("模型响应格式异常，请重试。") from None
        if (
            reason not in (None, "stop")
            or not isinstance(answer, str)
            or not answer.strip()
        ):
            raise ValueError("模型未返回完整答复，请重试。")
        return answer.strip()


def atomic_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(
            "w", dir=path.parent, encoding="utf-8", delete=False
        ) as tmp:
            temp = Path(tmp.name)
            tmp.write(text)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def generate_answers(
    provider, rendered, day, snapshot_day, out_dir, profile, subjective, metrics
):
    from .weekly import draft

    coach = Coach(provider)
    jobs = [(name, text) for name, text in rendered if name in TASKS]
    if not jobs:
        raise ValueError("没有选中可生成的教练任务。")
    context = f"计划基准日 {day}。Garmin 客观数据截至 {snapshot_day}。"
    if day != snapshot_day:
        context += "快照已过期。当天恢复和活动未知，明确标注时间差，按条件给建议。"
    from . import evidence, daily

    try:
        papers = evidence.index()
    except (OSError, ImportError, ValueError):
        papers = []
    print(f"本地文献 {len(papers)} 篇")
    subjective = subjective or {}
    facts_line = daily.calendar(day, metrics, subjective)
    context += " " + facts_line
    failures = []
    for index, (name, text) in enumerate(jobs, 1):
        label = TASKS[name]
        print(f"[{index}/{len(jobs)}] {coach.model} · {label}", flush=True)
        try:
            excerpts, sources = evidence.retrieve(papers, name, text, profile)
            text += "\n" + excerpts
            if name in ("01_daily_plan.md", "04_tomorrow_plan.md"):
                today = name.startswith("01")
                target = day if today else day + timedelta(days=1)
                post = subjective.get("post_run") or {}
                cap = (
                    subjective.get("minutes")
                    if today
                    else post.get("tomorrow_minutes")
                    if post.get("date") == str(day)
                    else None
                )
                limits_file = out_dir.parent / "plans" / "availability.json"
                limits = (
                    json.loads(limits_file.read_text("utf8"))
                    if limits_file.exists()
                    else {}
                )
                if not isinstance(limits, dict):
                    raise ValueError("时间限制格式错误")
                bounds = [
                    int(v)
                    for v in (cap, limits.get(str(target)))
                    if v not in (None, "")
                ]
                import re

                from . import season
                baseline = season.lookup(target, profile)
                if (baseline and baseline[1]) or subjective.get("week_access")=="无时间或场地":
                    bounds.append(0)
                refs = re.findall(r"- (R\d+) ·", sources)
                answer = daily.draft(
                    coach,
                    context + "\n" + text,
                    target,
                    min(bounds) if bounds else None,
                    refs,
                )
                if baseline:
                    answer += "\n\n长期计划参考　" + " · ".join(baseline[0].splitlines()[1:3])
                answer += "\n\n" + facts_line
            elif name == "05_weekly_plan.md":
                facts = (metrics.get("extras") or {}).get("facts") or {}
                sb = ((metrics.get("season_bests") or {}).get("items") or {}).get(
                    "5000"
                ) or {}
                future = []
                limits_path = out_dir.parent / "plans" / "availability.json"
                limits = (
                    json.loads(limits_path.read_text(encoding="utf-8"))
                    if limits_path.is_file()
                    else {}
                )
                if not isinstance(limits, dict):
                    raise ValueError("可用时间记录无效，请重新保存。")
                tomorrow = (day + timedelta(days=1)).isoformat()
                post = (subjective or {}).get("post_run") or {}
                if post.get("date") == day.isoformat() and post.get(
                    "tomorrow_minutes"
                ) not in ("", None):
                    limits.setdefault(tomorrow, int(post["tomorrow_minutes"]))
                from .spacing import week_start
                start=week_start(day,metrics)
                for offset in range(7):
                    stamp = start + timedelta(days=offset)
                    path = out_dir.parent / "plans" / f"{stamp}.md"
                    if path.is_file():
                        future.append(
                            f"{stamp} 已确认：{path.read_text(encoding='utf-8')}"
                        )
                prompt = "\n".join(
                    [context, text, *future, "本次输出格式以下方 JSON 约束为准。"]
                )
                from . import spacing

                boundary = {}
                preceding=start-timedelta(days=1)
                today_runs = [
                    r
                    for r in metrics.get("recent_runs") or []
                    if r.get("date") == str(preceding)
                ]
                previous = spacing.load_kind(
                    " ".join(str(r.get("name", "")) for r in today_runs),
                    sum((r.get("km") or 0) * 1000 for r in today_runs),
                )
                if previous:
                    boundary[str(preceding)] = previous
                for offset in range(9):
                    stamp = str(preceding + timedelta(days=offset))
                    path = out_dir.parent / "plans" / f"{stamp}.md"
                    if path.exists():
                        kind = spacing.from_text(path.read_text("utf8"))
                        if kind:
                            boundary[stamp] = kind
                conflicts = spacing.conflicts(boundary)
                if conflicts:
                    raise ValueError(
                        "已确认安排存在冲突，请先核对：" + " ".join(conflicts)
                    )
                feedback = os.environ.get("GARMIN_WEEK_FEEDBACK")
                if feedback:
                    prompt += (
                        "\n在本轮硬约束下修订以下旧草案，保留未受影响的课。\n"
                        + feedback
                    )
                answer = draft(
                    coach,
                    prompt,
                    profile,
                    subjective,
                    day,
                    lt_pace=facts.get("lt_pace"),
                    sb_5k_pace=sb.get("pace_sec") if sb.get("valid") else None,
                    limits=limits,
                    boundary=boundary,
                    metrics=metrics,
                )
            else:
                answer = coach.complete(
                    [{"role": "user", "content": f"{context}\n\n{text}"}]
                )
            answer += sources
            header = f"{coach.model}  ·  {datetime.now():%Y-%m-%d %H:%M}  ·  Garmin {snapshot_day}"
            atomic_text(out_dir / "coach" / name, f"{header}\n\n{answer}\n")
            print(f"[OK] 已保存 {label}", flush=True)
        except (ValueError, OSError) as exc:
            failures.append(label)
            print(f"[ERROR] {label}：{exc}", flush=True)
            if str(exc).startswith(("HTTP 401", "HTTP 402", "HTTP 403", "HTTP 429")):
                break
    return 3 if failures else 0
