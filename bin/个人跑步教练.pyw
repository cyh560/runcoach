"""Windows windowed entry point. Set up diagnostics before importing Qt."""

import os
import sys
import logging
import ctypes
import faulthandler
from pathlib import Path
from logging.handlers import RotatingFileHandler

root = Path(__file__).resolve().parents[1]
os.chdir(root)
sys.path[:0] = [str(root / "gui"), str(root / "src")]
logs = root / "logs"
logs.mkdir(exist_ok=True)
path = logs / "desktop.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        RotatingFileHandler(path, maxBytes=2000000, backupCount=3, encoding="utf8")
    ],
)
fatal = (logs / "desktop-fault.log").open("a", encoding="utf8")
faulthandler.enable(fatal)


def error(kind, value, trace):
    logging.error("Desktop exception", exc_info=(kind, value, trace))
    if sys.platform == "win32" and not sys.stderr:
        ctypes.windll.user32.MessageBoxW(
            None,
            f"操作失败，请查看日志\n{path}\n{kind.__name__}: {value}",
            "个人跑步教练",
            16,
        )
    elif sys.stderr:
        sys.__excepthook__(kind, value, trace)


sys.excepthook = error
if sys.platform == "win32":
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
        "Garmin.RunCoach.Desktop"
    )
from studio import main

sys.exit(main())
