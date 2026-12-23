from __future__ import annotations
from .browser import launch as launch_browser

import json
import os
import time
from pathlib import Path
from typing import Any

from .config import ENV_FILE, LEGACY_ENV, STATE_DIR, STATE_FILE

ROOT = Path(__file__).resolve().parents[2]

ENV_CANDIDATES = [ENV_FILE, LEGACY_ENV]

SSO_EMBED = ("https://sso.garmin.cn/sso/embed"
             "?clientId=GarminConnect&locale=zh-CN"
             "&service=https%3A%2F%2Fconnect.garmin.cn%2Fapp%2Fhome")
BASE = "https://connect.garmin.cn"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


class AuthError(RuntimeError):
    pass





def load_env() -> dict[str, str]:

    env: dict[str, str] = {}
    for p in reversed(ENV_CANDIDATES):
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    env.update({k: v for k, v in os.environ.items() if k.startswith("GARMIN_")})
    return env


def credentials() -> tuple[str, str]:
    env = load_env()
    user = env.get("GARMIN_USERNAME", "").strip()
    pwd = env.get("GARMIN_PASSWORD", "").strip()
    if not user or not pwd:
        raise AuthError(
            f"缺少 Garmin 账号。请新建 {ROOT / '.env'}，写两行（KEY=VALUE，格式见 README）：\n"
            "    GARMIN_USERNAME=你的账号（手机号/邮箱）\n"
            "    GARMIN_PASSWORD=你的密码"
        )
    return user, pwd





