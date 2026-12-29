#!/usr/bin/env python3
"""Rebuild plugins/smartpangolin/skills from the package, so the plugin holds the same code as the release.

  python scripts/build_plugin.py            write the folder
  python scripts/build_plugin.py --check    exit 1 when the committed folder is out of date
"""
import json
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.dont_write_bytecode = True
from sf_smartpangolin import __version__  # noqa: E402
from sf_smartpangolin.intake import build_skill  # noqa: E402

PLUGIN = ROOT / "plugins" / "smartpangolin"
# The directory asks for skills with a narrow purpose that the person chooses to use.
FRONT = """---
name: smartpangolin
description: Checks files for secrets and personal data before Claude reads or shares them. Use when the user asks for SmartPangolin, a leak check, a safe read of an upload, or help to sign or verify a zip.
---

# SmartPangolin

Use this when the person asks for it, or has said they want their uploads checked.
"""


def files():
    with tempfile.TemporaryDirectory() as t:
        with zipfile.ZipFile(build_skill(Path(t) / "s.skill", public=True)) as z:
            out = {n.split("/", 1)[1]: z.read(n) for n in z.namelist()}
    body = out["SKILL.md"].decode().split("# SmartPangolin first\n", 1)[1]
    out["SKILL.md"] = (FRONT + body).encode()
    pkg = {"skills/smartpangolin/" + k: v for k, v in out.items()}
    pkg["LICENSE"], pkg["NOTICE"] = out["LICENSE"], out["NOTICE"]
    return pkg


def main():
    want = files()
    manifest = PLUGIN / ".claude-plugin" / "plugin.json"
    text = re.sub(r'("version": ")[^"]+', r"\g<1>" + __version__, manifest.read_text(encoding="utf-8"))
    want[".claude-plugin/plugin.json"] = text.encode()
    json.loads(text)
    if "--check" in sys.argv:
        have = {p.relative_to(PLUGIN).as_posix(): p.read_bytes().replace(b"\r\n", b"\n") for p in PLUGIN.rglob("*") if p.is_file() and p.suffix != ".pyc"}
        bad = sorted(k for k in set(want) | (set(have) - {"README.md", ".claude-plugin/icon.png"}) if want.get(k) != have.get(k))
        print("\n".join(["Out of date. Run: python scripts/build_plugin.py"] + bad) if bad else "plugin folder is up to date")
        return 1 if bad else 0
    shutil.rmtree(PLUGIN / "skills", ignore_errors=True)
    for name, data in want.items():
        p = PLUGIN / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    print(f"wrote {len(want)} files to {PLUGIN}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
