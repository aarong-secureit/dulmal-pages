"""Where the maintainer tools read and write. One constant for the project root; everything else follows from it.

DULMAL_ROOT (environment) moves the whole tree, for the self-test. Keys do not move with it: they stay in
maintainer/keys/ (or wherever --root-key points for the offline root key); DULMAL_KEYS moves them, only so the
self-test can play rotation and revocation with throwaway keys.

The app has two editions, each with its own built-in content, its own signed list and its own packs (class Edition
below). The constants BASE_COLS, BASE_Q, PUB, UPDATES, PACKS and CATALOG are the Icelandic edition's, as they always
were; a tool that works on one edition takes them from its Edition instead. The key chain and the app's keys are shared.
"""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("DULMAL_ROOT") or HERE.parent).resolve()     # the dulmal/ project folder

# built-in content (bundled into the app by Vite)
CONTENT_SRC = ROOT / "src" / "content"
BASE_COLS = CONTENT_SRC / "collections.json"
BASE_Q = CONTENT_SRC / "puzzles.json"

# published content (served beside the app)
PUB = ROOT / "public" / "content"
UPDATES = PUB / "updates.json"
APPINFO = PUB / "app.json"                          # the newest version in each store, and which collections each pack has (sign_app.py)
KEYCHAIN = PUB / "keys.json"                        # the key chain: add / set entries
PACKS = PUB / "packs"
AUDIO = ROOT / "public" / "audio"                   # built-in audio: <puzzle id>.mp3

# maintainer state
CATALOG = ROOT / "maintainer" / "catalog.json"      # the packs sign_updates.py lists (written by make_pack.py)
APPKEYS = ROOT / "maintainer" / "app-keys.json"     # PUBLIC keys the app is built with: roots and genesis key set
KEYS = Path(os.environ.get("DULMAL_KEYS") or HERE / "keys")   # PRIVATE keys. Never published, never in the app.


# ---------------------------------------------------------------- editions

class Edition:
    """Where one edition of the app keeps its content, and how its signed list is marked.

    "is" is the Icelandic edition (Icelandic puzzles, English translations), the original: its paths and its list are
    exactly what they were before there was a second edition, and its list carries no mark. "en" is the English
    edition (English puzzles, Icelandic translations): everything of its own sits one folder down, under "en"
    (src/content/en/, public/content/en/, maintainer/catalog-en.json), and its list's signed payload carries
    "ed": "en" (mark). KEYCHAIN, APPKEYS and KEYS are not here: one key chain serves both editions."""

    def __init__(self, code):
        own = code != "is"
        self.code = code                                   # "is" or "en": what --ed takes
        self.name = {"is": "Icelandic", "en": "English"}[code]
        self.mark = code if own else None                  # "ed" in the list's signed payload; None: no such field
        self.sub = code + "/" if own else ""               # its folder below public/content/ and below the content host
        src = CONTENT_SRC / code if own else CONTENT_SRC
        self.BASE_COLS = src / "collections.json"          # built-in content: the ids a pack must not take by mistake
        self.BASE_Q = src / "puzzles.json"
        self.PUB = PUB / code if own else PUB              # a pack's "base" in the list is relative to this
        self.UPDATES = self.PUB / "updates.json"
        self.PACKS = self.PUB / "packs"
        self.CATALOG = ROOT / "maintainer" / (f"catalog-{code}.json" if own else "catalog.json")
        # content taken down: ids of puzzles, collections or packs no device may show any more (README, "Taking
        # content down"); a JSON list, or no file
        self.GONE = ROOT / "maintainer" / (f"gone-{code}.json" if own else "gone.json")
        self.flag = f" --ed {code}" if own else ""         # for messages that name the next command to run


IS, EN = Edition("is"), Edition("en")
EDITIONS = {e.code: e for e in (IS, EN)}


def pop_ed(argv, default="is"):
    """Take "--ed CODE" out of a command line: (the Edition, the other arguments). Without the flag the edition is
    default's, so every command line written before there were editions still means the Icelandic one; default None
    gives None (verify.py: every edition that has a list)."""
    a = list(argv)
    if "--ed" not in a:
        return (EDITIONS[default] if default else None), a
    i = a.index("--ed")
    if i + 1 >= len(a) or a[i + 1] not in EDITIONS or "--ed" in a[i + 2:]:
        raise SystemExit(f"--ed takes one of: {', '.join(EDITIONS)} (once)")
    return EDITIONS[a[i + 1]], a[:i] + a[i + 2:]
