"""Content v2 (version 0.3.1 and later): all content of all languages as units, under content/v2/ on the server. Why it is so: docs/superpowers/specs/2026-12-29-content-v1-design.md;
what is new in v2, docs/superpowers/specs/2027-01-01-language-regions-design.md. Content v1 is Build 7's (0.3.0): it lies beside this one as it was signed last, and nothing here makes or changes it.

  python3 -I units.py make              # all of it, as it is now, into public/content/v2/ (not in git: it is made again from the sources). Not signed
  python3 -I units.py check             # the rules, on what the sources make now; and the index in the content repository, if there is one
  python3 -I units.py sign [--kid kN] [--offline]    # make, and the signed index.json. Asks for the content key's passphrase
  python3 -I units.py copy              # the signed index and all it names into repos/content (then: save it on the line)

Where it comes from:
  Icelandic and English: the game's own files (src/locales, src/profiles, src/content, public/audio, …), and their packs as make_pack.py builds them (packs/, en/packs/, the two catalogs)
  any other language:    lang/<code>/ (lang/README.md). Its calendars are packs too
  translations:          lang/<code>/puzzles.json, cut up so that each lies beside what it translates

  index.json    {"kid", "payload", "sig"}; the payload: {"format": 2, "kind": "index", "seq", "issued", "langs": [{"tag", "name", "list": FILE, "draft"?: [play | ui | tr], "over"?: [ui | tr]}], "refer": {"en-GLOBAL": "en-US"}, "gone"?: [ids taken down], "kept"?: [FILE of the index before]}
  a list        {"format": 1, "kind": "list", "tag", "units": [UNIT]}
  UNIT          {"u": its name and folder, "kind", "v", "ts", "to"?, "files": [{"k": text | to | sound | pics | cover, "to"?: language, + FILE}]}; a pack also "id", "name", "desc", "n", "ev"?, "series"?, "need"?, "soon"?
                "min"?: the oldest version of the game that can use it
  FILE          {"p": "<language>/<unit>/<what>-<16 of its SHA-256>.<json|bin|jpg>", "sha256", "size"}
  text of a pack        {"schema": 1, "tag", "pack", "to", "series"?, "cols", "q": without "e", "vs"?}
  text of ui, base, beside  {"schema": 1, "tag", "files": {"<code>/<name>.json": as in lang/}}
  to                    {"schema": 1, "tag": the language of the translations, "own"?: {puzzle: "e"}, and as lang/<code>/puzzles.json: "q", "lines", "cols", "verses"}
  .bin                  "DUL1", length of the head (4 bytes, little-endian), the head [[name, size], …] as JSON, the files. Sound of a pack: <puzzle>.mp3; of a base: <code>/audio/<puzzle>.mp3, <code>/letters/NN.mp3
over: what of it holds only what differs from the language's -GLOBAL, over which it lies (refer.py): its interface (ui), its translations (tr). Whoever takes it for that takes the -GLOBAL's too.
draft: what it is not whole for yet, so that no player is offered it for that (a tester is). For what lies over the -GLOBAL, that is what the -GLOBAL lacks. Only until it has been out once: new texts in the game take no language away
v goes up when anything of a unit but its other translations is otherwise than in the index signed last: by the catalog for a pack of make_pack.py, by itself for the rest.
The game applies the same rules (src/units.js, src/packs.js pkCheck): keep them in step.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os, hashlib, json, re, shutil, struct
import packlib as L
import paths as P
import refer as R
import verify as V

SRC = P.ROOT / "lang"
OUT = P.PUB / "v2"
SITE = P.ROOT / "repos" / "content"
SERIES = P.ROOT / "maintainer" / "series.json"
ABOUT = P.CONTENT_SRC / "modules.json"
REFER = P.CONTENT_SRC / "refer.json"                    # the languages that only point to another, as they are now: for a game that has not seen the signed list yet (src/trans.js)
HERE = P.CONTENT_SRC / "here.json"                      # which versions of Icelandic and English the app comes with, for the game to compare with the lists (src/files.js)
BUILT = {"is-IS": "is", "en-US": "en"}          # come with the game (src/builtin.js), and their short names: there, in the catalogs, and in a pack's names
SHORT = lambda t: BUILT.get(t, t)
TAG = r"[a-z0-9]{2,3}(?:-[A-Z][a-z]{3})?(?:-(?:[A-Z0-9]{2,3}|GLOBAL))?"
ISTAG, UNIT = re.compile(rf"^{TAG}\Z"), re.compile(r"^[A-Za-z0-9-]{1,48}\Z")
FILEP = re.compile(r"^([a-z0-9-]{2,12})/([A-Za-z0-9-]{1,48})/(text|to-([A-Za-z0-9-]{2,12})|sound-([1-9]\d{0,2})|pics|cover)-([0-9a-f]{16})\.(json|bin|jpg)\Z")
LISTP = re.compile(r"^([a-z0-9-]{2,12})/list-([0-9a-f]{16})\.json\Z")
PAGESP = re.compile(r"^pages-([0-9a-f]{16})\.json\Z")          # the Language Manager in every language: one file for all
MAX_PAGES = 1024 * 1024
SER = re.compile(r"^(cal-(0[1-9]|1[0-2])-[ab]|adv-[a-z0-9]{2,20})\Z")
VER = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,5}\Z")
HEX = re.compile(r"^[0-9a-f]{64}\Z")
PACKS = ("std", "event", "verse", "adv")
KINDS = (*PACKS, "ui", "base", "beside")
NEED = {"intro": "std", "start": "std", "learn": "std", "verse": "verse", "adventure": "adv"}      # what a pack can be needed for, and the kind that can be it
MB = 1024 * 1024
MOST = {"text": 3 * MB, "to": 3 * MB, "sound": 8 * MB, "pics": 24 * MB, "cover": L.MAX_COVER}      # bytes of one file
MAX_UNIT, MAX_UNITS, MAX_LANGS, MAX_LIST = 48 * MB, 1000, 200, 2 * MB
VERSION = ".".join(json.loads((P.ROOT / "version.json").read_text())["version"].split(".")[:2]) + ".0" if (P.ROOT / "version.json").exists() else ""
DRAFT = ("play", "ui", "tr")            # the three choices a language can be offered for: its puzzles, its interface, translations into it (src/langman.js)
EACH, EACH_MB = 50, 4 * MB              # recordings in one bundle, and what they may weigh together
PAIR = {"is": ("is-IS", "en-US"), "en": ("en-US", "is-IS")}                        # of the two catalogs: the puzzles, and what they come translated into


def fail(why):
    raise L.PackError(why)


def dump(j):
    return json.dumps(j, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def folder(tag):
    return tag.replace("-GLOBAL", "").lower()


def shared(tag):
    """The code of a language for everybody: every language has one, whole or a referral (refer.py)"""
    return R.lang(tag) + "-GLOBAL"


def file_of(tag, name):
    """lang/<tag>/<name>.json as it lies there, or None"""
    f = SRC / tag / f"{name}.json"
    return L.read_json(f) if f.is_file() else None


def own(tag, name):
    """The same, if it is the language's own and no referral"""
    j = file_of(tag, name)
    return None if R.is_referral(j) else j


LIES = (("ui", "interface"), ("tr", "puzzles"))          # what may lie over the -GLOBAL, and the file it is in


def over_of(tag):
    """What of a language lies over its -GLOBAL: some of ui, tr. Refused: a file of another kind that does, and one that is not right by refer.py (over another than its own -GLOBAL, a -GLOBAL that ends in it, …)"""
    d, out = SRC / tag, []
    for f in sorted(d.glob("*.json")) if d.is_dir() else ():
        j = L.read_json(f)
        if not R.is_over(j):
            continue
        k = next((k for k, n in LIES if n == f.stem), None)
        if not k:
            fail(f"lang/{tag}/{f.name}: only an interface and translations lie over another (\"over\"): content, letters and recordings are never laid over")
        try:
            R.whole(tag, lambda t: file_of(t, f.stem))
        except R.ReferError as e:
            fail(f"lang/{tag}/{f.name}: {e}")
        out.append(k)
    return [k for k, _ in LIES if k in out]


def beneath(tag, name):
    """(tag, file) of what a language's file lies over: the whole one at the end of its -GLOBAL's way. None when the file does not lie over anything"""
    return R.beneath(tag, lambda t: file_of(t, name)) if R.is_over(file_of(tag, name)) else None


def referrals():
    """{language: the one it points to, for what it has not itself}, from every file in lang/ that only points to another. All that a language has of them point to one and the same. That one may point on: each file is followed here to
    where it is whole, and the signed list has the pointers as they are, for two files of a language can end in two places (GLOBAL > 1s-2S, which has an interface of its own, > 1s-1S, where its puzzles are)"""
    out = {}
    for d in sorted(x for x in SRC.iterdir() if x.is_dir()) if SRC.is_dir() else ():
        for f in sorted(d.glob("*.json")):
            j = L.read_json(f)
            if not R.is_referral(j):
                continue
            try:
                R.whole(d.name, lambda t: file_of(t, f.stem))
            except R.ReferError as e:
                fail(f"lang/{d.name}/{f.name}: {e}")
            to = j["refer"]
            if out.setdefault(d.name, to) != to:
                fail(f"lang/{d.name}/: its files refer to {out[d.name]} and to {to}: it is to be one")
    return out


