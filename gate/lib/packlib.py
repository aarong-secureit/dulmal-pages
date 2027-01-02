r"""Shared rules for content packs and keys: strict validation, hashing, signing and checking (content keys: ECDSA
P-256; root keys: SSH Ed25519, signatures in ssh-keygen's SSHSIG form).

The app (src/packs.js and src/verify.js) applies the same rules again when it downloads; these are the build-side copy, so a bad pack or list is caught before it is signed or published.
Keep the two in step: README.md "Client rules" is the contract. Patterns end in \Z, not $ (Python's $ also matches
before a final newline, JavaScript's does not), and text lengths count UTF-16 units like JavaScript's .length (jslen).

Signing uses the openssl and ssh-keygen command lines (no Python packages needed, runs under python3 -I).
"""
import base64, binascii, calendar, getpass, hashlib, json, os, re, subprocess, tempfile, uuid
from pathlib import Path

import paths as P

CID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}\Z")
QID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
TS = re.compile(r"^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")   # UTC, second precision; compared as strings
EV = re.compile(r"^20\d\d-(0[1-9]|1[0-2])\Z")
# Puzzle text: Latin letters with their accents, digits, spaces and ordinary signs only; no other alphabets, whose letters can pass for
# ours. The same rule serves both editions, as the app's one PTXT does (src/packs.js). LETTERS are those that can be spots to find; any
# other letter has no key and the game fills it in from the start. Apps up to 0.2.10 refuse a pack that holds one of LATIN or ‘°%&/+.
LETTERS = "A-Za-zÁÐÉÍÓÚÝÞÆÖáðéíóúýþæö"
LATIN = "À-ÖØ-öø-žǍ-ǜȘ-țḀ-ỿʻʼ"
TXT = re.compile(rf"^[{LETTERS}{LATIN}0-9 .,;:!?\-–—()„“”\"'‘’…°%&/+]+\Z")
PLAIN = re.compile(r"^[^\x00-\x1f\x7f<>]*\Z")      # other text: no control characters, no angle brackets
HEX64 = re.compile(r"^[0-9a-f]{64}\Z")
B64 = re.compile(r"^[A-Za-z0-9+/]*={0,2}\Z")
SIGNER_KID = re.compile(r"^k[0-9]{1,6}\Z")          # content keys: k1, k2, ...
ROOT_KID = re.compile(r"^r[0-9]{1,6}\Z")            # root keys: r1, r2, ...

MAX_PACK_JSON = 256 * 1024
MAX_MP3 = 400 * 1024
# Collection backdrops (src/backdrop.js): one JPEG per collection with field bg, exactly BG_SIZE square
MAX_JPG = 200 * 1024
BG_SIZE = 1080
BG_LO, BG_HI = 5, 40          # bg: the strength asked for, in per cent
MAX_BG = 64                   # backdrops in one pack
# Hidden pictures (src/backdrop.js): one JPEG per collection with "pic": true, exactly PIC_W x PIC_H, shown at full
# strength under the calendar's day tiles of a monthly event and uncovered one solved day at a time
MAX_PIC_JPG = 240 * 1024
PIC_W, PIC_H = 1400, 1000
# An adventure's map picture (same file name, <collection id>.pic.jpg) is square: it covers the map screen whatever
# its shape, held by its lower left corner (an upright phone shows the left half, one on its side the bottom half)
ADV_PIC_W, ADV_PIC_H = 1400, 1400
MAX_PIC = 20                  # hidden pictures in one pack
# A pack's own picture (src/cm.js): a small JPEG behind the pack's square in the content manager, under a dark veil and the pack's name.
# It is no file of the pack: the signed list names it (cover) and it is served as covers/<pack id>-<start of its SHA-256>.jpg
MAX_COVER = 40 * 1024
COVER_W, COVER_H = 480, 360
MAX_PACK = 48 * 1024 * 1024    # all of one pack's files together (the app refuses a list naming a bigger pack)
MAX_PACKS = 200
FEB_DAYS = 30        # puzzles in February's calendar: whatever a phone's calendar may show
MAX_GONE = 2000   # ids a list may take down (the app's PK_MAXGONE)
MAX_KEYS = 2          # content keys in the set at one time
MAX_SIGS = 3          # signatures on one chain entry

