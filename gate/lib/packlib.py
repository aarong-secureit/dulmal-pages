"""Shared rules for content packs and keys: strict validation, hashing, ECDSA P-256 signing and checking.

The app (src/packs.js; before the Vite split the "content packs" part of index.html) applies the same rules again
when it downloads; these are the build-side copy, so a bad pack or list is caught before it is signed or published.
Keep the two in step: README.md "Client rules" is the contract.

Signing uses the openssl command line (no Python packages needed, runs under python3 -I).
"""
import base64, binascii, calendar, hashlib, json, re, subprocess, tempfile, uuid
from pathlib import Path

import paths as P

CID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}$")
QID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
TS = re.compile(r"^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ$")   # UTC, second precision; compared as strings
RUV_COL = "4ee7a916-4023-4220"   # the RÚV news feed: never part of a pack
EV = re.compile(r"^20\d\d-(0[1-9]|1[0-2])$")
# Puzzle text: Icelandic and plain Latin letters, digits, spaces and ordinary punctuation only
LETTERS = "A-Za-zÁÐÉÍÓÚÝÞÆÖáðéíóúýþæö"
TXT = re.compile(rf"^[{LETTERS}0-9 .,;:!?\-–—()„“”\"'’…]+$")
PLAIN = re.compile(r"^[^\x00-\x1f\x7f<>]*$")      # other text: no control characters, no angle brackets
HEX64 = re.compile(r"^[0-9a-f]{64}$")
B64 = re.compile(r"^[A-Za-z0-9+/]*={0,2}$")
SIGNER_KID = re.compile(r"^k[0-9]{1,6}$")          # content keys: k1, k2, ...
ROOT_KID = re.compile(r"^r[0-9]{1,6}$")            # root keys: r1, r2, ...

MAX_PACK_JSON = 256 * 1024
MAX_MP3 = 400 * 1024
# Collection backdrops (src/backdrop.js): one JPEG per collection with field bg, exactly BG_SIZE square
MAX_JPG = 200 * 1024
BG_SIZE = 1080
BG_LO, BG_HI = 5, 40          # bg: the strength asked for, in per cent
MAX_BG = 20                   # backdrops in one pack
MAX_PACK = 24 * 1024 * 1024
MAX_PACKS = 200
MAX_KEYS = 2          # content keys in the set at one time
MAX_SIGS = 3          # signatures on one chain entry

COL_REQ = {"id": str, "name": str, "en": str, "d": str, "ed": str, "beta": bool}
COL_OPT = {"ev": str, "cal": str, "ecal": str, "bg": int}
Q_REQ = {"id": str, "c": str, "t": str, "s": str, "e": str}
Q_OPT = {"fx": bool, "lad": bool}
LIMITS = {"name": 40, "en": 40, "d": 120, "ed": 120, "cal": 240, "ecal": 240, "t": 200, "s": 160, "e": 400}


class PackError(ValueError):
    pass


# ---------------------------------------------------------------- ids

def new_col():
    """A collection id: the first half of a fresh UUID."""
    return str(uuid.uuid4())[:18]


def new_puzzle(col):
    """A puzzle id: its collection's half plus the second half of a fresh UUID."""
    if not CID.match(col):
        raise PackError(f"not a collection id: {col}")
    return col + str(uuid.uuid4())[18:]


def _ids_in(v):
    """Ids of a JSON list of objects, a dict keyed by id, or a dict wrapping one of those."""
    if isinstance(v, dict) and all(isinstance(x, dict) for x in v.values()) and all(
            CID.match(k) or QID.match(k) for k in v):
        return set(v)
    if isinstance(v, dict):
        out = set()
        for x in v.values():
            if isinstance(x, (list, dict)):
                out |= _ids_in(x)
        return out
    if isinstance(v, list):
        return {x["id"] for x in v if isinstance(x, dict) and isinstance(x.get("id"), str)}
    return set()