def way_of(tag, refer):
    """A language, the one it points to, the one that points to, …: where to look for what it has not itself (src/trans.js way)"""
    out = [tag]
    while (to := (refer or {}).get(out[-1])) and to not in out:
        out.append(to)
    return out


def cal_series(ev):
    return f"cal-{ev[5:]}-{L.cal_year(ev).lower()}"


# ---------------------------------------------------------------- bundles

def bundle(items):
    """[(name, bytes)] as one file."""
    head = dump([[n, len(b)] for n, b in items])
    return b"DUL1" + struct.pack("<I", len(head)) + head + b"".join(b for _, b in items)


def unbundle(b):
    if b[:4] != b"DUL1" or len(b) < 8:
        fail("a bundle starts with DUL1")
    n = struct.unpack("<I", b[4:8])[0]
    head, at, out = json.loads(b[8:8 + n].decode("utf-8")), 8 + n, {}
    if not isinstance(head, list) or not head:
        fail("a bundle has a head and at least one file")
    for x in head:
        if not isinstance(x, list) or len(x) != 2 or not isinstance(x[0], str) or type(x[1]) is not int or x[1] < 1 or x[0] in out:
            fail("a bundle's head: [[name, size], …], no name twice")
        out[x[0]] = b[at:at + x[1]]
        at += x[1]
    if at != len(b):
        fail("a bundle is as long as its head says")
    return out


# ---------------------------------------------------------------- the rules

def check_file(f, w, pat, extra=()):
    L._fields(f, {"p": str, "sha256": str, "size": int, **dict(extra)}, {}, w, limits={})
    m = pat.match(f["p"])
    if not m or not HEX.match(f["sha256"]) or f["size"] < 1:
        fail(f"{w}: {f['p']}: name, SHA-256 or size")
    return m


def check_index(m):
    """The payload of index.json, strict."""
    L._fields(m, {"format": int, "kind": str, "seq": int, "issued": str, "langs": list, "refer": dict}, {"gone": list, "kept": list, "pages": dict}, "index", limits={})
    if m["format"] != 2 or m["kind"] != "index" or m["seq"] < 1 or not V.real_ts(m["issued"]) or len(m["langs"]) > MAX_LANGS:
        fail(f"index: format 2, kind index, seq >= 1, issued UTC, at most {MAX_LANGS} languages")
    seen = set()
    for l in m["langs"]:
        L._fields(l, {"tag": str, "name": str, "list": dict}, {"draft": list, "over": list}, "index: a language", limits={})
        if "over" in l and (not l["over"] or l["over"] != [k for k, _ in LIES if k in l["over"]] or l["tag"] == shared(l["tag"])):
            fail(f"index: {l['tag']}: over: some of {[k for k, _ in LIES]}, in that order, and never of a -GLOBAL")
        if "draft" in l and (not l["draft"] or l["draft"] != [k for k in DRAFT if k in l["draft"]]):
            fail(f"index: {l['tag']}: draft: some of {DRAFT}, in that order")
        if not ISTAG.match(l["tag"]) or folder(l["tag"]) in seen or not 1 <= len(l["name"]) <= 40:
            fail(f"index: {l['tag']!r} is no code, or is there twice, or has no name")
        seen.add(folder(l["tag"]))
        x = check_file(l["list"], f"index: {l['tag']}", LISTP)
        if x[1] != folder(l["tag"]) or x[2] != l["list"]["sha256"][:16] or l["list"]["size"] > MAX_LIST:
            fail(f"index: {l['tag']}: its list")
    tags = {l["tag"] for l in m["langs"]}
    for t, to in m["refer"].items():
        w = R.wrong_referral({"schema": 1, "tag": t, "refer": to}, t) if ISTAG.match(t) else "no language code"
        way = [t]
        while not w and way[-1] in m["refer"] and way[-1] not in way[:-1]:
            way.append(m["refer"][way[-1]])
        if w or way[-1] not in tags or way[-1] in way[:-1]:
            fail(f"index: refer: {t}: {w or ' > '.join(map(str, way)) + ': it ends in nothing that is here, or goes in a circle'}")
    for t in tags:
        if shared(t) not in tags and shared(t) not in m["refer"]:
            fail(f"index: {t}: there is no {shared(t)}. Every language has one, if only to point to another: npm run lang -- refer {shared(t)} {t}")
    if "pages" in m and (check_file(m["pages"], "index: pages", PAGESP)[1] != m["pages"]["sha256"][:16] or m["pages"]["size"] > MAX_PAGES):
        fail("index: pages: its name or its size")
    if "gone" in m and (not m["gone"] or len(m["gone"]) > L.MAX_GONE or len(set(m["gone"])) != len(m["gone"]) or not all(isinstance(x, str) and (L.CID.match(x) or L.QID.match(x)) for x in m["gone"])):
        fail("index: gone: ids of packs, collections and puzzles, none twice")
    for f in m.get("kept", ()):
        if not isinstance(f, dict) or not isinstance(f.get("p"), str):
            fail("index: kept")
        x = check_file(f, "index: kept", PAGESP if "/" not in f["p"] else FILEP if "/list-" not in f["p"] else LISTP)
        if x[{FILEP: 6, LISTP: 2, PAGESP: 1}[x.re]] != f["sha256"][:16]:
            fail(f"index: kept: {f['p']}")
    return m


def check_list(j, tag, gone=()):
    """A language's list, strict. (The game skips what it does not know; the kit knows all there is.)"""
    L._fields(j, {"format": int, "kind": str, "tag": str, "units": list}, {}, "list", limits={})
    if j["format"] != 1 or j["kind"] != "list" or j["tag"] != tag or len(j["units"]) > MAX_UNITS:
        fail(f"list of {tag}: format 1, kind list, its own tag, at most {MAX_UNITS} units")
    names, ids, series, once = set(), set(), set(), set()
    for x in j["units"]:
        if not isinstance(x, dict):
            fail(f"list of {tag}: a unit is an object")
        w, kind = f"{tag} {x.get('u')}", x.get("kind")
        pack = {"id": str, "name": dict, "desc": dict, "n": int, "to": str} if kind in PACKS else {}
        L._fields(x, {"u": str, "kind": str, "v": int, "ts": str, "files": list, **pack}, {"min": str, **({"ev": str, "series": str, "need": str, "soon": str} if pack else {"to": str})}, w, limits={})
        if not UNIT.match(x["u"]) or x["u"] in names or kind not in KINDS or not 1 <= x["v"] <= 9999 or not V.real_ts(x["ts"]) or ("min" in x and not VER.match(x["min"])):
            fail(f"{w}: name, kind, version, time or min")
        names.add(x["u"])
        if "to" in x and (not ISTAG.match(x["to"]) or x["to"] == tag):
            fail(f"{w}: to is another language")
        if kind in ("ui", "base"):
            if x["u"] != kind or kind in once:
                fail(f"{w}: a language has one {kind}, and it is called that")
            once.add(kind)
        if kind == "beside" and "to" not in x:
            fail(f"{w}: beside: which language is it for?")
        if pack:
            if not L.CID.match(x["id"]) or x["id"] in ids or x["id"] in gone or not 1 <= x["n"] <= {"verse": L.VS_MAX, "adv": L.ADV_MAX}.get(kind, 2000):
                fail(f"{w}: id (none twice, none taken down) or n")
            ids.add(x["id"])
            for k, lim in (("name", 40), ("desc", 160)):
                L._fields(x[k], {"is": str, "en": str}, {t: str for t in x[k] if ISTAG.match(t)}, f"{w}.{k}", limits={})
                if not all(0 < L.jslen(s) <= lim for s in x[k].values()):
                    fail(f"{w}.{k}: 1..{lim} characters")
            if (kind == "event") != ("ev" in x) or (kind in ("event", "adv")) != ("series" in x) or ("ev" in x and not L.EV.match(x["ev"])):
                fail(f"{w}: ev on a calendar alone, series on calendars and adventures")
            s = x.get("series")
            if s is not None and (not SER.match(s) or s in series or s.startswith("cal-") != (kind == "event") or kind == "event" and s != cal_series(x["ev"])):
                fail(f"{w}: series {s}: not its own, or there twice")
            series.add(s)
            if "need" in x and NEED.get(x["need"]) != kind or "soon" in x and not V.real_ts(x["soon"]):
                fail(f"{w}: need or soon")
        total, what, tos, sounds = 0, [], set(), []
        for f in x["files"]:
            if not isinstance(f, dict):
                fail(f"{w}: a file is an object")
            k = f.get("k")
            m = check_file(f, w, FILEP, (("k", str), *((("to", str),) if k == "to" else ())))
            end = {"text": "json", "to": "json", "cover": "jpg"}.get(k, "bin")
            if m[1] != folder(tag) or m[2] != x["u"] or m[3].split("-")[0] != k or m[6] != f["sha256"][:16] or m[7] != end or f["size"] > MOST[k]:
                fail(f"{w}: {f['p']}: not in its place, or too big")
            if k == "to":
                if not ISTAG.match(f["to"]) or f["to"] == tag or m[4] != folder(f["to"]) or f["to"] in tos:
                    fail(f"{w}: {f['p']}: which translation?")
                tos.add(f["to"])
            if k == "sound":
                sounds.append(int(m[5]))
            what.append(k)
            total += f["size"]
        order = [k for k in ("text", "to", "sound", "pics", "cover") for _ in range(what.count(k))]
        if what != order or any(what.count(k) != n for k, n in (("text", 1),)) or any(what.count(k) > 1 for k in ("pics", "cover")) or sounds != sorted(set(sounds)) or total > MAX_UNIT:
            fail(f"{w}: one text, then the translations, the sound in order, the pictures, the cover; at most {MAX_UNIT // MB} MB")
        if "cover" in what and not pack or pack and kind != "verse" and x["to"] not in tos:
            fail(f"{w}: a cover on a pack alone, and a pack has the translation it was written with")
    if "ui" not in once and "base" in once:
        fail(f"{tag}: puzzles, and no interface: whoever plays in it would have none")
    return j


