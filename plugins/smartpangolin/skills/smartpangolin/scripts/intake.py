#!/usr/bin/env python3
"""Runs the SmartPangolin copy in this folder, with this folder's trusted keys. No install needed."""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE / "vendor"))
KEYS = HERE / "keys" / "allowed_signers"
# A personal copy brings its own trusted keys. The public copy has none, so it uses the list in your home folder.
if sys.argv[1:2] == ["intake"] and any("ssh-ed25519" in x for x in KEYS.read_text().splitlines() if x[:1] != "#"):
    os.environ.setdefault("SMARTPANGOLIN_SIGNERS", str(KEYS))

from sf_smartpangolin.intake import main  # noqa: E402

sys.exit(main())