COL_REQ = {"id": str, "name": str, "en": str, "d": str, "ed": str, "beta": bool}
COL_OPT = {"ev": str, "cal": str, "ecal": str, "bg": int, "pic": bool, "adv": dict, "series": str, "no": int}
# The region of a collection (the maintainer, 2027-01-02; docs/superpowers/specs/2027-01-02-region-overrides-design.md): "region": "en-AU", the full code of where its content is from, when that is another region of the
# pack's language than the pack's own. A collection is the smallest thing that has one. It is only a label: content of a language is added to, never laid over, so nothing is chosen or left out by it. Never -GLOBAL.
# Only in content v2: the rules of content/v1 (validate_pack without lang) refuse it, since the games that read v1 would refuse the pack
REGIONAL = re.compile(r"^[a-z0-9]{2,3}(?:-[A-Z][a-z]{3})?-[A-Z0-9]{2,3}\Z")


def region_ok(r, lang):
    """Is r the full code of a region of the language of lang (a code, with a region or without)?"""
    return isinstance(r, str) and bool(REGIONAL.match(r)) and r.split("-")[0] == str(lang).split("-")[0]
Q_REQ = {"id": str, "c": str, "t": str, "s": str, "e": str}
Q_OPT = {"fx": bool, "lad": bool, "on": str, "hol": dict}
# The day a calendar's puzzle belongs to: the forms the app's src/holiday.js reads (README, "Holidays")
ON = re.compile(r"^(?:(?:[1-9]|[12][0-9]|3[01])|(?:mon|tue|wed|thu|fri|sat|sun)@(?:[1-9]|[12][0-9]|3[01])|(?:easter|advent|solstice|equinox)(?:[+-][1-9][0-9]?)?|20[0-9]{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])(?: 20[0-9]{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])){0,29})\Z")
MAX_SPOTS = 200   # letters in one puzzle, spots to fill: the longest a quote may be (content-src/en/README.md)
LIMITS = {"name": 40, "en": 40, "d": 120, "ed": 120, "cal": 240, "ecal": 240, "t": 320, "s": 500, "e": 400}
# Weekly verses (src/verse.js) in a verse pack (kind "verse"): pack.json carries "vs" and no collections or puzzles,
# and is the pack's only file. w (optional) ties a stanza to a week: that week's Sunday (UTC); several may share one.
# Adventures (kind "adv"): one collection carries "adv": {"from": "MM-DD", "to": "MM-DD", "nodes": [...]}; the dates
# (no year, both days included; from after to wraps over the new year) are when it is open. Node n (1..N, N <= 33)
# is one puzzle of that collection; next lists the nodes it leads to (0..2, each higher than n; none: an end);
# prize (optional) pays coins, gems, stars and/or genies (3 free letters each) once, on the route the player takes. Every node is reachable from
# node 1, and at any number of steps from node 1 at most 3 nodes can be reached.
ADV_MAX = 33
ADV_WIDE = 3
# Prize schema ("ps" in adv): the version of the prize rules an adventure is written for. ADV_PRIZES[v]: the kinds
# that version knows and their highest amounts. To retire a kind or change what it gives: raise ADV_PS, add the new
# version's list here, and in src/adv.js the same list (PRIZES) and the step that exchanges an old prize for a new one
# (PRIZE_UP), so packs written for the old version keep working. Never reuse a retired kind's name. New packs are
# always written for ADV_PS; a published pack for an older version still verifies.
ADV_PS = 1
ADV_PRIZES = {1: {"coins": 500, "gems": 20, "stars": 30, "genie": 3}}
ADV_PRIZE = ADV_PRIZES[ADV_PS]
MONTHDAY = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\Z")
VS_REQ = {"id": str, "work": str, "by": str, "st": int, "src": str, "text": list}
VS_OPT = {"w": str}
VS_MAX = 520
VSID = re.compile(r"^[0-9a-f]{8}\Z")
WEEK = re.compile(r"^20\d\d-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\Z")
VSRC = re.compile(r'^https://[a-z0-9.-]+/[^\s"<>]{0,180}\Z')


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


def base_ids(E=None):
    """Collection and puzzle ids built into one edition of the app (paths.Edition; none given: the Icelandic one),
    from src/content/*.json, or src/content/en/*.json for the English edition. Each edition has its own: a pack is
    checked against the built-in content of the edition whose list carries it."""
    E = E or P.IS
    if not (E.BASE_COLS.exists() and E.BASE_Q.exists()):
        raise PackError(f"no built-in content ids: {E.BASE_COLS} and {E.BASE_Q} are missing")
    cols = _ids_in(json.loads(E.BASE_COLS.read_text(encoding="utf-8")))
    q = _ids_in(json.loads(E.BASE_Q.read_text(encoding="utf-8")))
    cols = {c for c in cols if CID.match(c)}
    q = {x for x in q if QID.match(x)}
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
            if k in limits and not (0 < jslen(v) <= limits[k]):
                raise PackError(f"{where}.{k}: length 1..{limits[k]}")
            if not PLAIN.match(v):
                raise PackError(f"{where}.{k}: forbidden characters")