def compose(x, tag, text, to):
    """The pack as the game puts it together: its text, and the translation it was written with."""
    own = (to or {}).get("own", {})
    return {"format": 2, "pack": text["pack"], "v": x["v"], "ts": x["ts"], "lang": tag, "to": text["to"], **({"series": text["series"]} if "series" in text else {}), "cols": text["cols"],
            "q": [{**q, "e": own.get(q["id"], "")} for q in text["q"]], **({"vs": text["vs"]} if "vs" in text else {})}


def as_old(pk):
    """In the form the older rules know (packlib.validate_pack)."""
    return {**{k: v for k, v in pk.items() if k not in ("lang", "to", "series")}, "format": 1}


def base_of(tag):
    E = P.EDITIONS.get(BUILT.get(tag))
    return L.base_ids(E) if E else (set(), set())


def may_lack(x):
    """May a pack come without some of its recordings? One that nobody has to have (the maintainer, 2026-12-30): not a calendar, nor one that a language needs. The game asks the same (src/packs.js pkInstall)."""
    return x["kind"] in ("std", "adv") and "need" not in x


def check_pack(x, tag, pk, sound, pics):
    """A pack put together, and its recordings and pictures by name."""
    w = f"{tag} {x['u']}"
    if (pk["pack"], L.pack_count(pk), pk["to"], pk.get("series")) != (x["id"], x["n"], x["to"], x.get("series")):
        fail(f"{w}: its text and the list say different things")
    if tag in BUILT:
        L.validate_pack(as_old(pk), *base_of(tag), warn=False, lang=tag)
    else:                       # any alphabet; names in several languages. All that src/packs.js pkCheck asks of such a pack, or devices refuse what was let through here
        named = lambda o: isinstance(o, dict) and o and all(isinstance(s, str) and 0 < L.jslen(s) <= 400 and L.PLAIN.match(s) for s in o.values())
        if "vs" in pk:
            L.validate_verses(pk["vs"])
        for c in pk["cols"]:
            L._fields(c, {"id": str, "name": dict, "desc": dict, "beta": bool}, {"cal": dict, "ev": str, "bg": int, "pic": bool, "adv": dict, "region": str}, f"{w}: a collection", limits={})
            if "region" in c and not L.region_ok(c["region"], tag):
                fail(f"{w}: a collection's region is the full code of a region of {tag.split('-')[0]}, as {tag.split('-')[0]}-XX; never -GLOBAL")
            if not L.CID.match(c["id"]) or not all(named(c[k]) for k in ("name", "desc", "cal") if k in c):
                fail(f"{w}: a collection's id or names")
            if "ev" in c and (not L.EV.match(c["ev"]) or c["beta"]) or "bg" in c and not L.BG_LO <= c["bg"] <= L.BG_HI or "pic" in c and c["pic"] is not True:
                fail(f"{w}: a collection's month, bg ({L.BG_LO} to {L.BG_HI}) or pic (true, or not there)")
            if "adv" in c and ("ev" in c or c["beta"] or c.get("pic") is not True):
                fail(f"{w}: an adventure is no calendar and not beta, and has its map (pic)")
        cols, evs, seen = {c["id"] for c in pk["cols"]}, {c["id"] for c in pk["cols"] if "ev" in c}, set()
        if len(cols) != len(pk["cols"]):
            fail(f"{w}: a collection is there twice")
        for q in pk["q"]:
            L._fields(q, {"id": str, "c": str, "t": str, "s": str, "e": str}, {"fx": bool, "lad": bool, "on": str, "hol": dict}, f"{w}: {q.get('id')}", limits={"t": 320, "s": 500, "e": 400})
            if not L.QID.match(q["id"]) or q["id"] in seen or q["c"] not in cols or not q["id"].startswith(q["c"] + "-") or ("on" in q and (not L.ON.match(q["on"]) or q.get("fx"))):
                fail(f"{w}: {q['id']}: id, collection or day")
            if ("on" in q or "hol" in q) and q["c"] not in evs or "hol" in q and not named(q["hol"]):
                fail(f"{w}: {q['id']}: on and hol are for the days of a calendar, and hol is its name")
            seen.add(q["id"])
        for c in pk["cols"]:
            if "ev" in c and sum(q["c"] == c["id"] for q in pk["q"]) != (30 if c["ev"][5:] == "02" else L.calendar.monthrange(2028, int(c["ev"][5:]))[1]):
                fail(f"{w}: one puzzle for each day (February: 30)")
            if "adv" in c:
                if len(pk["cols"]) != 1:
                    fail(f"{w}: an adventure comes alone")
                L.validate_adv(c["adv"], c["id"], [q["id"] for q in pk["q"]], f"{w}: adv")
    for kind, k in (("event", "ev"), ("adv", "adv")):
        if (x["kind"] == kind) != any(k in c for c in pk["cols"]):
            fail(f"{w}: kind and {k} disagree")
    if (x["kind"] == "verse") != ("vs" in pk) or x["kind"] == "event" and {c.get("ev") for c in pk["cols"]} != {x["ev"]}:
        fail(f"{w}: what it holds is not what the list says")
    names = L.pack_files(pk)[1:]
    if may_lack(x):                    # not everything there is has been read aloud: the game says so in the button's place (src/listen.js)
        names = [n for n in names if n in sound or not n.endswith(".mp3")]
    if sorted([*sound, *pics]) != sorted(names):
        fail(f"{w}: recordings and pictures: {sorted(set(names) ^ {*sound, *pics})[:3]}")
    for n, b in pics.items():
        if n.endswith(".pic.jpg"):
            L.check_pic(b, any(c["id"] == n[:-8] and "adv" in c for c in pk["cols"]))
        else:
            L.check_jpeg(b)


# What a language file has to look like for the game to read it at all: src/formats.js SHAPE is the very same table, and says what the letters mean (test/langshape.test.js compares the two)
SHAPE = json.loads("""{
"interface":{"text!":"o","fields":"oo","format":"o","languages":"oo","of":"o","web":"s","name":"s","region":"s","over":"s","base":"o"},
"translations":{"q":"oo","lines":"o","cols":"oo","poems":"o","verses":"oo","none":"s","over":"s","base":"o"},
"letters":{"alphabet!":"s","name!":"s","keyboard":"S","vowels":"s","marks":"n","marked":"s","rare":"S","freq":"o","free":"s","silent":"s","alike":"l","order":"s","voice":"s","called":"oo","quotes":"S","wiktionary":"s","pictures":"o"},
"content":{"puzzles!":{"id!":"s","c!":"s","t!":"s","s":"s","sk":"s","title":"s","url":"s","orig":"s","date":"s"},"collections":{"id!":"s","name!":"so","desc":"so","cal":"so","picture":"s","map":"s","series":"s","adv":"o","region":"s"},"translated":"s","last":"s","intro":"o","spares":{"id!":"s"},"gentle":"S","shipped":"l"},
"wordinfo":{"info!":"o"},
"wordtimes":{"times!":"o"},
"verses":{"verses!":{"id!":"s","text!":"S","work":"s","by":"s"}}
}""")
_o = lambda v: isinstance(v, dict) and all(x is not None for x in v.values())
IS = {"s": lambda v: isinstance(v, str), "n": lambda v: type(v) in (int, float), "o": _o, "oo": lambda v: isinstance(v, dict) and all(isinstance(x, dict) for x in v.values()),
      "S": lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v), "l": lambda v: isinstance(v, list), "so": lambda v: isinstance(v, str) or _o(v)}


