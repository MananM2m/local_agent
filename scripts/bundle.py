"""Build the offline runtime from this project's installed Windows venv."""

from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
dest = ROOT / ".tools" / "python"
if Path(sys.prefix).resolve() != ROOT / ".venv" or sys.platform != "win32":
    raise SystemExit(
        "Run with .venv\\Scripts\\python.exe scripts\\bundle.py on Windows."
    )
src = Path(sys.base_prefix).resolve()
if src == dest.resolve():
    raise SystemExit("Already using the bundled interpreter")
if not (src / "tcl").is_dir():
    raise SystemExit("A standalone Python build with Tcl/Tk is required.")
shutil.copytree(
    src,
    dest,
    dirs_exist_ok=True,
    ignore=shutil.ignore_patterns("__pycache__", "site-packages", "Scripts"),
)
packages = dest / "Lib" / "site-packages"
packages.mkdir(exist_ok=True, parents=True)
(packages / "mananbot.pth").write_text(
    "import site,sys,os; site.addsitedir(os.path.abspath(os.path.join(sys.prefix,'..','..','.venv','Lib','site-packages')))\n",
    encoding="ascii",
)
print("Bundled runtime:", dest)