def validate_verses(vs):
    """The stanzas of a verse pack, strict (the app's vsCheck in src/packs.js)."""
    import datetime
    if not 1 <= len(vs) <= VS_MAX:
        raise PackError(f"vs: 1..{VS_MAX} stanzas")
    ids = set()
    for i, v in enumerate(vs):
        _fields(v, VS_REQ, VS_OPT, f"vs[{i}]", limits={})
        if "w" in v:
            try:
                d = datetime.date.fromisoformat(v["w"]) if WEEK.match(v["w"]) else None
            except ValueError:
                d = None
            if not d or d.isoformat() != v["w"] or d.weekday() != 6:
                raise PackError(f"vs[{i}].w: the Sunday a week starts, YYYY-MM-DD, or leave it out")
        if not VSID.match(v["id"]) or v["id"] in ids:
            raise PackError(f"vs[{i}].id: 8 hex digits, unique")
        if not (0 < jslen(v["work"]) <= 60 and TXT.match(v["work"])) or not (jslen(v["by"]) <= 60 and (not v["by"] or TXT.match(v["by"]))):
            raise PackError(f"vs[{i}]: work 1..60 and by 0..60 characters, letters and ordinary punctuation")
        if not 0 <= v["st"] <= 999 or not VSRC.match(v["src"]):
            raise PackError(f"vs[{i}]: st 0..999, src an https link")
        t = v["text"]
        if not (4 <= len(t) <= 10 and all(isinstance(x, str) and 0 < jslen(x) <= 60 and TXT.match(x) for x in t)
                and jslen(" ".join(t)) <= 330 and re.search(f"[{LETTERS}]", " ".join(t))):
            raise PackError(f"vs[{i}].text: 4..10 lines of 1..60 characters, 330 in all")
        ids.add(v["id"])


def _monthday(s):
    import datetime
    if not isinstance(s, str) or not MONTHDAY.match(s):
        return False
    try:
        datetime.date(2024, int(s[:2]), int(s[3:]))   # a leap year: 02-29 is a real day
    except ValueError:
        return False
    return True


def adv_depths(nodes):
    """For each node number, every step count at which it can be reached from node 1."""
    dep = {1: {0}}
    for nd in nodes:
        for x in nd["next"]:
            dep.setdefault(x, set()).update(d + 1 for d in dep.get(nd["n"], ()))
    return dep


def validate_adv(a, col_id, qids, where):
    """An adventure (the app's advCheck in src/adv.js). qids: the puzzle ids of its collection, in pack order."""
    _fields(a, {"ps": int, "from": str, "to": str, "nodes": list}, {}, where, limits={})
    known = ADV_PRIZES.get(a["ps"])
    if not known:
        raise PackError(f"{where}.ps: a prize schema this kit knows ({ADV_PS} now)")
    if not _monthday(a["from"]) or not _monthday(a["to"]):
        raise PackError(f"{where}: from and to are month-day, MM-DD")
    nodes = a["nodes"]
    if not 2 <= len(nodes) <= ADV_MAX:
        raise PackError(f"{where}.nodes: 2..{ADV_MAX} nodes")
    if len(nodes) != len(qids):
        raise PackError(f"{where}.nodes: one node per puzzle of the collection ({len(qids)} puzzles)")
    N, used = len(nodes), set()
    for i, nd in enumerate(nodes):
        w = f"{where}.nodes[{i}]"
        _fields(nd, {"n": int, "q": str, "next": list}, {"prize": dict}, w, limits={})
        if nd["n"] != i + 1:
            raise PackError(f"{w}.n: nodes are numbered 1..{N} in order")
        if nd["q"] not in qids or nd["q"] in used:
            raise PackError(f"{w}.q: a puzzle of collection {col_id}, each used once")
        used.add(nd["q"])
        nx = nd["next"]
        if (len(nx) > 2 or len(set(nx)) != len(nx)
                or any(type(x) is not int or not nd["n"] < x <= N for x in nx)):
            raise PackError(f"{w}.next: at most 2 different nodes, each numbered higher than {nd['n']} and at most {N}")
        if "prize" in nd:
            pz = nd["prize"]
            _fields(pz, {}, {k: int for k in known}, f"{w}.prize", limits={})
            if not pz or any(not 1 <= v <= known[k] for k, v in pz.items()):
                raise PackError(f"{w}.prize: coins 1..500, gems 1..20, stars 1..30, genie 1..3 (any of them)")
    dep = adv_depths(nodes)
    lost = [n for n in range(2, N + 1) if n not in dep]
    if lost:
        raise PackError(f"{where}: nodes {lost} cannot be reached from node 1")
    wide = {}
    for n, ds in dep.items():
        for d in ds:
            wide.setdefault(d, set()).add(n)
    for d, ns in sorted(wide.items()):
        if len(ns) > ADV_WIDE:
            raise PackError(f"{where}: {len(ns)} nodes {sorted(ns)} at {d} steps from node 1 (at most {ADV_WIDE})")


