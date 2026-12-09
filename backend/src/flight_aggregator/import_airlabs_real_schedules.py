import sys
from pathlib import Path
import runpy

script_file = Path(__file__).resolve().parent / "scripts" / "import_airlabs_real_schedules.py"
runpy.run_path(str(script_file), run_name="__main__")

