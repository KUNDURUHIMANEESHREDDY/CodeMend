"""Debug _apply_patch step by step on Windows."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

# /tmp/f1test maps to C:\Users\himan\AppData\Local\Temp\f1test
REPO = Path("C:/Users/himan/AppData/Local/Temp/f1test")
WT = Path("C:/Users/himan/AppData/Local/Temp/f1test-wt")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autofix_os.repository.git_adapter import normalize_patch_diff
from autofix_os.scanners.broker import run_command
from autofix_os.patching.patcher import apply_unified_diff


print("=== REPO exists:", REPO.exists(), "===")
print("=== WT exists:", WT.exists(), "===")

diff = subprocess.run(
    ["git", "diff", "--no-color"], cwd=str(REPO), capture_output=True, text=True
).stdout
diff = diff.replace("\r\n", "\n").replace("\r", "\n")
print("=== diff has CR:", "\r" in diff, "===")
print("=== diff repr (first 300) ===")
print(repr(diff[:300]))

# Step 1: write patch file exactly as _apply_patch does
handle = tempfile.NamedTemporaryFile(
    mode="w",
    encoding="utf-8",
    errors="surrogateescape",
    newline="\n",
    suffix=".diff",
    prefix="autofix-verify-",
    delete=False,
)
handle.write(normalize_patch_diff(diff))
handle.close()
patch_path = Path(handle.name)
print("=== patch file:", patch_path, "===")

on_disk = patch_path.read_text(encoding="utf-8")
print("=== on disk has CR:", "\r" in on_disk, "===")
print("=== on disk matches normalize_patch_diff output:", on_disk == normalize_patch_diff(diff), "===")

# Step 2: git apply --check via run_command (broker)
print("\n=== run_command git apply --check ===")
result = run_command(
    ["git", "apply", "--check", "--whitespace=nowarn", str(patch_path)],
    cwd=WT,
    timeout=60,
)
print("exit:", result.exit_code)
print("stdout:", result.stdout[:300])
print("stderr:", result.stderr[:500])

# Step 3: git apply --check via direct subprocess
print("\n=== direct subprocess git apply --check ===")
result2 = subprocess.run(
    ["git", "apply", "--check", "--whitespace=nowarn", str(patch_path)],
    cwd=str(WT),
    capture_output=True,
    text=True,
)
print("exit:", result2.returncode)
print("stderr:", result2.stderr[:500])

# Step 4: apply_unified_diff
print("\n=== apply_unified_diff ===")
ok = apply_unified_diff(WT, diff)
print("applied:", ok)

# Cleanup
patch_path.unlink(missing_ok=True)
