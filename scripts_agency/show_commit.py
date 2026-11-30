"""Show the full diff and message of a commit."""
from __future__ import annotations

import json
import subprocess
import sys

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"
SHA = sys.argv[1] if len(sys.argv) > 1 else "499798a6"

out = subprocess.run(
    [GH, "api", f"repos/{REPO}/commits/{SHA}"],
    capture_output=True, text=True, encoding="utf-8", errors="replace",
    timeout=180,
).stdout
data = json.loads(out)
print("=== message ===")
print(data["commit"]["message"])
print("\n=== files ===")
for f in data.get("files", []):
    print(f"\n--- {f['filename']}  +{f['additions']}/-{f['deletions']}")
    patch = f.get("patch") or ""
    print(patch[:4000])