def base_ids():
    """Collection and puzzle ids built into the app, from src/content/*.json (the RÚV feed excluded).
    Until the Vite split lands those files do not exist; then build/ids.json, the same ids as JSON, is used."""
    if P.BASE_COLS.exists() and P.BASE_Q.exists():
        cols = _ids_in(json.loads(P.BASE_COLS.read_text(encoding="utf-8")))
        q = _ids_in(json.loads(P.BASE_Q.read_text(encoding="utf-8")))
    elif P.IDS_FALLBACK.exists():
        ids = json.loads(P.IDS_FALLBACK.read_text(encoding="utf-8"))
        cols, q = set(ids["cols"].values()), set(ids["q"].values())
        print(f"note: {P.BASE_COLS.relative_to(P.ROOT)} not found, built-in ids read from "
              f"{P.IDS_FALLBACK.relative_to(P.ROOT)}")
    else:
        raise PackError(f"no built-in content ids: {P.BASE_COLS} and {P.BASE_Q} are missing")
    cols = {c for c in cols if CID.match(c) and c != RUV_COL}
    q = {x for x in q if QID.match(x) and not x.startswith(RUV_COL + "-")}
    if not cols:
        raise PackError("no built-in collections found")
    return cols, q


# ---------------------------------------------------------------- pack.json

def _fields(obj, req, opt, where, limits=None):
    """limits: per-field length limits (default LIMITS, the pack.json fields). Pass {} where the caller checks lengths
    itself: a pack's name and desc are {is, en} too, and LIMITS['en'] (a collection's English name) must not apply."""
    limits = LIMITS if limits is None else limits
    if not isinstance(obj, dict):
        raise PackError(f"{where}: not an object")
    extra = set(obj) - set(req) - set(opt)
    if extra:
        raise PackError(f"{where}: unexpected fields {sorted(extra)}")
    for k in req:
        if k not in obj:
            raise PackError(f"{where}: missing {k}")
    for k, v in obj.items():
        t = req.get(k) or opt.get(k)
        if type(v) is not t:
            raise PackError(f"{where}.{k}: must be {t.__name__}")
        if t is str:
            if k in limits and not (0 < len(v) <= limits[k]):
                raise PackError(f"{where}.{k}: length 1..{limits[k]}")
            if not PLAIN.match(v):
                raise PackError(f"{where}.{k}: forbidden characters")


def validate_pack(p, base_cols, base_q, warn=True):
    """p: parsed pack.json. base_cols/base_q: ids already in the game (built-in content)."""
    _fields(p, {"format": int, "pack": str, "v": int, "ts": str, "cols": list, "q": list}, {}, "pack")
    if not TS.match(p["ts"]):
        raise PackError("pack.ts must be UTC like 2027-01-01T00:00:00Z")
    if p["format"] != 1:
        raise PackError("pack.format must be 1")
    if not CID.match(p["pack"]) or not (1 <= p["v"] <= 9999):
        raise PackError("pack id or version")
    cols = {}
    for i, c in enumerate(p["cols"]):
        _fields(c, COL_REQ, COL_OPT, f"cols[{i}]")
        if not CID.match(c["id"]) or c["id"] in cols or c["id"] == RUV_COL:
            raise PackError(f"cols[{i}].id")
        if "ev" in c and (not EV.match(c["ev"]) or c["beta"]):
            raise PackError(f"cols[{i}].ev")
        if "bg" in c and not BG_LO <= c["bg"] <= BG_HI:
            raise PackError(f"cols[{i}].bg: backdrop strength {BG_LO}..{BG_HI} (per cent)")
        cols[c["id"]] = c
    if not p["q"] or len(p["q"]) > 2000:
        raise PackError("q: 1..2000 puzzles")
    seen = set()
    for i, q in enumerate(p["q"]):
        _fields(q, Q_REQ, Q_OPT, f"q[{i}]")
        if not TXT.match(q["t"]) or not re.search(f"[{LETTERS}]", q["t"]):
            raise PackError(f"q[{i}].t: letters and ordinary punctuation only")
        if not QID.match(q["id"]) or q["id"] in seen:   # an id already in the game replaces that puzzle (newest wins)
            raise PackError(f"q[{i}].id: bad or duplicate")
        if q["c"] == RUV_COL or not CID.match(q["c"]):
            raise PackError(f"q[{i}].c")
        if q["c"] not in cols and warn:
            # The game still takes it if that collection is already there, and skips it if not; warn the author
            print(f"warning: q[{i}] ({q['id']}): collection {q['c']} is not in this pack's cols"
                  + ("" if q["c"] in base_cols else " and not built in: players without it will not get this puzzle"))
        if not q["id"].startswith(q["c"] + "-"):
            raise PackError(f"q[{i}].id must start with its collection id")
        seen.add(q["id"])
    for c in cols.values():
        n = sum(1 for q in p["q"] if q["c"] == c["id"])
        if "ev" in c:
            y, m = map(int, c["ev"].split("-"))
            if n != calendar.monthrange(y, m)[1]:
                raise PackError(f"event {c['ev']} needs one puzzle per day")
    return p


