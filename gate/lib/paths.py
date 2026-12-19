"""Where the maintainer tools read and write. One constant for the project root; everything else follows from it.

DULMAL_ROOT (environment) moves the whole tree, for the self-test. Keys do not move with it: they stay in
maintainer/keys/ (or wherever --root-key points for the offline root key); DULMAL_KEYS moves them, only so the
self-test can play rotation and revocation with throwaway keys.
"""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("DULMAL_ROOT") or HERE.parent).resolve()     # the dulmal/ project folder

# built-in content (bundled into the app by Vite)
CONTENT_SRC = ROOT / "src" / "content"
BASE_COLS = CONTENT_SRC / "collections.json"
BASE_Q = CONTENT_SRC / "puzzles.json"
IDS_FALLBACK = ROOT / "build" / "ids.json"          # only until the split lands: the built-in ids as JSON

# published content (served beside the app)
PUB = ROOT / "public" / "content"
UPDATES = PUB / "updates.json"
KEYCHAIN = PUB / "keys.json"                        # the key chain: add / set entries
PACKS = PUB / "packs"
AUDIO = ROOT / "public" / "audio"                   # built-in audio: <puzzle id>.mp3

# maintainer state
CATALOG = ROOT / "maintainer" / "catalog.json"      # the packs sign_updates.py lists (written by make_pack.py)
APPKEYS = ROOT / "maintainer" / "app-keys.json"     # PUBLIC keys the app is built with: roots and genesis key set
KEYS = Path(os.environ.get("DULMAL_KEYS") or HERE / "keys")   # PRIVATE keys. Never published, never in the app.
