"""统一命令行入口。

用法（在项目根目录执行）：
    python bin/main.py brief [--no-input] [--login] [--render-only X] ...   每日简报
    python bin/main.py plan YYYY-MM-DD "课型、距离或时长、强度" [--key] [--note 备注]
    python bin/main.py collect [--days N] [--cookie-file X] [--engine browser]  基础抓取
    python bin/main.py export [--days N] [--formats original gpx]             扩展导出
    python bin/main.py merge [日期]                                           补齐合并
    python bin/main.py auth --login [--headed] [--check]                      登录/会话
    python bin/main.py exercises [--refresh]                                  动作目录（按肌群可查）

也可以直接走模块方式（需让 src/ 在 PYTHONPATH 上）：
    set PYTHONPATH=src
    python -m garmin.brief ...
    python -m garmin.collect ...
    python -m garmin.merge_runs ...
"""
from __future__ import annotations

import sys
import os


_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_HERE, "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)


def _usage() -> int:
    print(__doc__)
    return 1


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = sys.argv[1:]
    if not args:
        return _usage()

    cmd = args[0]
    rest = args[1:]

    if cmd == "export":
        from garmin.export import main as m
        return m(rest)
    if cmd == "plan":
        from garmin.plans import main as m
        return m(rest)
    if cmd == "brief":
        from garmin.brief import main as m
        return m(rest)
    if cmd == "collect":
        from garmin.collect import main as m
        return m(rest)
    if cmd == "merge":
        from garmin.merge_runs import main as m
        return m([sys.argv[0]] + rest)
    if cmd == "auth":
        return _auth(rest)
    if cmd == "exercises":
        from garmin.exercises import main as m
        return m(rest)
    return _usage()


def _auth(rest: list[str]) -> int:

    from garmin import auth
    import argparse
    ap = argparse.ArgumentParser(prog="main.py auth",
                                 description="Garmin 登录 / 会话检查")
    ap.add_argument("--login", action="store_true", help="强制重新登录")
    ap.add_argument("--headed", action="store_true", help="显示浏览器窗口")
    ap.add_argument("--check", action="store_true", help="只检查当前会话是否有效")
    a = ap.parse_args(rest)

    if a.check and not a.login:
        st = auth.load_state()
        if not st:
            print("还没有保存过会话，请先运行 python bin/main.py auth --login --headed")
            return 1
        print(f"会话保存于 {st.get('saved_at')}（{st.get('source')}），正在验证 ...")
        from garmin.client import GarminClient
        c = GarminClient(auth.cookie_header(st["cookies"]))
        c.bootstrap()
        print("✅ 会话有效")
        return 0

    auth.ensure_client(force_login=a.login or True, headed=a.headed)
    print("✅ 完成")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已中断")
        sys.exit(130)
