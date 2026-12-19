"""The Windows exe's entry point. A double-click (no arguments) runs serve; with arguments the
exe is the whole command line, so `manual-assistant.exe selftest` works too."""

import multiprocessing
import sys
import traceback

from manual_assistant.__main__ import main, say

if __name__ == "__main__":
    # Table reading spawns workers that re-run this exe; this makes them workers, not the CLI.
    multiprocessing.freeze_support()
    double_clicked = len(sys.argv) == 1
    try:
        code = main(sys.argv[1:] or ["serve"])
    except Exception:
        if not double_clicked:
            raise
        say(traceback.format_exc(), err=True)
        code = 1
    if code and double_clicked:
        # Otherwise the console window closes before the error in it can be read.
        input("Press Enter to close this window.")
    sys.exit(code)
