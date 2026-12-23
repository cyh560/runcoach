from __future__ import annotations
from .browser import launch as launch_browser

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from .config import COOKIE_FILE, COOKIE_FILE_ROOT, LEGACY_COOKIE

BASE_URL = "https://connect.garmin.cn"
API = BASE_URL + "/gc-api"



DEFAULT_COOKIE_CANDIDATES = [
    os.environ.get("GARMIN_COOKIE_FILE") or "",
    str(COOKIE_FILE),
    str(COOKIE_FILE_ROOT),
    str(LEGACY_COOKIE),
]

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def log(msg: str) -> None:
    print(msg, flush=True)


def find_cookie_file(explicit: str | None) -> Path:
    candidates = [explicit] if explicit else []
    candidates += DEFAULT_COOKIE_CANDIDATES
    for c in candidates:
        if not c:
            continue
        p = Path(c).expanduser()
        if p.is_file() and p.stat().st_size > 0:
            return p
    raise SystemExit(
        "找不到 Cookie 文件。请用 --cookie-file 指定，或放到 cookies/garmin_cookies.txt。\n"
        "内容可以是浏览器复制的 `a=1; b=2` 字符串，也可以是 JSON 对象或 Netscape cookies.txt。"
    )


def parse_cookie_text(text: str) -> str:

    text = text.strip()
    if not text:
        raise SystemExit("Cookie 文件为空。")
    if text.startswith("Cookie:"):
        text = text[len("Cookie:"):].strip()


    if text.startswith("{"):
        data = json.loads(text)
        if isinstance(data, dict):
            return "; ".join(f"{k}={v}" for k, v in data.items())


    if "\t" in text:
        pairs = []
        for line in text.splitlines():
            line = line.strip().removeprefix("#HttpOnly_")
            if not line or line.startswith("#"):
                continue
            fields = line.split("\t")
            if len(fields) >= 7 and (fields[0].lstrip(".") == "garmin.cn"
                                     or fields[0].endswith(".garmin.cn")):
                pairs.append(f"{fields[5]}={fields[6]}")
        if pairs:
            return "; ".join(pairs)
        raise SystemExit("Cookie 文件中没有 Garmin 中国区的记录。")

    return " ".join(text.splitlines())