def kind_of(f):
    """src/formats.js kindOf"""
    t = lambda k: bool(f.get(k)) or isinstance(f.get(k), (dict, list))   # as JavaScript has it: an empty {} counts, as in a file that lies over its -GLOBAL and differs nowhere yet
    return ("letters" if t("alphabet") else "content" if isinstance(f.get("puzzles"), list) else "interface" if t("text") else
            "translations" if any(t(k) for k in ("q", "lines", "cols", "poems")) else "wordinfo" if t("info") else "wordtimes" if t("times") else
            "verses" if isinstance(f.get("verses"), list) else "translations" if t("verses") else "")


def misshapen(f, shape):
    """The first thing in f that is not as it should be, or ''"""
    if not isinstance(f, dict):
        return "an entry"
    for key, what in shape.items():
        k = key.rstrip("!")
        v = f.get(k)
        if v is None:
            if key != k:
                return k
        elif isinstance(what, str):
            if not IS[what](v):
                return k
        elif not isinstance(v, list):
            return k
        else:
            bad = next(((i, w) for i, y in enumerate(v) if (w := misshapen(y, what))), None)
            if bad:
                return f"{k}[{bad[0]}]: {bad[1]}"
    return ""


def check_shape(f, w):
    k = kind_of(f)
    if not k or misshapen(f, SHAPE[k]):
        fail(f"{w}: " + (f"{k}: {misshapen(f, SHAPE[k])} is not in its form" if k else "no kind of file the game knows"))


def check_unit(x, tag, read, inside=None):
    """A unit against its files. read(path under v2) gives the bytes. A pack: returns it put together. inside: a dict that is given the files of any other unit, by name."""
    w, got = f"{tag} {x['u']}", {}
    for f in x["files"]:
        try:
            b = read(f["p"])
        except (OSError, KeyError):
            fail(f"{f['p']}: not there")
        if len(b) != f["size"] or L.sha256(b) != f["sha256"]:
            fail(f"{f['p']}: size or SHA-256 differs from the list")
        got[f["p"]] = b
    js = {(f["k"], f.get("to")): json.loads(got[f["p"]].decode("utf-8")) for f in x["files"] if f["k"] in ("text", "to")}
    for (k, to), j in js.items():
        if not isinstance(j, dict) or j.get("tag") != (to or tag) or type(j.get("schema")) is not int:
            fail(f"{w}: {k} says which language it is of (tag), and its schema")
    sound = {}
    for f in x["files"]:
        if f["k"] == "sound":
            sound.update(unbundle(got[f["p"]]))             # a later bundle counts before an older one
    pics = next((unbundle(got[f["p"]]) for f in x["files"] if f["k"] == "pics"), {})
    for b in sound.values():
        L.check_mp3(b)
    for f in x["files"]:
        if f["k"] == "cover":
            L.check_cover(got[f["p"]])
    text = js[("text", None)]
    if x["kind"] in PACKS:
        need = {f"{q['id']}.mp3" for q in text["q"]}
        pk = compose(x, tag, text, js.get(("to", x["to"])))
        check_pack(x, tag, pk, {n: b for n, b in sound.items() if n in need}, pics)
        return pk
    files = text.get("files")
    if not isinstance(files, dict) or not files or any(not re.match(rf"^{TAG}/[a-z0-9-]{{1,30}}\.json\Z", n) or not isinstance(j, dict) or j.get("tag") != n.split("/")[0] for n, j in files.items()):
        fail(f"{w}: files: <code>/<name>.json, each with its own tag")
    must = {"ui": f"{tag}/interface.json", "base": f"{tag}/letters.json", "beside": f"{tag}/content.json"}[x["kind"]]
    if must not in files or any(not n.startswith(tag + "/") for n in files):
        fail(f"{w}: {must} is not in it, or something of another language is")
    for n, j in files.items():
        check_shape(j, f"{w}: {n}")
        for c in j.get("collections", ()) if kind_of(j) == "content" else ():
            if "region" in c and not L.region_ok(c["region"], tag):
                fail(f"{w}: {n}: the region of collection {c['id']} is the full code of a region of {tag.split('-')[0]}; never -GLOBAL")
    if inside is not None:
        inside.update(files)
    for n, b in pics.items():
        if not re.match(rf"^{re.escape(tag)}/[a-z0-9-]{{1,40}}\.jpg\Z", n) or b[:3] != b"\xff\xd8\xff" or b[-2:] != b"\xff\xd9":
            fail(f"{w}: {n}: no JPEG picture, or a wrong name")
    for n in sound:
        if not re.match(rf"^{re.escape(tag)}/(audio/[0-9a-f-]{{8,36}}|letters/\d\d)\.mp3\Z", n):
            fail(f"{w}: {n}: a wrong name")
    return None


def road(adv):
    """An adventure's map, whatever language: its places, where each leads and what it pays."""
    return adv["ps"], [(n["n"], n["next"], n.get("prize")) for n in adv["nodes"]]


def check_all(m, read):
    """All an index names. Returns {tag: list}."""
    lists, maps, ids, had = {}, {}, set(), {}
    for f in [l["list"] for l in m["langs"]] + ([m["pages"]] if "pages" in m else []) + m.get("kept", []):
        try:
            b = read(f["p"])
        except (OSError, KeyError):
            fail(f"{f['p']}: not there")
        if len(b) != f["size"] or L.sha256(b) != f["sha256"]:
            fail(f"{f['p']}: size or SHA-256 differs from the index")
    for l in m["langs"]:
        j = lists[l["tag"]] = check_list(json.loads(read(l["list"]["p"]).decode("utf-8")), l["tag"], m.get("gone", ()))
        for x in j["units"]:
            inside = {}
            pk = check_unit(x, l["tag"], read, inside)
            for n, f in inside.items():       # content of a language is one, whatever region its files are of (src/found.js): a region adds to it, and never says again what another file of the language has
                seen = had.setdefault(l["tag"].split("-")[0], {})
                for y in (f.get("collections", []) + f.get("puzzles", [])) if kind_of(f) == "content" else ():
                    if seen.setdefault(y["id"], n) != n:
                        fail(f"{n}: {y['id']} is in {seen[y['id']]} too. A region adds content to its language; it never says again what is there")
            if x.get("id") in ids:
                fail(f"{x['id']}: a pack of two languages")
            ids.add(x.get("id") or object())
            if x["kind"] == "adv":
                maps.setdefault(x["series"], []).append((x["u"], road(pk["cols"][0]["adv"])))
        if l["tag"] not in m["refer"] and not l.get("over"):       # one that refers to another for some of its files may have them from there, and one that lies over its -GLOBAL has them beneath
            check_poems(l["tag"], j["units"], read)
    if "pages" in m:
        check_pages(json.loads(read(m["pages"]["p"]).decode("utf-8")), [l["tag"] for l in m["langs"]], m["refer"])
    for s, l in maps.items():
        if any(r != l[0][1] for _, r in l):
            fail(f"{s}: its maps are not alike in all languages")
    return lists


def page_texts():
    """The texts of the Language Manager and of what it opens (src/locales/pages.json): the game reads the same list."""
    return L.read_json(P.ROOT / "src/locales/pages.json")


def pages_of(uis, says=None, refer=None):
    """The Language Manager in every language there is an interface in, for a player who has none of them: {code: {name, text, languages}}. uis: {code: its interface file}.
    And none: what each language says where a translation into it is missing (trNone of its interface; none in puzzles.json for one that has no interface). says: {code: its puzzles.json}.
    What a language does not say is said by the one it refers to (refer: {code: code}), and what nobody says is left out: the game has its English."""
    out = {}
    for tag, j in uis.items():
        chain = [t for t in ([tag, *way_of(shared(tag), refer)] if R.is_over(j) else way_of(tag, refer)) if t in uis]          # one that lies over its -GLOBAL says the rest as that one does
        first = lambda f: next((x for t in chain if (x := f(uis[t]))), None)
        # A translator's file names each text by its whole way ("lmR.1.0"), the two that come with the game have them inside one another: both are read, and the game reads both
        said_ = lambda j, k: {y: v for y, v in j.get("text", {}).items() if y == k or y.startswith(k + ".")}
        text = {y: v for k in page_texts() for y, v in (first(lambda j: {a: b for a, b in said_(j, k).items() if b}) or {}).items()}
        out[tag] = {"name": first(lambda j: j.get("name")) or tag, **({"web": j["web"]} if j.get("web") else {}), **({"region": j["region"]} if j.get("region") else {}), "languages": first(lambda j: j.get("languages")) or {}, "text": text}
    none = {t: x["text"]["trNone"] for t, x in out.items() if x["text"].get("trNone")}
    none.update({t: j["none"] for t, j in (says or {}).items() if t not in none and j.get("none")})
    return {"format": 1, "kind": "pages", "langs": out, "none": none}