def validate_pack(p, base_cols, base_q, warn=True, lang=None):
    """p: parsed pack.json. base_cols/base_q: ids already in the game (built-in content). A verse pack has "vs" and no
    collections or puzzles; any other pack has no "vs". lang: the pack's language, where its collections may say their region (content v2, and a pack as it is built)."""
    _fields(p, {"format": int, "pack": str, "v": int, "ts": str, "cols": list, "q": list}, {"vs": list}, "pack")
    if "vs" in p:
        if p["cols"] or p["q"]:
            raise PackError("a verse pack has no collections or puzzles")
        if not TS.match(p["ts"]) or p["format"] != 1 or not CID.match(p["pack"]) or not (1 <= p["v"] <= 9999):
            raise PackError("pack format, id, version or ts")
        validate_verses(p["vs"])
        return p
    if not TS.match(p["ts"]):
        raise PackError("pack.ts must be UTC like 2027-01-01T00:00:00Z")
    if p["format"] != 1:
        raise PackError("pack.format must be 1")
    if not CID.match(p["pack"]) or not (1 <= p["v"] <= 9999):
        raise PackError("pack id or version")
    cols = {}
    for i, c in enumerate(p["cols"]):
        _fields(c, COL_REQ, {**COL_OPT, **({"region": str} if lang else {})}, f"cols[{i}]")
        if "region" in c and not region_ok(c["region"], lang):
            raise PackError(f"cols[{i}].region: the full code of a region of the pack's own language, as en-AU; never -GLOBAL")
        if not CID.match(c["id"]) or c["id"] in cols:
            raise PackError(f"cols[{i}].id")
        if "ev" in c and (not EV.match(c["ev"]) or c["beta"]):
            raise PackError(f"cols[{i}].ev")
        if ("series" in c or "no" in c) and (not re.fullmatch(r"[a-z]{2,20}", c.get("series", "")) or not 1 <= c.get("no", 0) <= 999
                                             or c["beta"] or "ev" in c or "adv" in c):
            raise PackError(f"cols[{i}].series, .no: a key of 2..20 letters a-z and a number 1..999, both or neither; not an event, an adventure or beta")
        if "bg" in c and not BG_LO <= c["bg"] <= BG_HI:
            raise PackError(f"cols[{i}].bg: backdrop strength {BG_LO}..{BG_HI} (per cent)")
        if "pic" in c and c["pic"] is not True:
            raise PackError(f"cols[{i}].pic: true, or leave it out")
        if "adv" in c and ("ev" in c or c["beta"] or not c.get("pic")):
            raise PackError(f"cols[{i}].adv: an adventure is not an event or beta, and needs its map picture (pic: true)")
        cols[c["id"]] = c
    if not p["q"] or len(p["q"]) > 2000:
        raise PackError("q: 1..2000 puzzles")
    seen = set()
    for i, q in enumerate(p["q"]):
        _fields(q, Q_REQ, Q_OPT, f"q[{i}]")
        # s: the source, then an interesting fact, then that in the helping language, with | between (README, "pack.json")
        sp = q["s"].split("|")
        if len(sp) > 3 or not all(x.strip() for x in sp) or len(sp[0].strip()) > 160:
            raise PackError(f"q[{i}].s: a source of at most 160 characters, and at most two more parts after |, none empty")
        if len(re.findall(f"[{LETTERS}]", q["t"])) > MAX_SPOTS:
            raise PackError(f"q[{i}].t: more than {MAX_SPOTS} letters")
        if not TXT.match(q["t"]) or not re.search(f"[{LETTERS}]", q["t"]):
            raise PackError(f"q[{i}].t: letters and ordinary punctuation only")
        if not QID.match(q["id"]) or q["id"] in seen:   # an id already in the game replaces that puzzle (newest wins)
            raise PackError(f"q[{i}].id: bad or duplicate")
        if not CID.match(q["c"]):
            raise PackError(f"q[{i}].c")
        if "on" in q and (not ON.match(q["on"]) or q.get("fx") or "ev" not in cols.get(q["c"], {})):
            raise PackError(f"q[{i}].on: the rule for its day (README: Holidays), only in a calendar and never beside fx")
        if "hol" in q:
            _fields(q["hol"], {"is": str, "en": str}, {}, f"q[{i}].hol", {"is": 40, "en": 40})
            if "ev" not in cols.get(q["c"], {}):
                raise PackError(f"q[{i}].hol: only in a calendar")
        if q["c"] not in cols and warn:
            # The game still takes it if that collection is already there, and skips it if not; warn the author
            print(f"warning: q[{i}] ({q['id']}): collection {q['c']} is not in this pack's cols"
                  + ("" if q["c"] in base_cols else " and not built in: players without it will not get this puzzle"))
        if not q["id"].startswith(q["c"] + "-"):
            raise PackError(f"q[{i}].id must start with its collection id")
        seen.add(q["id"])
    advs = [c for c in cols.values() if "adv" in c]
    if advs:
        if len(p["cols"]) != 1:
            raise PackError("an adventure pack carries exactly one collection, the adventure")
        validate_adv(advs[0]["adv"], advs[0]["id"], [q["id"] for q in p["q"] if q["c"] == advs[0]["id"]], "cols[0].adv")
        if any(q["c"] != advs[0]["id"] or q["id"] in base_q for q in p["q"]) or advs[0]["id"] in base_cols:
            raise PackError("an adventure pack carries only the adventure's own new puzzles, in a new collection")
    for c in cols.values():
        n = sum(1 for q in p["q"] if q["c"] == c["id"])
        if "ev" in c:
            y, m = map(int, c["ev"].split("-"))
            if n != calendar.monthrange(2028, m)[1] and not (m == 2 and n == FEB_DAYS):
                raise PackError(f"event {c['ev']} needs one puzzle per day (February: {FEB_DAYS}; 29 in packs from before 2026-12-27)")
    return p