class GarminClient:
    def __init__(self, cookie_text: str, base_url: str = BASE_URL, retries: int = 3,
                 pause: float = 0.4, engine: str = "requests"):
        self.base = base_url.rstrip("/")
        self.api = self.base + "/gc-api"
        self.retries = retries
        self.pause = pause
        self.engine = engine
        self.cookie_text = cookie_text
        self.csrf = ""
        self.display_name = ""
        self.profile: dict[str, Any] = {}

        self.s = requests.Session()
        self.s.headers.update({
            "Cookie": cookie_text,
            "User-Agent": UA,
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "nk": "NT",
            "x-app-ver": "5.31.2.3b",
            "x-lang": "zh-CN",
            "x-requested-with": "XMLHttpRequest",
            "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-origin",
            "Origin": self.base,
            "Referer": self.base + "/app/home",
        })


    def bootstrap(self) -> None:

        r = self.s.get(self.base + "/app/home", timeout=30)
        html = r.text
        m = re.search(r'csrf-token"\s+content="([^"]+)"', html)
        if m:
            self.csrf = m.group(1)
            self.s.headers["connect-csrf-token"] = self.csrf

        signed_in = ("signed-in" in html) or ("viewerIsAuthenticated = true" in html)
        if not signed_in:
            raise SystemExit(
                "Cookie 已失效（首页未识别为已登录）。请重新从浏览器复制 Cookie 到 "
                "项目的 cookies/garmin_cookies.txt 或使用 auth --login。"
            )

        prof = {}
        m = re.search(r"window\.VIEWER_SOCIAL_PROFILE\s*=\s*(\{.*?\});", html, re.S)
        if m:
            try:
                prof = json.loads(m.group(1))
            except json.JSONDecodeError:
                prof = {}
        if not prof:
            m = re.search(r"window\.VIEWER_USERPREFERENCES\s*=\s*(\{.*?\});", html, re.S)
            if m:
                try:
                    prof = {"displayName": json.loads(m.group(1)).get("displayName", "")}
                except json.JSONDecodeError:
                    prof = {}

        self.profile = prof
        self.display_name = prof.get("displayName") or ""
        if not self.display_name:
            raise SystemExit("无法从首页解析 displayName，Cookie 可能不完整。")
        log("✅ Garmin 登录态有效")


    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = path if path.startswith("http") else self.api + path
        last_err: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                r = self.s.get(url, params=params, timeout=40)
                if r.status_code == 200:
                    time.sleep(self.pause)
                    ctype = r.headers.get("Content-Type", "")
                    if "json" in ctype or r.text.lstrip().startswith(("{", "[")):
                        return r.json()
                    return r.text
                if r.status_code in (401, 403):
                    if self.engine == "browser":
                        return self._browser_get(r.request.url)
                    raise SystemExit(
                        f"接口拒绝访问（HTTP {r.status_code}）：{url}\n"
                        "Cookie 可能已过期，或请求被风控拦截。可尝试：\n"
                        "  1) 重新复制浏览器 Cookie\n"
                        "  2) python main.py collect --engine browser"
                    )
                if r.status_code == 204:
                    time.sleep(self.pause)
                    return None
                if r.status_code == 404:
                    log(f"   ⚠️ 接口不存在（404）：{url}")
                    return None
                if r.status_code == 405:


                    log(f"   ⚠️ 接口拒绝（405）：{url}")
                    return None
                last_err = RuntimeError(f"HTTP {r.status_code}")
            except SystemExit:
                raise
            except Exception as e:
                last_err = e
            time.sleep(1.2 * attempt)
        log(f"   ⚠️ 请求失败（{last_err}）：{url}")
        return None

    def try_get(self, path: str, params: dict[str, Any] | None = None) -> Any:





        try:
            return self.get(path, params)
        except SystemExit:
            return None

    def _browser_get(self, url: str) -> Any:

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise SystemExit("未安装 playwright，无法使用 browser 模式：pip install playwright && "
                             "python -m playwright install chromium")
        if not getattr(self, "_pw", None):
            self._pw = sync_playwright().start()
            self._browser = launch_browser(self._pw, headless=True)
            cookies = []
            for part in self.cookie_text.split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    cookies.append({"name": k.strip(), "value": v.strip(),
                                    "domain": ".garmin.cn", "path": "/"})
            self._ctx = self._browser.new_context(user_agent=UA, locale="zh-CN")
            self._ctx.add_cookies(cookies)
            self._page = self._ctx.new_page()
            self._page.goto(self.base + "/app/home", wait_until="domcontentloaded", timeout=60000)
            self._page.wait_for_timeout(5000)
        return self._page.evaluate(
            """async (url) => {
                const r = await fetch(url, {credentials: 'include', headers: {
                    'nk': 'NT', 'x-app-ver': '5.31.2.3b', 'x-lang': 'zh-CN',
                    'x-requested-with': 'XMLHttpRequest', 'accept': 'application/json'}});
                if (!r.ok) return null;
                const t = await r.text();
                try { return JSON.parse(t); } catch (e) { return null; }
            }""",
            url,
        )

    def close(self) -> None:
        self.s.close()
        if getattr(self, "_pw", None):
            try:
                self._browser.close()
                self._pw.stop()
            except Exception:
                pass





def g(d: Any, *keys: str, default: Any = None) -> Any:
    cur = d
    for k in keys:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(k)
        if cur is None:
            return default
    return cur


def round_or_none(v: Any, nd: int = 1) -> Any:
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


def ts_to_str(v: Any, wallclock: bool = True) -> str | None:


    if v in (None, "", 0):
        return None
    if isinstance(v, str):
        return v[:19].replace("T", " ")
    try:
        ts = float(v) / 1000
        dt = datetime.utcfromtimestamp(ts) if wallclock else datetime.fromtimestamp(ts)
        return dt.strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return None


def km_float(v: Any, nd: int = 1) -> float | None:

    try:
        return round(float(v) / 1000, nd)
    except (TypeError, ValueError):
        return None