def check_pages(j, tags=(), refer=None):
    """tags: the languages of the index. Each can be chosen for the translations, so each has to say that there is none, whatever else of it is missing (the maintainer, 2026-12-30)."""
    L._fields(j, {"format": int, "kind": str, "langs": dict, "none": dict}, {}, "pages", limits={})
    if j["format"] != 1 or j["kind"] != "pages" or not j["langs"] or not all(ISTAG.match(t) for t in j["langs"]):
        fail("pages: format 1, kind pages, and languages by their codes")
    for t, x in j["langs"].items():
        L._fields(x, {"name": str, "text": dict, "languages": dict}, {"web": str, "region": str}, f"pages: {t}", limits={})
        if not 1 <= len(x["name"]) <= 40:
            fail(f"pages: {t}: its name")
    for t in tags:
        if not isinstance(x := next((j["none"][y] for y in way_of(t, refer) if j["none"].get(y)), None), str) or not 1 <= len(x.strip()) <= 60:
            fail(f"{t}: not ready: it does not say \u201cNo translation available\u201d (trNone in interface.json; for a language without an interface, none in puzzles.json)")


THANKS = [str(i) for i in range(10)]           # the first ten poems of the orphans (src/content/poems.json): for every language


def check_poems(tag, units, read):
    """A language is not ready without the first ten of the orphans' poems. Others of its own it may have, or not."""
    have, some = set(), False
    for x in units:
        if x["kind"] in ("ui", "base"):
            some = True
            text = json.loads(read(next(f["p"] for f in x["files"] if f["k"] == "text")).decode("utf-8"))
            have |= {k for k, v in text["files"].get(f"{tag}/more.json", {}).get("poems", {}).items() if isinstance(v, str) and len(v.split("\n")) > 1}
    left = [k for k in THANKS if k not in have]
    if some and left:
        fail(f"{tag}: not ready: {len(left)} of the {len(THANKS)} poems from the orphans are not translated (poems {', '.join(str(int(k) + 1) for k in left)})")


def files_of(m, lists):
    """Every file under v2 an index and its lists name."""
    return list(dict.fromkeys(["index.json", *(l["list"]["p"] for l in m["langs"]), *([m["pages"]["p"]] if "pages" in m else ()), *(f["p"] for j in lists.values() for x in j["units"] for f in x["files"]), *(f["p"] for f in m.get("kept", ()))]))


def packs_of(lists):
    """Every pack of the lists, with its language and its folder (for report.py, repo.py, revoice.py)."""
    return [{**x, "lang": tag, "base": f"content/v2/{folder(tag)}/{x['u']}/"} for tag, j in lists.items() for x in j["units"] if x["kind"] in PACKS]


def lists_of(m, read):
    return {l["tag"]: json.loads(read(l["list"]["p"])) for l in m["langs"]}


class Reader:
    """What a device keeps of the index, over what verify.py Client keeps of the keys: the seq floor, and the one accepted last."""

    def __init__(self, client):
        self.c, self.seq, self.pay = client, 0, None

    def accept(self, env, now):
        L._fields(env, {"kid": str, "payload": str, "sig": str}, {}, "index.json")
        cur = {k["kid"]: k["pub"] for k in self.c.keys}
        if env["kid"] not in cur:
            fail(f"index.json: {env['kid']} is not in the current key set {list(cur)}")
        pay = L.b64d(env["payload"])
        if not L.verify(pay, L.b64d(env["sig"]), cur[env["kid"]]):
            fail("index.json: signature does not verify")
        m = check_index(json.loads(pay.decode("utf-8")))
        if m["seq"] < self.seq:
            fail(f"index: seq {m['seq']} is lower than {self.seq} (rollback)")
        if m["seq"] == self.seq and self.pay is not None and env["payload"] != self.pay:
            fail(f"index: another one with the same seq {m['seq']}")
        if m["issued"] < max(self.c.since or "", self.c.gissued or ""):
            fail(f"index: issued {m['issued']}, before the key set it must follow (replay)")
        if V._epoch(m["issued"]) > V._epoch(now) + V.SKEW:
            fail("index: issued in the future")
        self.seq, self.pay = m["seq"], env["payload"]
        return m


# ---------------------------------------------------------------- what the sources hold: [(unit without files, text, [(name, recording)], [(name, picture)], cover)]

def head(tag):
    return {"schema": 1, "tag": tag}


def needs(meta):
    """What a pack marked core in a catalog is needed for."""
    return {"std": "start", "verse": "verse", "adv": "adventure"}[meta["kind"]] if meta.get("core") else None


def adv_series(lang, col):
    s = L.read_json(SERIES) if SERIES.exists() else {}
    return next((k for k, v in s.items() if v.get("versions", {}).get(lang) == col), None)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower().replace("’", "")).strip("-")[:40].strip("-")


def thanks(c):
    """The orphans' poems in Icelandic (is) or English (en): the ten in the game, and those added since (content-src/thanks.json: {"<a short name>": {"en": [title, lines], "is": …}}; one language is enough)."""
    more = P.ROOT / "content-src" / "thanks.json"
    out = {str(i): "\n".join(p[c]) for i, p in enumerate(L.read_json(P.CONTENT_SRC / "poems.json"))}
    for k, p in (L.read_json(more) if more.is_file() else {}).items():
        if not re.match(r"^[a-z][a-z0-9-]{1,39}\Z", k):
            fail(f"thanks.json: {k!r}: a short name in small letters, digits and hyphens, beginning with a letter")
        if c in p:
            out[k] = "\n".join(p[c])
    return out


def built_units(tag):
    """A language that comes with the game: its interface and all that is built in, in the form of lang/, and its packs."""
    c = BUILT[tag]
    src, pub = P.CONTENT_SRC if c == "is" else P.CONTENT_SRC / c, P.ROOT / "public"
    if ABOUT.exists():
        texts, prof = L.read_json(P.ROOT / f"src/locales/{tag}.json"), L.read_json(P.ROOT / f"src/profiles/{c}.json")
        poems = thanks(c)
        yield {"u": "ui", "kind": "ui"}, {f"{tag}/interface.json": {"schema": 1, **texts}, f"{tag}/more.json": {**head(tag), "poems": poems}}, [], [], None
        both, pics, cols = lambda a, b: {"is-IS": a, "en-US": b}, {}, []

        def pic(name, at):
            pics[f"{tag}/{name}"] = (pub / at).read_bytes()
            return name
        for x in L.read_json(src / "collections.json"):
            y = {k: v for k, v in x.items() if k not in ("name", "en", "d", "ed", "cal", "ecal", "bg", "bgf", "pic")}
            y.update(name=both(x["name"], x["en"]), desc=both(x["d"], x["ed"]))
            if x.get("bg"):
                n = f"{x.get('bgf') or x['id']}.jpg"
                y.update(picture=pic(n, f"backdrops/{n}"), strength=x["bg"])
            if x.get("pic"):
                y["map"] = pic(f"{x['id']}-map.jpg", f"pictures/{x['id']}.jpg")
            cols.append(y)
        spares, qs = L.read_json(src / "backdrops.json"), L.read_json(src / "puzzles.json")
        for x in spares:
            pic(f"{x['id']}.jpg", f"backdrops/{x['id']}.jpg")
        j = {"letters": {"name": texts["name"], **{k: v for k, v in prof.items() if k != "names"}}, "content": {**L.read_json(ABOUT)[tag], "collections": cols, "puzzles": qs, "spares": spares},
             "wordinfo": {"info": L.read_json(src / "wordinfo.json")}, "wordtimes": {"times": L.read_json(src / "wordtimes.json")}}
        if (src / "verses.json").is_file():
            j["verses"] = {"verses": L.read_json(src / "verses.json")}
        sound = [(f"{tag}/letters/{x.name}", x.read_bytes()) for x in sorted((pub / "audio" / prof["names"]).glob("[0-9][0-9].mp3"))] + [(f"{tag}/audio/{q['id']}.mp3", (pub / "audio" / f"{q['id']}.mp3").read_bytes()) for q in qs]
        yield {"u": "base", "kind": "base", "to": PAIR[c][1]}, {f"{tag}/{n}.json": {**head(tag), **x} for n, x in j.items()}, sound, sorted(pics.items()), None
    yield from beside_units(tag)
    E = P.EDITIONS[c]
    for pid, meta in (L.read_json(E.CATALOG) if E.CATALOG.exists() else {}).items():
        if meta.get("hold"):
            continue
        d = E.PACKS / f"{pid}-v{meta['v']}"
        old = json.loads((d / "pack.json").read_bytes())
        kind, need = meta["kind"], needs(meta)
        s = cal_series(meta["ev"]) if kind == "event" else adv_series(tag, old["cols"][0]["id"]) if kind == "adv" else None
        if kind == "adv" and not s:
            fail(f"{pid}: which series is this adventure of? Write it in maintainer/series.json")
        names = L.pack_files(old)
        if sorted(f.name for f in d.iterdir()) != sorted(names):
            fail(f"{d.name}: files on disk do not match pack.json")
        x = {"u": s or slug(meta["name"]["en"]), "kind": kind, "v": old["v"], "ts": old["ts"], "id": pid, "to": PAIR[c][1], **({"ev": meta["ev"]} if "ev" in meta else {}), **({"series": s} if s else {}), **({"need": need} if need else {}),
             "name": meta["name"], "desc": meta["desc"], "n": L.pack_count(old), **({"soon": meta["soon"]} if meta.get("soon", "") > V.now_ts() else {})}
        text = {"pack": pid, "to": PAIR[c][1], **({"series": s} if s else {}), **{k: old[k] for k in ("cols", "q", "vs") if k in old}}
        read = lambda n: (n, (d / n).read_bytes())
        cover = (E.PUB / L.cover_file(pid, meta["cover"]["sha256"])).read_bytes() if "cover" in meta else None
        yield x, text, [read(n) for n in names if n.endswith(".mp3")], [read(n) for n in names if n.endswith(".jpg")], cover