def check_mp3(b):
    if not (0 < len(b) <= MAX_MP3):
        raise PackError("mp3 size")
    if not (b[:3] == b"ID3" or (b[0] == 0xFF and (b[1] & 0xE0) == 0xE0)):
        raise PackError("not an mp3")


def pack_files(p):
    """The file names of a pack, in list order: pack.json, the audio in puzzle order, the backdrops in collection order."""
    bgs = [f"{c['id']}.jpg" for c in p["cols"] if "bg" in c]
    if len(bgs) > MAX_BG:
        raise PackError(f"at most {MAX_BG} backdrops in one pack")
    return ["pack.json"] + [f"{q['id']}.mp3" for q in p["q"]] + bgs


_JPG_SEG = {0xE0, 0xDB, 0xC4, 0xC0, 0xC2, 0xDD}


def check_jpeg(b):
    """Same as the app's jpegInfo: baseline or progressive JPEG, BG_SIZE square, 8-bit grey or YCbCr, no metadata
    (only JFIF header, tables, frame and restart segments before the image data), nothing after the end marker."""
    n = len(b)
    if not (64 <= n <= MAX_JPG) or b[:2] != b"\xff\xd8" or b[-2:] != b"\xff\xd9":
        raise PackError("backdrop: not a JPEG, or too big")
    i, sof, w, h = 2, 0, 0, 0
    while True:
        if i + 4 > n or b[i] != 0xFF:
            raise PackError("backdrop: broken JPEG")
        m = b[i + 1]
        if m == 0xDA:
            break
        if m not in _JPG_SEG:
            raise PackError(f"backdrop: JPEG segment {m:#04x} not allowed (metadata? use make_pack.py, it strips it)")
        ln = (b[i + 2] << 8) | b[i + 3]
        if ln < 2 or i + 2 + ln > n:
            raise PackError("backdrop: broken JPEG")
        if m in (0xC0, 0xC2):
            if ln < 8 or b[i + 4] != 8 or b[i + 9] not in (1, 3):
                raise PackError("backdrop: 8-bit grey or colour JPEG only")
            h, w, sof = (b[i + 5] << 8) | b[i + 6], (b[i + 7] << 8) | b[i + 8], sof + 1
        i += 2 + ln
    if sof != 1 or (w, h) != (BG_SIZE, BG_SIZE):
        raise PackError(f"backdrop: must be {BG_SIZE}x{BG_SIZE} (it is {w}x{h})")


# The board's colours while a backdrop shows (src/style.css :root and .stage.hasbg, src/backdrop.js THEMES). Keep the
# three in step.
THEMES = {
    "light": {"bg": "#ffffff", "text": ["#0c1b2e", "#02529c", "#4a5e78"], "line": "#aabfd6"},
    "dark": {"bg": "#06172d", "text": ["#eef4fb", "#7cbaf3", "#a9bdd6"], "line": "#2a4f7d"},
}