def cal_year(ev):
    """"A" or "B": the year a calendar is for (README, "Year A and Year B"). Odd years are A, even ones B."""
    return "A" if int(ev[:4]) % 2 else "B"


def jslen(s):
    """Length as JavaScript counts it (UTF-16 code units): a character outside the BMP, such as an emoji, is 2."""
    return len(s.encode("utf-16-le")) // 2


def strip_id3(b):
    """MP3 bytes without ID3v2 tags at the start or an ID3v1 tag at the end. Tags can carry names, comments and
    pictures from whoever made the file; a pack ships only the audio frames."""
    while b[:3] == b"ID3" and len(b) >= 10:
        sz = b[6:10]
        if any(x & 0x80 for x in sz):
            raise PackError("mp3: broken ID3 header")
        n = 10 + (sz[0] << 21 | sz[1] << 14 | sz[2] << 7 | sz[3]) + (10 if b[5] & 0x10 else 0)   # 0x10: footer
        if n > len(b):
            raise PackError("mp3: ID3 tag longer than the file")
        b = b[n:]
    if len(b) >= 128 and b[-128:-125] == b"TAG":
        b = b[:-128]
    return b


def check_mp3(b):
    if not (0 < len(b) <= MAX_MP3):
        raise PackError("mp3 size")
    if not (b[:3] == b"ID3" or (b[0] == 0xFF and (b[1] & 0xE0) == 0xE0)):
        raise PackError("not an mp3")


def pack_count(p):
    """n in the list: puzzles, or stanzas for a verse pack."""
    return len(p["vs"]) if "vs" in p else len(p["q"])


def pack_files(p):
    """The file names of a pack, in list order: pack.json, the audio in puzzle order, the backdrops in collection
    order, then the hidden pictures in collection order."""
    bgs = [f"{c['id']}.jpg" for c in p["cols"] if "bg" in c]
    pics = [f"{c['id']}.pic.jpg" for c in p["cols"] if c.get("pic")]
    if len(bgs) > MAX_BG:
        raise PackError(f"at most {MAX_BG} backdrops in one pack")
    if len(pics) > MAX_PIC:
        raise PackError(f"at most {MAX_PIC} hidden pictures in one pack")
    return ["pack.json"] + [f"{q['id']}.mp3" for q in p["q"]] + bgs + pics


_JPG_SEG = {0xE0, 0xDB, 0xC4, 0xC0, 0xC2, 0xDD}


def check_jpeg(b, size=(BG_SIZE, BG_SIZE), cap=MAX_JPG, what="backdrop"):
    """Same as the app's jpegInfo: baseline or progressive JPEG, exactly size (w, h), 8-bit grey or YCbCr, no metadata
    (only JFIF header, tables, frame and restart segments before the image data), nothing after the end marker."""
    n = len(b)
    if not (64 <= n <= cap) or b[:2] != b"\xff\xd8" or b[-2:] != b"\xff\xd9":
        raise PackError(f"{what}: not a JPEG, or too big")
    i, sof, w, h = 2, 0, 0, 0
    while True:
        if i + 4 > n or b[i] != 0xFF:
            raise PackError(f"{what}: broken JPEG")
        m = b[i + 1]
        if m == 0xDA:
            break
        if m not in _JPG_SEG:
            raise PackError(f"{what}: JPEG segment {m:#04x} not allowed (metadata? use make_pack.py, it strips it)")
        ln = (b[i + 2] << 8) | b[i + 3]
        if ln < 2 or i + 2 + ln > n:
            raise PackError(f"{what}: broken JPEG")
        if m in (0xC0, 0xC2):
            if ln < 8 or b[i + 4] != 8 or b[i + 9] not in (1, 3):
                raise PackError(f"{what}: 8-bit grey or colour JPEG only")
            h, w, sof = (b[i + 5] << 8) | b[i + 6], (b[i + 7] << 8) | b[i + 8], sof + 1
        i += 2 + ln
    if sof != 1 or (w, h) != tuple(size):
        raise PackError(f"{what}: must be {size[0]}x{size[1]} (it is {w}x{h})")