def beside_units(tag):
    """Puzzles in lang/<code>/content.json that come translated into one language alone, beside the content the language has."""
    c = own(tag, "content")
    if c and not own(tag, "letters"):
        yield {"u": "for-" + folder(c["translated"]), "kind": "beside", "to": c["translated"]}, {f"{tag}/content.json": c}, [], [], None


def lang_units(tag):
    """A language in lang/."""
    d = SRC / tag
    get = lambda n: own(tag, n[:-5])
    has = lambda n: get(n) is not None
    if has("interface.json") and tag not in BUILT:           # theirs is a link to src/locales, and goes out with them (built_units)
        ui = {f"{tag}/interface.json": get("interface.json")}
        t = get("puzzles.json") if has("puzzles.json") else {}
        if t.get("poems"):
            ui[f"{tag}/more.json"] = {**head(tag), "poems": t["poems"]}          # the orphans' poems: whoever has the interface can read what one of them says
        yield {"u": "ui", "kind": "ui"}, ui, [], [], None
    if not (has("letters.json") and has("content.json")):
        yield from beside_units(tag)
        return
    c = get("content.json")
    to = c.get("translated", "en-US")
    clip = lambda i, n: [(n, (d / "audio" / f"{i}.mp3").read_bytes())] if (d / "audio" / f"{i}.mp3").is_file() else []
    cals = [x for x in c["collections"] if x.get("ev")]
    rest = [x for x in c["collections"] if not x.get("ev")]
    ids = {x["id"] for x in rest}
    qs = [q for q in c["puzzles"] if q["c"] in ids]
    text = {f"{tag}/letters.json": get("letters.json"), f"{tag}/content.json": {**c, "packs": True, "collections": rest, "puzzles": qs}}
    for n in ("verses", "wordtimes", "wordinfo"):
        if has(f"{n}.json"):
            text[f"{tag}/{n}.json"] = get(f"{n}.json")
    if has("puzzles.json") and get("puzzles.json").get("poems"):                 # … and with its content too, for the children write in the language being played, whatever the interface is in
        text[f"{tag}/more.json"] = {**head(tag), "poems": get("puzzles.json")["poems"]}
    sound = [(f"{tag}/letters/{x.name}", x.read_bytes()) for x in sorted((d / "letters").glob("[0-9][0-9].mp3"))]
    for i in [q["id"] for q in qs] + [v["id"] for v in (get("verses.json")["verses"] if has("verses.json") else ())]:
        sound += clip(i, f"{tag}/audio/{i}.mp3")
    pics = sorted({f"{tag}/{x[k]}": (d / x[k]).read_bytes() for x in rest for k in ("picture", "map") if x.get(k)}.items())
    yield {"u": "base", "kind": "base", "to": to}, text, sound, pics, None
    codes = lambda x: {SHORT(k): v for k, v in x.items()}
    for x in cals:                                                                # its calendars, as packs
        s, qs = cal_series(x["ev"]), [q for q in c["puzzles"] if q["c"] == x["id"]]
        h = hashlib.sha256(f"{tag} {s}".encode()).hexdigest()
        pid = f"{h[:8]}-{h[8:12]}-4{h[13:16]}"
        col = {"id": x["id"], "name": codes(x["name"]), "desc": codes(x["desc"]), **({"cal": codes(x["cal"])} if x.get("cal") else {}), "ev": x["ev"], "beta": False, **({"bg": x.get("strength", 30)} if x.get("picture") else {}), **({"pic": True} if x.get("map") else {})}
        month = {"is": "is-IS", "en": "en-US"}
        name = {k: (L.read_json(P.ROOT / f"src/locales/{t}.json")["format"]["months"][int(x["ev"][5:]) - 1] if (P.ROOT / f"src/locales/{t}.json").exists() else x["name"][t]) for k, t in month.items()}
        name = {k: v[:1].upper() + v[1:] for k, v in name.items()}
        yield ({"u": s, "kind": "event", "id": pid, "to": to, "ev": x["ev"], "series": s, "name": name, "desc": codes(x["desc"]), "n": len(qs)},
               {"pack": pid, "to": to, "series": s, "cols": [col], "q": [{k: bool(v) if k in ("fx", "lad") else v for k, v in q.items()} for q in qs]},
               [y for q in qs for y in clip(q["id"], f"{q['id']}.mp3")],
               [(f"{x['id']}{e}", (d / x[k]).read_bytes()) for k, e in (("picture", ".jpg"), ("map", ".pic.jpg")) if x.get(k)], None)


class Said:
    """The translations in lang/<code>/puzzles.json, handed out to the units they are of."""

    def __init__(self, tags):
        self.t = {t: j for t in tags if (j := own(t, "puzzles"))}
        self.left = {t: set(x.get("lines", {})) for t, x in self.t.items()}

    def of(self, t, text):
        """What of them is of this text."""
        x = self.t.get(t)
        if not x:
            return {}
        inside = text.get("files") or {"": text}
        qs = [q for j in inside.values() for q in j.get("q" if "pack" in j else "puzzles", ())]
        cols = [c for j in inside.values() for c in j.get("cols" if "pack" in j else "collections", ())]
        vs = [v for j in inside.values() for v in (j.get("vs") or (j.get("verses") if isinstance(j.get("verses"), list) else None) or ())]
        says = {s for q in qs for s in (q["s"], *(p.strip() for p in q["s"].split("|")), *(q.get("hol") or {}).values())} | {v["work"] for v in vs if "work" in v}
        lines = {k: v for k, v in x.get("lines", {}).items() if k in says}
        self.left[t] -= set(lines)
        out = {"q": {q["id"]: x["q"][q["id"]] for q in qs if q["id"] in x.get("q", {})}, "lines": lines, "cols": {c["id"]: x["cols"][c["id"]] for c in cols if c["id"] in x.get("cols", {})},
               "verses": {v["id"]: x["verses"][v["id"]] for v in vs if v["id"] in x.get("verses", {})}}
        return {k: v for k, v in out.items() if v}


def unfinished(tag, said):
    """What a language in lang/ is not whole for yet (the maintainer, 2027-01-01: only a whole one is offered to players). ui: every text there is. tr: every puzzle that comes with the game, but those of its own language.
    play: letters, and the first puzzles, a learner's, the Starting Adventure and a calendar; what more is good to have the content library says (report.py needs)"""
    leaves = lambda x, p="": [(p, x)] if isinstance(x, str) else [y for k, v in (x.items() if isinstance(x, dict) else enumerate(x)) for y in leaves(v, f"{p}.{k}")]
    ui, c, q = own(tag, "interface") or {}, own(tag, "content") or {}, said.t.get(tag, {}).get("q", {})
    have = {p for p, x in leaves(ui.get("text", {})) if x.strip()}
    under = {k: beneath(tag, n) for k, n in LIES}          # what lies over its -GLOBAL is whole when that is (one that comes with the game always is)
    if under["ui"]:
        have |= {p for p, x in leaves(under["ui"][1].get("text", {})) if x.strip()}
    if under["tr"]:
        q = {**under["tr"][1].get("q", {}), **{i: {**under["tr"][1].get("q", {}).get(i, {}), **x} for i, x in q.items()}}
    built = {k for k, x in under.items() if x and x[0] in BUILT}
    en = P.ROOT / "src/locales/en-US.json"
    cols = c.get("collections", [])
    bad = {"play": not own(tag, "letters") or not all(any(f(x) for x in cols) for f in (lambda x: x.get("intro"), lambda x: x.get("series") == "learn", lambda x: x.get("series") == "adv-start", lambda x: x.get("ev"))),
           "ui": not en.exists() or any(x.strip() and p not in have for p, x in leaves(L.read_json(en)["text"])),
           "tr": any(not q.get(x["id"], {}).get("e") for t, s in BUILT.items() if R.lang(t) != R.lang(tag) for f in [(P.CONTENT_SRC if s == "is" else P.CONTENT_SRC / s) / "puzzles.json"] if f.exists() for x in L.read_json(f))}
    return [k for k in DRAFT if bad[k] and k not in built]


