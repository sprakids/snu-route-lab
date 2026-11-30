"""Compatibility command for the original team archive. Run the research model."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("r_model.py")), run_name="__main__")