def _rgb(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def _lin(c):
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lum(px):
    r, g, b = px
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(a, b):
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def faded(px, theme, a):
    """One pixel of the picture as the board shows it: mixed with the page colour, a = strength 0..1."""
    B = _rgb(THEMES[theme]["bg"])
    return [B[k] * (1 - a) + px[k] * a for k in range(3)]


def backdrop_strength(pixels, theme, want):
    """The app's rule (backdrop.js strength): the highest strength in per cent, at most want, at which every pixel of
    the faded picture keeps 4.5:1 against the text colours and 1.2:1 against the faint line, on the page's side of it."""
    T = THEMES[theme]
    texts = [lum(_rgb(h)) for h in T["text"]]
    Ll = lum(_rgb(T["line"]))
    side = (lum(_rgb(T["bg"])) > Ll) - (lum(_rgb(T["bg"])) < Ll)

    def ok(a):
        for px in pixels:
            L = lum(faded(px, theme, a))
            if any(contrast(L, t) < 4.5 for t in texts) or contrast(L, Ll) < 1.2 or ((L > Ll) - (L < Ll)) != side:
                return False
        return True

    for p in range(min(BG_HI, max(0, int(want))), 0, -1):
        if ok(p / 100):
            return p
    return 0


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def b64(b):
    return base64.b64encode(b).decode()


def b64d(s):
    if not isinstance(s, str) or not B64.match(s):
        raise PackError("bad base64")
    try:
        return base64.b64decode(s, validate=True)
    except binascii.Error:
        raise PackError("bad base64")


def dumps(obj):
    """The exact bytes that get signed: compact JSON, UTF-8, no escapes for Icelandic letters."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


# ---------------------------------------------------------------- keys

def signer_key(kid):
    if not SIGNER_KID.match(kid):
        raise PackError(f"content signer kid must look like k1, k2: {kid}")
    return P.KEYS / f"content-{kid}.pem"


def root_key(kid):
    if not ROOT_KID.match(kid):
        raise PackError(f"root kid must look like r1, r2: {kid}")
    return P.KEYS / f"root-{kid}.pem"


def gen_key(path: Path):
    """New P-256 private key, mode 600, in a git-ignored folder. Refuses to overwrite."""
    if path.exists():
        raise PackError(f"{path.name} already exists: never overwrite a key")
    path.parent.mkdir(mode=0o700, exist_ok=True)
    gi = path.parent / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n")
    subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(path)], check=True)
    path.chmod(0o600)
    return path


def spki_b64(key: Path):
    """Public key (SubjectPublicKeyInfo DER, base64) of a private key file: what WebCrypto imports as 'spki'."""
    if not key.exists():
        raise PackError(f"private key {key} not found")
    der = subprocess.run(["openssl", "ec", "-in", str(key), "-pubout", "-outform", "DER"],
                         check=True, capture_output=True).stdout
    return b64(der)


def _der_to_raw(der):
    """ECDSA DER signature -> 64-byte r||s, the form WebCrypto verifies."""
    assert der[0] == 0x30
    i = 2 if der[1] < 0x80 else 2 + (der[1] & 0x7F)
    out = b""
    for _ in range(2):
        assert der[i] == 0x02
        n = der[i + 1]
        v = der[i + 2:i + 2 + n].lstrip(b"\x00")
        out += v.rjust(32, b"\x00")
        i += 2 + n
    return out


def _raw_to_der(sig):
    def der_int(x):
        b = x.to_bytes(33, "big").lstrip(b"\x00") or b"\x00"
        b = b"\x00" + b if b[0] & 0x80 else b
        return b"\x02" + bytes([len(b)]) + b
    body = der_int(int.from_bytes(sig[:32], "big")) + der_int(int.from_bytes(sig[32:], "big"))
    return b"\x30" + bytes([len(body)]) + body


def sign(payload: bytes, key: Path) -> bytes:
    if not key.exists():
        raise PackError(f"private key {key} not found")
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "p"
        f.write_bytes(payload)
        der = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key), str(f)],
                             check=True, capture_output=True).stdout
    return _der_to_raw(der)


def verify(payload: bytes, sig: bytes, spki: str) -> bool:
    """Check a raw r||s signature with a base64 SPKI public key, as the app does with WebCrypto."""
    if len(sig) != 64:
        return False
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "p").write_bytes(payload)
        (d / "s").write_bytes(_raw_to_der(sig))
        (d / "k.der").write_bytes(b64d(spki))
        r = subprocess.run(["openssl", "pkey", "-pubin", "-inform", "DER", "-in", str(d / "k.der"),
                            "-out", str(d / "k.pem")], capture_output=True)
        if r.returncode:
            return False
        r = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(d / "k.pem"), "-signature", str(d / "s"),
                            str(d / "p")], capture_output=True)
        return r.returncode == 0


def is_p256_spki(spki: str) -> bool:
    """True if spki imports as a P-256 public key (what WebCrypto importKey('spki', …, P-256) accepts)."""
    try:
        der = b64d(spki)
    except PackError:
        return False
    # P-256 SPKI is always 91 bytes and starts with the id-ecPublicKey + prime256v1 header
    if len(der) != 91 or not der.startswith(bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")):
        return False
    with tempfile.TemporaryDirectory() as d:     # the point must be on the curve
        (Path(d) / "k").write_bytes(der)
        r = subprocess.run(["openssl", "pkey", "-pubin", "-inform", "DER", "-in", str(Path(d) / "k"), "-noout"],
                           capture_output=True)
    return r.returncode == 0


# ---------------------------------------------------------------- key chain

def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_app_keys():
    """What the app is built with (maintainer/app-keys.json mirrors it):
    {"roots": {rN: spki}, "genesis": {"epoch": e, "seq": n, "rseq": r, "keys": [{"kid": kN, "pub": spki}]}}
    rseq is the seq of the last root set the genesis already includes (0 if none).
    A release that raises epoch makes every device drop what it learnt and start from that genesis."""
    if not P.APPKEYS.exists():
        raise PackError(f"{P.APPKEYS} missing")
    a = read_json(P.APPKEYS)
    _fields(a, {"roots": dict, "genesis": dict}, {}, "app-keys.json")
    if not all(ROOT_KID.match(k) and isinstance(v, str) and is_p256_spki(v) for k, v in a["roots"].items()):
        raise PackError("app-keys.json roots: {rN: P-256 spki}")
    g = a["genesis"]
    _fields(g, {"epoch": int, "seq": int, "rseq": int, "keys": list}, {}, "genesis")
    check_keyset(g["keys"], "genesis.keys")
    if not 0 <= g["rseq"] <= g["seq"]:
        raise PackError("genesis: 0 <= rseq <= seq")
    return a


def check_keyset(keys, where):
    if not isinstance(keys, list) or not 1 <= len(keys) <= MAX_KEYS:
        raise PackError(f"{where}: 1..{MAX_KEYS} keys")
    kids, pubs = set(), set()
    for i, k in enumerate(keys):
        _fields(k, {"kid": str, "pub": str}, {}, f"{where}[{i}]")
        if not SIGNER_KID.match(k["kid"]) or k["kid"] in kids:
            raise PackError(f"{where}[{i}].kid")
        if not is_p256_spki(k["pub"]) or k["pub"] in pubs:
            raise PackError(f"{where}[{i}].pub: a P-256 SPKI, each key once")
        kids.add(k["kid"])
        pubs.add(k["pub"])


def check_entry_payload(m):
    """One chain entry's payload, strict. add: {format, seq, issued, op, key, replaces?}; set: {format, seq, issued,
    op, keys}. Returns it."""
    if not isinstance(m, dict) or m.get("op") not in ("add", "set"):
        raise PackError("entry: op must be add or set")
    if m["op"] == "add":
        _fields(m, {"format": int, "seq": int, "issued": str, "op": str, "key": dict}, {"replaces": str}, "add")
        _fields(m["key"], {"kid": str, "pub": str}, {}, "add.key")
        if not SIGNER_KID.match(m["key"]["kid"]) or not is_p256_spki(m["key"]["pub"]):
            raise PackError("add.key: kid kN and a P-256 SPKI")
        if "replaces" in m and not SIGNER_KID.match(m["replaces"]):
            raise PackError("add.replaces")
    else:
        _fields(m, {"format": int, "seq": int, "issued": str, "op": str, "keys": list}, {}, "set")
        check_keyset(m["keys"], "set.keys")
    if m["format"] != 1 or m["seq"] < 1 or not TS.match(m["issued"]):
        raise PackError("entry: format 1, seq >= 1, issued UTC")
    return m


def open_entry(e):
    """Chain entry envelope {payload, sigs: [{kid, sig}]} -> (payload dict, payload bytes, [(kid, sig bytes)]).
    Checks the shape only; which signatures count is the client's decision (verify.Client)."""
    _fields(e, {"payload": str, "sigs": list}, {}, "entry")
    if not 1 <= len(e["sigs"]) <= MAX_SIGS:
        raise PackError(f"entry: 1..{MAX_SIGS} sigs")
    sigs, seen = [], set()
    for i, s in enumerate(e["sigs"]):
        _fields(s, {"kid": str, "sig": str}, {}, f"sigs[{i}]")
        if not (SIGNER_KID.match(s["kid"]) or ROOT_KID.match(s["kid"])) or s["kid"] in seen:
            raise PackError(f"sigs[{i}].kid")
        sig = b64d(s["sig"])
        if len(sig) != 64:
            raise PackError(f"sigs[{i}].sig: 64 bytes")
        seen.add(s["kid"])
        sigs.append((s["kid"], sig))
    pay = b64d(e["payload"])
    try:
        m = json.loads(pay.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise PackError("entry payload is not UTF-8 JSON")
    return check_entry_payload(m), pay, sigs


def read_chain(path: Path):
    """keys.json -> list of entries ({"format": 1, "chain": [...]}); an empty chain if the file is missing."""
    if not path.exists():
        return []
    c = read_json(path)
    _fields(c, {"format": int, "chain": list}, {}, "keys.json")
    if c["format"] != 1:
        raise PackError("keys.json format must be 1")
    return c["chain"]