def split_e(text, to):
    """The translation the puzzles were written with, taken out of the text: {puzzle: e}."""
    own = {}
    for j in (text.get("files") or {"": text}).values():
        k = "q" if "pack" in j else "puzzles"
        if isinstance(j.get(k), list):
            own.update({q["id"]: q["e"] for q in j[k] if q.get("e")})
            j[k] = [{a: b for a, b in q.items() if a != "e"} for q in j[k]]
    return own


# ---------------------------------------------------------------- putting it together

def signed(at):
    f = at / "index.json"
    j = L.read_json(f) if f.exists() else {}
    return json.loads(L.b64d(j["payload"])) if "sig" in j else None          # make leaves one that is not signed: it counts for nothing


def before():
    """(the index signed last, its lists, how to read its files), from the content repository, or from here."""
    for at in (SITE / "content" / "v2", OUT):
        m = signed(at)
        if m:
            try:
                return m, {l["tag"]: json.loads((at / l["list"]["p"]).read_bytes()) for l in m["langs"]}, lambda p, at=at: (at / p).read_bytes()
            except OSError:
                continue
    return from_v1()


def from_v1():
    """Until there is an index of v2: the last of v1, as if it had been under the names of today, so that versions go on from there (a device has those of v1, and would take a lower one for an old one) and recordings stay in the bundles they are in"""
    at, now_ = SITE / "content" / "v1", {"is-GLOBAL": "is-IS", "en-GLOBAL": "en-US"}
    m = signed(at)
    if not m:
        return None, {}, None
    try:
        lists = {now_.get(l["tag"], l["tag"]): json.loads((at / l["list"]["p"]).read_bytes()) for l in m["langs"]}
    except OSError:
        return None, {}, None
    for j in lists.values():
        for x in j["units"]:
            for y in (x, *x["files"]):
                if "to" in y:
                    y["to"] = now_.get(y["to"], y["to"])
    return {**m, "format": 1}, lists, lambda p: (at / p).read_bytes()


def sounds(items, was, read):
    """The bundles of a unit's recordings. Those that were there are kept while they are good, and what is new comes in one more."""
    if not items:
        return []
    olds = [read(f["p"]) for f in (was or {"files": []})["files"] if f["k"] == "sound"] if read else []
    if olds:
        have = {}
        for b in olds:
            have.update(unbundle(b))
        new = [(n, b) for n, b in items if have.get(n) != b]
        if not new:
            return olds
        live = sum(len(b) for n, b in items if have.get(n) == b)
        if live > 0.6 * sum(map(len, olds)) and sum(len(b) for _, b in new) < 0.4 * sum(len(b) for _, b in items):
            return [*olds, bundle(new)]
    out, now, size = [], [], 0
    for n, b in items:
        if now and (len(now) == EACH or size + len(b) > EACH_MB):
            out.append(bundle(now))
            now, size = [], 0
        now.append((n, b))
        size += len(b)
    return [*out, bundle(now)]


def build(seq, now=None):
    """(the payload of the index, its lists, {path under v2: bytes}) of what the sources hold."""
    now = now or V.now_ts()
    last, lists0, read0 = before()
    tags = [t for t in BUILT if ABOUT.exists() or P.EDITIONS[BUILT[t]].CATALOG.exists()]
    refer = referrals()
    own_ = lambda d: any(not R.is_referral(L.read_json(f)) for f in d.glob("*.json"))
    tags += sorted(x.name for x in SRC.iterdir() if x.is_dir() and x.name not in BUILT and own_(x)) if SRC.is_dir() else []
    said, tree, lists, langs, uis = Said(tags), {}, {}, [], {}

    def put(tag, u, what, b, end):
        s = L.sha256(b)
        p = f"{folder(tag)}/{u}/{what}-{s[:16]}.{end}"
        tree[p] = b
        return {"k": what.split("-")[0], "p": p, "sha256": s, "size": len(b)}
    for tag in tags:
        old, units, name = {x["u"]: x for x in lists0.get(tag, {"units": []})["units"]}, [], tag
        for x, text, sound, pics, cover in (built_units if tag in BUILT else lang_units)(tag):
            u, was = x["u"], old.get(x["u"])
            text = {**head(tag), **(text if "pack" in text else {"files": json.loads(dump(text))})}
            if u == "ui":
                uis[tag] = text["files"][f"{tag}/interface.json"]
                name = text["files"][f"{tag}/interface.json"].get("name", tag)
            own, tos = split_e(text, x.get("to")), []
            for t in dict.fromkeys([*([x["to"]] if "to" in x else []), *tags]):
                if t == tag:
                    continue
                j = {**({"own": own} if t == x.get("to") and own else {}), **said.of(t, text)}
                if t == "en-US" and u == "base" and tag == "is-IS":                    # what the old poems say (it is in the game too)
                    j["verses"] = {**j.get("verses", {}), **L.read_json(P.CONTENT_SRC / "verses-en.json")}
                if t == "is-IS" and u == "classic-english-verse":                            # and what the English ones say
                    j["verses"] = {**j.get("verses", {}), **L.read_json(P.CONTENT_SRC / "en/verses-is.json")}
                if j:
                    tos.append({**put(tag, u, f"to-{folder(t)}", dump({**head(t), **j}), "json"), "to": t})
            if tag in BUILT and "pack" not in text and VERSION:
                x = {**x, "min": VERSION}                        # its texts are those of this version of the game: an older one keeps the ones it came with
            files = [put(tag, u, "text", dump(text), "json"), *tos, *(put(tag, u, f"sound-{i + 1}", b, "bin") for i, b in enumerate(sounds(sound, was, read0))),
                     *([put(tag, u, "pics", bundle(pics), "bin")] if pics else []), *([put(tag, u, "cover", cover, "jpg")] if cover else [])]
            main = lambda y: [f["sha256"] for f in y["files"] if f["k"] != "cover" and (f["k"] != "to" or f["to"] == y.get("to"))]
            y = {**x, "files": files}
            if "v" not in x:
                like = was and main(was) == main(y)
                y = {"u": u, "kind": x["kind"], "v": was["v"] + (not like) if was else 1, "ts": was["ts"] if like else now, **{k: v for k, v in y.items() if k not in ("u", "kind")}}
            elif was and last["format"] == 2 and was["v"] >= x["v"] and main(was) != main(y):
                fail(f"{tag} {u}: it has changed and its version has not: make_pack.py build")
            units.append(y)
        lists[tag] = {"format": 1, "kind": "list", "tag": tag, "units": units}
        b = dump(lists[tag])
        s = L.sha256(b)
        f = {"p": f"{folder(tag)}/list-{s[:16]}.json", "sha256": s, "size": len(b)}
        tree[f["p"]] = b
        out_ = next((l for l in (last or {"langs": []})["langs"] if l["tag"] == tag), None)          # as it was signed last: what it was offered for then it is offered for now
        draft = [] if tag in BUILT else [k for k in unfinished(tag, said) if not out_ or k in out_.get("draft", ())]
        over = [] if tag in BUILT else over_of(tag)
        langs.append({"tag": tag, "name": name, "list": f, **({"draft": draft} if draft else {}), **({"over": over} if over else {})})
    for t, j in uis.items():                          # with a second file in a language each is called with its region too: the drop-down says it then
        if sum(R.lang(x) == R.lang(t) for x in uis) > 1 and not j.get("region"):
            fail(f"{t}: {R.lang(t)} has more than one file, so interface.json says what this one is called with its region: region")
    b = dump(pages_of(uis, said.t, refer))
    s = L.sha256(b)
    pages = {"p": f"pages-{s[:16]}.json", "sha256": s, "size": len(b)}
    tree[pages["p"]] = b
    for t in tags:                                    # a line that is of no unit: said all the same, with the interface
        if said.left.get(t):
            print(f"note: lang/{t}/puzzles.json has {len(said.left[t])} lines no puzzle has, such as {sorted(said.left[t])[:2]}")
    gone = sorted({x for E in P.EDITIONS.values() if E.GONE.exists() for x in L.read_json(E.GONE)})
    kept = []
    if last and last["format"] == 2:
        was = [l["list"] for l in last["langs"]] + ([last["pages"]] if "pages" in last else []) + [{k: f[k] for k in ("p", "sha256", "size")} for j in lists0.values() for x in j["units"] for f in x["files"]]
        for f in was:
            if f["p"] not in tree:
                kept.append(f)
                tree[f["p"]] = read0(f["p"])
    m = {"format": 2, "kind": "index", "seq": seq, "issued": now, "langs": langs, "refer": refer, "pages": pages, **({"gone": gone} if gone else {}), **({"kept": kept} if kept else {})}
    check_index(m)
    check_all(m, tree.__getitem__)                    # nothing is made that the game would not take
    return m, lists, tree


