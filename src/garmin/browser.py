import os
from pathlib import Path


def launch(playwright, **options):
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        root = os.environ.get(key)
        if root:
            edge = Path(root) / "Microsoft/Edge/Application/msedge.exe"
            if edge.is_file():
                return playwright.chromium.launch(executable_path=str(edge), **options)
    return playwright.chromium.launch(**options)