def pic_size(adv=False):
    return (ADV_PIC_W, ADV_PIC_H) if adv else (PIC_W, PIC_H)


def check_pic(b, adv=False):
    """A hidden picture: the same JPEG rules as a backdrop, PIC_W x PIC_H (an adventure's map picture: ADV_PIC_W x
    ADV_PIC_H), at most MAX_PIC_JPG."""
    check_jpeg(b, pic_size(adv), MAX_PIC_JPG, "adventure map picture" if adv else "hidden picture")


def cover_file(pid, sha):
    """Where a pack's picture is served, under the edition's content folder. A new picture is a new name."""
    return f"covers/{pid}-{sha[:16]}.jpg"


def check_cover(b):
    """A pack's picture: the same JPEG rules as a backdrop, COVER_W x COVER_H, at most MAX_COVER."""
    check_jpeg(b, (COVER_W, COVER_H), MAX_COVER, "pack picture")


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
    """An offline OpenSSH private key file for root kid, if one is kept here (the self-test does). Normally there is
    none and the root key lives in an SSH agent (a password manager's, such as Bitwarden's)."""
    if not ROOT_KID.match(kid):
        raise PackError(f"root kid must look like r1, r2: {kid}")
    return P.KEYS / f"root-{kid}"


# Private keys are kept encrypted (PKCS#8, AES-256, passphrase). The passphrase is asked once per run and key file,
# or read from DULMAL_KEY_PASS (for scripts and the self-test); it reaches openssl through its environment, never its
# command line. Older keys without a passphrase still work: keys.py protect encrypts one in place.
_PASS = {}
_PASS_ENV = "DULMAL_OPENSSL_PASS"
MIN_PASS = 12


def is_encrypted(key: Path):
    return Path(key).read_bytes()[:40].startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----")


def _ask_pass(key: Path, new=False):
    if os.environ.get("DULMAL_KEY_PASS"):
        return os.environ["DULMAL_KEY_PASS"]
    k = str(Path(key).resolve())
    if k in _PASS:
        return _PASS[k]
    if new:
        pw = getpass.getpass(f"New passphrase for {Path(key).name} (at least {MIN_PASS} characters): ")
        if len(pw) < MIN_PASS:
            raise PackError(f"passphrase shorter than {MIN_PASS} characters")
        if getpass.getpass("Again: ") != pw:
            raise PackError("the passphrases differ")
    else:
        pw = getpass.getpass(f"Passphrase for {Path(key).name}: ")
    _PASS[k] = pw
    return pw


def _openssl(args, key=None, new_pass=None, **kw):
    """Run openssl; with key (an encrypted private key it reads) or new_pass (a key file it writes encrypted), the
    passphrase goes in through the environment."""
    env = {k: v for k, v in os.environ.items() if k not in (_PASS_ENV, "DULMAL_KEY_PASS")}
    if key is not None and is_encrypted(key):
        env[_PASS_ENV] = _ask_pass(key)
        args = args[:2] + ["-passin", f"env:{_PASS_ENV}"] + args[2:]      # options before any file name
    if new_pass is not None:
        env[_PASS_ENV] = new_pass
        args = args[:2] + ["-aes-256-cbc", "-pass" if args[1] == "genpkey" else "-passout", f"env:{_PASS_ENV}"] + args[2:]
    # stdin closed: openssl must never fall back to asking on the terminal (the passphrase comes only from above)
    r = subprocess.run(args, env=env, capture_output=True, stdin=subprocess.DEVNULL, **kw)
    if r.returncode:
        enc = "encrypted" if key is not None and is_encrypted(key) else "not encrypted"
        raise PackError(f"openssl {args[1]} failed (key {enc}; wrong passphrase?): "
                        f"{r.stderr.decode(errors='replace').strip()[:1000]}")
    return r.stdout


def _key_dir(d: Path):
    d.mkdir(mode=0o700, exist_ok=True)
    d.chmod(0o700)                 # also a folder that was there before
    gi = d / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n")