# ---------------------------------------------------------------- the commands

def reader(now):
    c = V.Client(L.load_app_keys())
    why = c.apply_chain(L.read_chain(P.KEYCHAIN), now)[1]
    if why:
        fail(f"keys.json stops: {why}")
    return Reader(c)


def write(tree, to):
    """The tree under to, and nothing else there. Two at once do no harm: each file is put in its place whole, and one that is gone already is gone"""
    for f in list(to.rglob("*")) if to.is_dir() else ():
        if f.is_file() and str(f.relative_to(to)) not in tree and not f.name.startswith(".new-"):
            f.unlink(missing_ok=True)
    for n, b in sorted(tree.items(), key=lambda x: x[0] == "index.json"):       # the index last: what it names is there by then
        f = to / n
        if f.exists() and f.stat().st_size == len(b) and f.read_bytes() == b:
            continue
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_name(f".new-{os.getpid()}-{f.name}")
        t.write_bytes(b)
        os.replace(t, f)
    for d in sorted((x for x in to.rglob("*") if x.is_dir()), reverse=True):
        try:
            d.rmdir()                                # only an empty one goes
        except OSError:
            pass


def counted(m):
    """Languages, and the regions that have content of their own: a -GLOBAL, or any other, that only points to another is not counted"""
    n, r = len({R.lang(l["tag"]) for l in m["langs"]}), len(m["langs"])
    return f"{n} language{'s' * (n != 1)}, {r} region{'s' * (r != 1)} in all"


def said_of(m, lists):
    """A line for each, by language and then region, -GLOBAL last: what it has, or where it points"""
    here_, refer = {l["tag"] for l in m["langs"]}, m.get("refer", {})
    for t in sorted(here_ | set(refer), key=lambda t: (R.lang(t), t.endswith("-GLOBAL"), t)):
        if t not in here_:
            print(f"  {' -> '.join(way_of(t, refer))}")
            continue
        us = lists[t]["units"]
        size = lambda ks: sum(f["size"] for x in us for f in x["files"] if f["k"] in ks) / 1e6
        lack = [x["u"] for x in us if x["kind"] in PACKS and may_lack(x) and "sound" not in {f["k"] for f in x["files"]}]
        print(f"  {t}: {len(us)} units, {sum(len(x['files']) for x in us)} files: text {size(('text', 'to')):.1f}, sound {size(('sound',)):.1f}, pictures {size(('pics', 'cover')):.1f} MB"
              + (f"; the rest -> {refer[t]}" if t in refer else "") + (f"; with no recording at all: {', '.join(lack)}" if lack else ""))


def here(lists):
    """The app has the interface and the base of Icelandic and English in it, as they are now: {tag: {unit: {"v", "files": [SHA-256]}}}. It treats them as it does any language: what the list has that is not newer is here already."""
    if ABOUT.exists():
        j = {t: {x["u"]: {"v": x["v"], "files": [f["sha256"] for f in x["files"] if f["k"] != "to" or f["to"] == x.get("to")]} for x in lists[t]["units"] if x["kind"] in ("ui", "base")} for t in BUILT}
        t = json.dumps(j, indent=1) + "\n"
        if not HERE.exists() or HERE.read_text(encoding="utf-8") != t:
            HERE.write_text(t, encoding="utf-8")
        t = json.dumps(referrals(), indent=1) + "\n"
        if not REFER.exists() or REFER.read_text(encoding="utf-8") != t:
            REFER.write_text(t, encoding="utf-8")


def as_it_was(m, lists):
    """What lies in OUT, signed or not, if it says the same but for the time it was made: (its payload, its lists). Else None"""
    try:
        j = L.read_json(OUT / "index.json")
        was = json.loads(L.b64d(j["payload"])) if "sig" in j else j
        had = lists_of(was, lambda p: (OUT / p).read_bytes())
        said = lambda m, l: [[(x["tag"], x["name"]) for x in m["langs"]], m.get("gone"), m.get("refer"), m.get("pages"), {t: [{k: v for k, v in x.items() if k != "ts"} for x in y["units"]] for t, y in l.items()}]
        whole = all((OUT / f["p"]).stat().st_size == f["size"] for y in had.values() for x in y["units"] for f in x["files"]) and (OUT / was["pages"]["p"]).stat().st_size == was["pages"]["size"]
        return (was, had) if whole and said(was, had) == said(m, lists) else None
    except (OSError, ValueError, KeyError, TypeError, L.PackError):
        return None


def refresh():
    """All of it anew in OUT, not signed: (the payload, the lists). While nothing has changed since, what is there stays as it is, signed or not: whoever runs the tests does not undo a signature, nor take files away from under
    somebody who is reading them"""
    m, lists, tree = build(1)
    here(lists)
    same = as_it_was(m, lists)
    if same:
        return same
    write({**tree, "index.json": dump(m)}, OUT)       # the plain payload, for the tests and tools here. No game takes it
    return m, lists


def make():
    m, lists = refresh()
    said_of(m, lists)
    print(f"{OUT.relative_to(P.ROOT)} is as the sources are now. " + ("It is signed. Next: units.py copy" if signed(OUT) else "Not signed. Next: units.py sign"))


def check():
    now = V.now_ts()
    m, lists, _ = build(1)
    said_of(m, lists)
    at = SITE / "content" / "v2"
    if not (at / "index.json").exists():
        print("The sources are good. " + ("What is signed here is not in the content repository yet: units.py copy" if signed(OUT) else "Nothing is signed yet: units.py sign, then units.py copy"))
        return
    s = reader(now).accept(L.read_json(at / "index.json"), now)
    check_all(s, lambda p: (at / p).read_bytes())
    print(f"content/v2: seq {s['seq']}, {counted(s)}, signed and ok")
    if [l["list"] for l in s["langs"]] != [l["list"] for l in m["langs"]] or s.get("gone") != m.get("gone") or s.get("pages") != m.get("pages"):
        print("note: the content repository has an older one than the sources. " + ("What is signed here is newer: units.py copy" if signed(OUT) and as_it_was(m, lists) else "units.py sign, then copy"))


def live_seq():
    """The seq of the index the line, or the players, get now. 0 where there is none yet."""
    import sign_updates as S
    ch = json.loads((P.ROOT / "version.json").read_text()).get("channel", "") if (P.ROOT / "version.json").exists() else ""
    E = type("At", (), {"mark": "all", "sub": (ch + "/" if ch else "") + "content/v2/", "name": "content/v2"})()
    return S.live_seq(E, "index.json") or 0


def sign(a):
    import sign_updates as S
    a, want, offline = list(a), None, "--offline" in a
    a = [x for x in a if x != "--offline"]
    if a[:1] == ["--kid"] and len(a) == 2:
        want = a[1]
    elif a:
        sys.exit(__doc__)
    kid = S.pick_kid(want)
    m, lists, tree = build(max((before()[0] or {"seq": 0})["seq"], 0 if offline else live_seq()) + 1)
    pay = L.dumps(m)
    sig = L.sign(pay, L.signer_key(kid))
    if not L.verify(pay, sig, L.spki_b64(L.signer_key(kid))):
        fail("fresh signature does not verify")
    here(lists)
    write({**tree, "index.json": (json.dumps({"kid": kid, "payload": L.b64(pay), "sig": L.b64(sig)}) + "\n").encode()}, OUT)
    said_of(m, lists)
    print(f"content/v2: seq {m['seq']}, {counted(m)}, signed by {kid}. Next: units.py copy")


def copy():
    """What was signed here into the content repository, under content/v2/. Nothing else there is touched but keys.json."""
    now = V.now_ts()
    if not (SITE / ".git").exists():
        fail(f"{SITE.relative_to(P.ROOT)} is not here (repos/README.md)")
    env = L.read_json(OUT / "index.json") if (OUT / "index.json").exists() else {}
    if "sig" not in env:
        fail("content/v2 is not signed yet: units.py sign")
    m = reader(now).accept(env, now)
    lists = check_all(m, lambda p: (OUT / p).read_bytes())
    names = files_of(m, lists)
    write({n: (OUT / n).read_bytes() for n in names}, SITE / "content" / "v2")
    shutil.copyfile(P.PUB / "keys.json", SITE / "keys.json")
    print(f"{len(names)} files are in {SITE.relative_to(P.ROOT)}/content/v2. Next: save it on the line")


if __name__ == "__main__":
    cmd, rest = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    try:
        if cmd == "sign":
            sign(rest)
        elif cmd in ("make", "check", "copy") and not rest:
            {"make": make, "check": check, "copy": copy}[cmd]()
        else:
            sys.exit(__doc__)
    except L.PackError as e:
        sys.exit(f"refused: {e}")
