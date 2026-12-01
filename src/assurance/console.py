"""Readable console output: a banner, timestamps and colour by stage and outcome.

Colour only on a terminal; NO_COLOR disables it, FORCE_COLOR enables it. Log records stay plain text.
"""

import os
import re
import sys
import time

BANNER = r"""
    ____  _           __                              ___
   / __ \(_)_________/ /___  _______  __________     /   |  ____________  ___________ _____  ________
  / / / / / ___/ ___/ / __ \/ ___/ / / / ___/ _ \   / /| | / ___/ ___/ / / / ___/ __ `/ __ \/ ___/ _ \
 / /_/ / (__  ) /__/ / /_/ (__  ) /_/ / /  /  __/  / ___ |(__  |__  ) /_/ / /  / /_/ / / / / /__/  __/
/_____/_/____/\___/_/\____/____/\__,_/_/   \___/  /_/  |_/____/____/\__,_/_/   \__,_/_/ /_/\___/\___/
"""

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"
RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN = (f"\033[{n}m" for n in range(31, 37))

TAGS = {
    "REVIEW": BOLD + CYAN, "PREPARE": BLUE, "INGEST": BLUE, "RESET": BLUE, "CHECK": BLUE, "DOCS": BLUE,
    "EXTRACT": MAGENTA, "QUEUE": MAGENTA, "VERIFY": CYAN, "GATE": BOLD + MAGENTA,
    "CONSISTENCY": YELLOW, "STRATEGY": YELLOW, "TONE": YELLOW, "LANGUAGE": YELLOW,
    "COMPLETE": BOLD + GREEN, "REPORT": BOLD, "EVAL": BOLD + CYAN, "ISOLATION": BOLD + CYAN,
}
WORDS = {
    r"VERIFIED|: ok\b|all prerequisites met": GREEN,
    r"CONTRADICTED|FAILED|ERROR|not started": BOLD + RED,
    r"UNRESOLVED|RETRIEVING MORE EVIDENCE|will retry|re-dispatching": YELLOW,
}
TAG = re.compile(r"^\[([A-Z_-]+)\]")


def _enabled() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty()


COLOR = _enabled()
if COLOR and os.name == "nt":  # classic Windows consoles need virtual-terminal processing switched on
    import ctypes
    kernel32 = ctypes.windll.kernel32
    handle, mode = kernel32.GetStdHandle(-11), ctypes.c_uint32()
    if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        kernel32.SetConsoleMode(handle, mode.value | 0x0004)


def paint(message: str) -> str:
    if not COLOR:
        return message
    message = TAG.sub(lambda m: f"{TAGS.get(m[1], BOLD)}{m[0]}{RESET}", message, count=1)
    for pattern, colour in WORDS.items():
        message = re.sub(pattern, lambda m: f"{colour}{m[0]}{RESET}", message)
    return message


def say(message: str) -> None:
    """Progress printer: `HH:MM:SS [TAG] message`, coloured on a terminal."""
    stamp = time.strftime("%H:%M:%S")
    print(f"{DIM}{stamp}{RESET} {paint(message)}" if COLOR else f"{stamp} {message}", flush=True)


def banner(subtitle: str) -> None:
    print(f"{BOLD}{CYAN}{BANNER}{RESET}{DIM}  Northstar Energy · {subtitle}{RESET}\n" if COLOR
          else f"{BANNER}  Northstar Energy · {subtitle}\n", flush=True)