def gen_key(path: Path, encrypt=True):
    """New P-256 private key, mode 600, in a git-ignored folder, encrypted with a passphrase unless encrypt=False.
    Refuses to overwrite. The file is created under umask 077, so it is never readable by others, not even briefly."""
    path = Path(path)
    if path.exists():
        raise PackError(f"{path.name} already exists: never overwrite a key")
    _key_dir(path.parent)
    old = os.umask(0o077)
    try:
        base = ["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(path)]
        _openssl(base, new_pass=_ask_pass(path, new=True) if encrypt else None)
    finally:
        os.umask(old)
    path.chmod(0o600)
    return path


def protect_key(path: Path):
    """Encrypt an existing unencrypted private key in place (same key, same public half)."""
    path = Path(path)
    if not path.exists():
        raise PackError(f"{path} not found")
    if is_encrypted(path):
        raise PackError(f"{path.name} is already encrypted")
    pub = spki_b64(path)
    tmp = path.with_name(path.name + ".new")
    old = os.umask(0o077)
    try:
        _openssl(["openssl", "pkey", "-in", str(path), "-out", str(tmp)], new_pass=_ask_pass(path, new=True))
    finally:
        os.umask(old)
    tmp.chmod(0o600)
    if spki_b64(tmp) != pub:
        tmp.unlink()
        raise PackError("the encrypted copy does not match: nothing changed")
    os.replace(tmp, path)
    return path


def spki_b64(key: Path):
    """Public key (SubjectPublicKeyInfo DER, base64) of a private key file: what WebCrypto imports as 'spki'."""
    if not key.exists():
        raise PackError(f"private key {key} not found")
    return b64(_openssl(["openssl", "pkey", "-in", str(key), "-pubout", "-outform", "DER"], key=key))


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
        der = _openssl(["openssl", "dgst", "-sha256", "-sign", str(key), str(f)], key=key)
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


# ---------------------------------------------------------------- root keys: SSH Ed25519, SSHSIG

# Root keys are "ssh-ed25519 <base64>" public lines (no comment). A root signs a chain entry with
#   ssh-keygen -Y sign -n dulmal-root -f <key> <payload file>
# which gives an SSHSIG blob (PROTOCOL.sshsig): "SSHSIG", version 1, the public key, the namespace, "" reserved,
# the hash ("sha512") and the signature; the key signs "SSHSIG" + string(namespace) + string("") + string("sha512")
# + string(sha512(payload)). A chain entry's root sig is that blob in base64 (the armour's body). The namespace keeps
# these signatures apart from any other use of the same key (git commits sign with "git").
ROOT_NS = b"dulmal-root"
ROOT_LINE = re.compile(r"^ssh-ed25519 [A-Za-z0-9+/]+={0,2}\Z")
MAX_ROOT_SIG = 1024
_ED_SPKI = bytes.fromhex("302a300506032b6570032100")


class _Rd:
    """SSH wire format reader: uint32 big-endian lengths, strict bounds."""
    def __init__(self, b):
        self.b, self.i = b, 0

    def raw(self, n):
        if n > len(self.b) - self.i:
            raise PackError("ssh: truncated")
        v = self.b[self.i:self.i + n]
        self.i += n
        return v

    def u32(self):
        return int.from_bytes(self.raw(4), "big")

    def str(self):
        return self.raw(self.u32())

    def end(self):
        return self.i == len(self.b)


def _sshstr(b):
    return len(b).to_bytes(4, "big") + b


def ssh_root(line):
    """"ssh-ed25519 <base64>" -> (wire blob, 32-byte public key). Raises PackError."""
    if not isinstance(line, str) or not ROOT_LINE.match(line):
        raise PackError("root key: a line \"ssh-ed25519 <base64>\" without a comment")
    blob = b64d(line.split(" ")[1])
    r = _Rd(blob)
    if r.str() != b"ssh-ed25519":
        raise PackError("root key: not ssh-ed25519")
    k = r.str()
    if len(k) != 32 or not r.end():
        raise PackError("root key: bad ssh-ed25519 blob")
    return blob, k


def is_root_line(line):
    try:
        ssh_root(line)
        return True
    except PackError:
        return False


def root_signed_data(payload: bytes) -> bytes:
    """What the root key's Ed25519 signature covers for payload (SSHSIG, namespace dulmal-root, sha512)."""
    return (b"SSHSIG" + _sshstr(ROOT_NS) + _sshstr(b"") + _sshstr(b"sha512")
            + _sshstr(hashlib.sha512(payload).digest()))


def root_verify(payload: bytes, sig: bytes, line: str) -> bool:
    """Check an SSHSIG blob over payload against root line, as the app does: exact key, namespace dulmal-root,
    sha512, ssh-ed25519, nothing extra. The Ed25519 check is openssl's (RFC 8032, strict)."""
    try:
        blob, k = ssh_root(line)
        if len(sig) > MAX_ROOT_SIG:
            return False
        r = _Rd(sig)
        if (r.raw(6) != b"SSHSIG" or r.u32() != 1 or r.str() != blob or r.str() != ROOT_NS or r.str() != b""
                or r.str() != b"sha512"):
            return False
        s = _Rd(r.str())
        if not r.end() or s.str() != b"ssh-ed25519":
            return False
        ed = s.str()
        if len(ed) != 64 or not s.end():
            return False
    except PackError:
        return False
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "m").write_bytes(root_signed_data(payload))
        (d / "s").write_bytes(ed)
        (d / "k").write_bytes(_ED_SPKI + k)
        r = subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER", "-inkey", str(d / "k"),
                            "-rawin", "-in", str(d / "m"), "-sigfile", str(d / "s")],
                           capture_output=True, stdin=subprocess.DEVNULL)
        return r.returncode == 0