def save_state(cookies: dict[str, str], source: str = "login") -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps({
        "cookies": cookies,
        "source": source,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "saved_ts": int(time.time()),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        os.chmod(STATE_FILE, 0o600)
    except OSError:
        pass
    return STATE_FILE


def load_state() -> dict[str, Any] | None:
    if not STATE_FILE.is_file():
        return None
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def cookie_header(cookies: dict[str, str]) -> str:
    return "; ".join(f"{k}={v}" for k, v in cookies.items())


def _collect_cookies(raw: list[dict]) -> dict[str, str]:





    def rank(domain: str) -> int:
        d = (domain or "").lstrip(".")
        if d == "connect.garmin.cn":
            return 3
        if d.endswith("connect.garmin.cn"):
            return 2
        if d == "garmin.cn":
            return 1
        return 0

    best: dict[str, tuple[int, str]] = {}
    for c in raw:
        domain = c.get("domain", "")
        if "garmin.cn" not in domain:
            continue
        name, val, r = c["name"], c["value"], rank(domain)
        if name not in best or r > best[name][0]:
            best[name] = (r, val)
    return {k: v for k, (_, v) in best.items()}





def _find_input(scope, selectors: list[str]):

    for target in [scope] + list(scope.frames):
        for sel in selectors:
            try:
                loc = target.locator(sel).first
                if loc.count() and loc.is_visible():
                    return target, loc
            except Exception:
                continue
    return None, None


def login(username: str, password: str, headed: bool = False,
          timeout: int = 90) -> dict[str, str]:

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise AuthError("需要 playwright 才能自动登录：pip install playwright && "
                        "python -m playwright install chromium") from e

    print("🔐 正在登录 Garmin SSO ...", flush=True)
    with sync_playwright() as pw:
        browser = launch_browser(pw, headless=not headed, args=["--disable-blink-features=AutomationControlled"])
        ctx = browser.new_context(user_agent=UA, locale="zh-CN",
                                  viewport={"width": 1280, "height": 900})
        page = ctx.new_page()
        try:
            page.goto(SSO_EMBED, wait_until="domcontentloaded", timeout=timeout * 1000)
            page.wait_for_timeout(3000)

            _, user_input = _find_input(page, [
                "input#username", "input[name='username']", "input[type='email']",
                "input[autocomplete='username']",
            ])
            if user_input is None:
                raise AuthError(
                    "没找到登录表单（可能被风控拦了，或页面结构变了）。\n"
                    "建议用有界面的方式跑一次：python auth.py --login --headed"
                )
            user_input.fill(username)
            page.wait_for_timeout(400)

            _, pwd_input = _find_input(page, [
                "input#password", "input[name='password']", "input[type='password']",
            ])
            if pwd_input is None:

                for sel in ["button[type='submit']", "#login-btn-next", "button:has-text('下一步')"]:
                    try:
                        page.locator(sel).first.click(timeout=3000)
                        break
                    except Exception:
                        continue
                page.wait_for_timeout(1500)
                _, pwd_input = _find_input(page, ["input#password", "input[type='password']"])
            if pwd_input is None:
                raise AuthError("没找到密码框，登录页结构可能已变化。")
            pwd_input.fill(password)
            page.wait_for_timeout(300)

            clicked = False
            for sel in ["#login-btn-sign-in", "button[type='submit']",
                        "button:has-text('登录')", "button:has-text('Sign In')",
                        "#login-btn-signin"]:
                try:
                    page.locator(sel).first.click(timeout=3000)
                    clicked = True
                    break
                except Exception:
                    continue
            if not clicked:
                pwd_input.press("Enter")



            deadline = time.time() + (max(timeout, 600) if headed else timeout)
            ticket = None
            while time.time() < deadline:
                page.wait_for_timeout(800)
                if "ticket=" in page.url:
                    ticket = page.url.split("ticket=")[1].split("&")[0]
                    break
                body = ""
                try:
                    body = page.inner_text("body")[:2000].lower()
                except Exception:
                    pass
                if not headed and any(k in body for k in ("验证码", "captcha", "verification code", "身份验证")):
                    raise AuthError(
                        "登录需要验证码/二次验证，无头模式过不去。\n"
                        "请在本机有界面环境下运行：python auth.py --login --headed"
                    )
                if "密码错误" in body or "incorrect" in body or "invalid" in body:
                    raise AuthError("账号或密码不正确（检查 .env 里的 GARMIN_USERNAME/PASSWORD）。")

            if not ticket:
                raise AuthError("登录提交后没拿到 service ticket，可能停在登录页。"
                                "试试 --headed 看卡在哪一步。")
            print(f"🎫 已获得票据，正在换取会话 ...", flush=True)
            page.goto(f"{BASE}/app/home?ticket={ticket}",
                      wait_until="domcontentloaded", timeout=timeout * 1000)
            page.wait_for_timeout(3000)
            html = page.content()
            if "viewerIsAuthenticated = true" not in html and "signed-in" not in html:
                raise AuthError("用票据换取会话失败，首页未识别为已登录。")

            cookies = _collect_cookies(ctx.cookies())
            if not cookies.get("session"):
                raise AuthError("没拿到 connect.garmin.cn 的 session cookie。"
                                "试试 --headed 看卡在哪一步。")
        finally:
            browser.close()

    save_state(cookies, source="login")
    print(f"✅ 登录成功，cookie 已保存（{len(cookies)} 项）→ {STATE_FILE}", flush=True)
    return cookies





def ensure_client(force_login: bool = False, headed: bool = False,
                  cookie_file: str | None = None):

    from .client import GarminClient, find_cookie_file, parse_cookie_text


    if cookie_file:
        text = parse_cookie_text(Path(cookie_file).read_text(encoding="utf-8-sig"))
        client = GarminClient(text)
        client.bootstrap()
        return client


    if not force_login:
        state = load_state()
        if state and state.get("cookies"):
            client = GarminClient(cookie_header(state["cookies"]))
            try:
                client.bootstrap()
                return client
            except SystemExit:
                print("⚠️ 缓存的 cookie 已失效，重新登录 ...", flush=True)


    user, pwd = credentials()
    cookies = login(user, pwd, headed=headed)
    client = GarminClient(cookie_header(cookies))
    client.bootstrap()
    return client


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Garmin 登录 / 会话检查")
    ap.add_argument("--login", action="store_true", help="强制重新登录")
    ap.add_argument("--headed", action="store_true", help="显示浏览器窗口（排查验证码用）")
    ap.add_argument("--check", action="store_true", help="只检查当前会话是否有效")
    args = ap.parse_args()

    if args.check and not args.login:
        st = load_state()
        if not st:
            print("还没有保存过会话，请先运行：python auth.py --login")
            raise SystemExit(1)
        print(f"会话保存于 {st.get('saved_at')}（{st.get('source')}），正在验证 ...")
        from .client import GarminClient
        c = GarminClient(cookie_header(st["cookies"]))
        c.bootstrap()
        print("✅ 会话有效")
        raise SystemExit(0)

    ensure_client(force_login=args.login or True, headed=args.headed)
    print("✅ 完成")
