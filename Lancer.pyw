"""Desktop launcher without a console: start SPORTEL if needed, then open it in the browser."""
import json
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.request import urlopen

URL = 'http://127.0.0.1:18742/'


def running():
    try:
        with urlopen(URL + 'health', timeout=2) as response:
            return json.load(response).get('name') == 'SPORTEL'
    except (OSError, ValueError):
        return False


if not running():
    here = Path(__file__).resolve().parent
    subprocess.Popen([sys.executable, str(here / 'app.py')], cwd=here,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW)
    for _ in range(40):
        if running():
            break
        time.sleep(.25)
    else:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, 'SPORTEL ne répond pas sur le port local 18742.', 'SPORTEL', 0x10)
        sys.exit(1)
webbrowser.open(URL)
