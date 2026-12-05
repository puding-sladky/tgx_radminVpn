import os
import runpy
import sys
import traceback

APP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")
script = os.path.join(APP_DIR, "run.py")

try:
    os.chdir(APP_DIR)
    sys.path.insert(0, APP_DIR)
    sys.argv[0] = script
    runpy.run_path(script, run_name="__main__")
except Exception:
    traceback.print_exc()
finally:
    input("Нажмите Enter, чтобы закрыть...")