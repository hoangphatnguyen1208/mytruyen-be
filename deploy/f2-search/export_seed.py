"""Compatibility entry point for catalog exports already scheduled locally."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).resolve().parents[2] / "f2llm/tools/catalog/export_seed.py"), run_name="__main__")