def _unarmor(text):
    lines = text.strip().splitlines()
    if len(lines) < 3 or lines[0] != "-----BEGIN SSH SIGNATURE-----" or lines[-1] != "-----END SSH SIGNATURE-----":
        raise PackError("ssh-keygen gave no SSH signature")
    return b64d("".join(lines[1:-1]))


def root_sign(payload: bytes, line: str, key: Path = None) -> bytes:
    """SSHSIG over payload by root line. key: an OpenSSH private key file; without one, ssh-keygen asks the SSH agent
    (SSH_AUTH_SOCK) for the key whose public half is line, and the agent (Bitwarden) asks you to approve. The result
    is checked against line before it is returned."""
    ssh_root(line)
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        f = d / "payload"
        f.write_bytes(payload)
        if key is None:
            if not os.environ.get("SSH_AUTH_SOCK"):
                raise PackError("no SSH agent (SSH_AUTH_SOCK is not set): unlock Bitwarden with its SSH agent on, "
                                "or pass --root-key rN=PATH")
            key = d / "root.pub"
            key.write_text(line + "\n")
            print("signing with the root key in your SSH agent: approve it there (namespace dulmal-root)")
        elif not Path(key).exists():
            raise PackError(f"root key file {key} not found")
        r = subprocess.run(["ssh-keygen", "-Y", "sign", "-n", ROOT_NS.decode(), "-f", str(key), str(f)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if r.returncode:
            raise PackError(f"ssh-keygen -Y sign failed: {(r.stderr or r.stdout).strip()[-300:]}")
        sig = _unarmor((d / "payload.sig").read_text())
    if not root_verify(payload, sig, line):
        raise PackError("the root signature does not verify with the app's root key (wrong key?)")
    return sig


# ---------------------------------------------------------------- key chain

def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_app_keys():
    """What the app is built with (maintainer/app-keys.json mirrors it):
    {"roots": {rN: "ssh-ed25519 <base64>"}, "genesis": {"epoch": e, "seq": n, "rseq": r, "issued": ts, "keys": [{"kid": kN, "pub": spki}]}}
    rseq is the seq of the last root set the genesis already includes (0 if none). issued (optional, src/keys.js
    GENESIS_ISSUED): no updates.json issued before it counts, so an old list cannot come back after an epoch reset.
    A release that raises epoch makes every device drop what it learnt and start from that genesis."""
    if not P.APPKEYS.exists():
        raise PackError(f"{P.APPKEYS} missing")
    a = read_json(P.APPKEYS)
    _fields(a, {"roots": dict, "genesis": dict}, {}, "app-keys.json")
    if not a["roots"] or not all(ROOT_KID.match(k) and is_root_line(v) for k, v in a["roots"].items()):
        raise PackError('app-keys.json roots: {rN: "ssh-ed25519 <base64>"}')
    if len(set(a["roots"].values())) != len(a["roots"]):
        raise PackError("app-keys.json roots: each key once")
    g = a["genesis"]
    _fields(g, {"epoch": int, "seq": int, "rseq": int, "keys": list}, {"issued": str}, "genesis")
    if "issued" in g and not TS.match(g["issued"]):
        raise PackError("genesis.issued: YYYY-MM-DDTHH:MM:SSZ")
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
        if len(sig) != 64 if SIGNER_KID.match(s["kid"]) else not 0 < len(sig) <= MAX_ROOT_SIG:
            raise PackError(f"sigs[{i}].sig: 64 bytes (kN), an SSHSIG blob up to {MAX_ROOT_SIG} bytes (rN)")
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
