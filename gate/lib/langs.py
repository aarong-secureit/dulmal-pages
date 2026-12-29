"""Languages as downloads (version 0.3.0 and later): one signed list, public/content/lang.json, and the files it names, under langs/ in the content repository.

  python3 -I langs.py check             # what lang/ makes now, by the rules the app and the gate go by; and the list, if it is signed
  python3 -I langs.py list              # the list as it would be now, not signed, to be read by the tests (test/langlist.js)
  python3 -I langs.py tree DIR          # every file it names, written under DIR (which must be empty or not there)
  python3 -I langs.py sign [--kid kN] [--offline]    # writes lang.json. Asks for the content key's passphrase
  python3 -I langs.py copy              # the signed list and all it names into repos/content (then: save it on the line)

A language is written in lang/<code>/ (lang/README.md). Icelandic and English are packages like any other, in the same list and the same form (the maintainer, 2026-12-29); they are written where the game has them built in
(src/locales, src/profiles, src/content, public/audio: here `own`), and a game that has a language built in does not download it. Their folders in lang/ hold only what belongs to another language.
Their calendars, and the packs English starts with, are content packs (packs2.py), as they were.
Each language is cut into parts, and a device fetches only those it needs (src/langget.js):
  interface      the game's own texts
  translations   the puzzles of the other languages in it, and the few puzzles that come translated into it alone
  content        its letters with their names spoken, intro, starters, learner's puzzles, adventure and poems, with recordings and pictures, and what they are in the languages that come with the game
  cal-YYYY-MM    one calendar, with its recordings and pictures

lang.json is an envelope like packs2.json: {kid, payload, sig}. The payload:
  {"format": 1, "kind": "langs", "seq", "issued", "langs": [{"tag", "name", "parts": [{"k", "v", "base", "files": [{"p", "sha256", "size"}]}]}]}
v of a part goes up by itself when its files are otherwise than in the list signed last. base is langs/<tag>/<k>-v<v>/, and p is the file's place in lang/.
Signed with the same content keys, by the same rules (the keys must be current, never an older list, never one from the future). Games of before 0.3.0 never ask for it.
The app applies the same rules (src/langget.js lgVerify): keep the two in step.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import json, re, shutil
import packlib as L
import paths as P
import verify as V

SRC = P.ROOT / "lang"
LIST = P.PUB / "lang.json"
SITE = P.ROOT / "repos" / "content"
BUILT = {"is-GLOBAL": "is", "en-GLOBAL": "en"}         # come with the game too (src/builtin.js), and the names of their files there
ABOUT = P.CONTENT_SRC / "modules.json"
TAG = r"[a-z0-9]{2,3}(?:-[A-Z][a-z]{3})?(?:-(?:[A-Z0-9]{2,3}|GLOBAL))?"
ISTAG = re.compile(rf"^{TAG}\Z")
PART = re.compile(r"^(interface|translations|content|cal-20\d\d-(0[1-9]|1[0-2]))\Z")
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
FILE = re.compile(rf"^({TAG})/((interface|puzzles|letters|content(-20\d\d-\d\d)?|verses|wordtimes|wordinfo)\.json|audio/({UUID}|[0-9a-f]{{8}})\.mp3|letters/\d\d\.mp3|[a-z0-9-]{{1,40}}\.jpg)\Z")
HEX = re.compile(r"^[0-9a-f]{64}\Z")
MOST = {"json": 3 * 1024 * 1024, "mp3": 400 * 1024, "jpg": 400 * 1024}      # bytes of one file
MAX_PART, MAX_FILES, MAX_LANGS = 48 * 1024 * 1024, 3000, 200


def fail(why):
    raise L.PackError(why)


# ---------------------------------------------------------------- the rules

def check_list(m):
    """The payload of lang.json, strict."""
    L._fields(m, {"format": int, "kind": str, "seq": int, "issued": str, "langs": list}, {}, "lang", limits={})
    if m["format"] != 1 or m["kind"] != "langs" or m["seq"] < 1 or not V.real_ts(m["issued"]) or len(m["langs"]) > MAX_LANGS:
        fail(f"lang: format 1, kind langs, seq >= 1, issued UTC, at most {MAX_LANGS} languages")
    tags = set()
    for l in m["langs"]:
        L._fields(l, {"tag": str, "name": str, "parts": list}, {}, "lang: a language", limits={})
        t = l["tag"]
        if not ISTAG.match(t) or t in tags:
            fail(f"lang: {t!r} is no code, or is there twice")
        tags.add(t)
        if not 1 <= len(l["name"]) <= 40 or not 1 <= len(l["parts"]) <= 40:
            fail(f"lang: {t}: a name of at most 40 characters, and 1 to 40 parts")
        ks = set()
        for p in l["parts"]:
            L._fields(p, {"k": str, "v": int, "base": str, "files": list}, {}, f"lang: {t}", limits={})
            w = f"lang: {t} {p['k']}"
            if not PART.match(p["k"]) or p["k"] in ks or not 1 <= p["v"] <= 9999 or p["base"] != f"langs/{t}/{p['k']}-v{p['v']}/" or not 1 <= len(p["files"]) <= MAX_FILES:
                fail(f"{w}: kind, version, place or number of files")
            ks.add(p["k"])
            names, total = set(), 0
            for f in p["files"]:
                L._fields(f, {"p": str, "sha256": str, "size": int}, {}, w, limits={})
                if not FILE.match(f["p"]) or f["p"] in names or not HEX.match(f["sha256"]) or not 1 <= f["size"] <= MOST[f["p"].rsplit(".", 1)[1]]:
                    fail(f"{w}: {f['p']}: name, SHA-256 or size")
                names.add(f["p"])
                total += f["size"]
            if total > MAX_PART:
                fail(f"{w}: more than {MAX_PART >> 20} MB")
            must = {"interface": "interface.json", "translations": "puzzles.json", "content": "letters.json"}.get(p["k"], f"content-{p['k'][4:]}.json")
            if f"{t}/{must}" not in names:
                fail(f"{w}: {t}/{must} is not in it")
        if any(k.startswith("cal-") for k in ks) and "content" not in ks:
            fail(f"lang: {t}: calendars, and no content for them to belong to")
    return m


def check_blob(f, b, w):
    """One file against its line of the list, and that it is what its name says."""
    if len(b) != f["size"] or L.sha256(b) != f["sha256"]:
        fail(f"{w}{f['p']}: size or SHA-256 differs from the list")
    if f["p"].endswith(".mp3"):
        L.check_mp3(b)
    elif f["p"].endswith(".jpg"):
        if b[:3] != b"\xff\xd8\xff" or b[-2:] != b"\xff\xd9":
            fail(f"{w}{f['p']}: no JPEG picture")
    else:
        j = json.loads(b.decode("utf-8"))
        if not isinstance(j, dict) or not isinstance(j.get("tag"), str) or j["tag"] != f["p"].split("/")[0] or not isinstance(j.get("schema", 1), int):
            fail(f"{w}{f['p']}: a language file says which language it is of (tag), and its schema")


def check_files(m, read):
    """Every file of a list payload. read(path beside the list) gives its bytes."""
    for l in m["langs"]:
        for p in l["parts"]:
            for f in p["files"]:
                try:
                    b = read(p["base"] + f["p"])
                except (OSError, KeyError):
                    fail(f"{p['base']}{f['p']}: not there")
                check_blob(f, b, p["base"])


def files_of(m):
    """Every file a list names, as a path beside it."""
    return [p["base"] + f["p"] for l in m["langs"] for p in l["parts"] for f in p["files"]]


class Reader:
    """What a device keeps of this list, over what verify.py Client keeps of the keys: the seq floor, and the list accepted last."""

    def __init__(self, client):
        self.c, self.seq, self.pay = client, 0, None

    def accept(self, env, now):
        L._fields(env, {"kid": str, "payload": str, "sig": str}, {}, "lang.json")
        cur = {k["kid"]: k["pub"] for k in self.c.keys}
        if env["kid"] not in cur:
            fail(f"lang.json: {env['kid']} is not in the current key set {list(cur)}")
        pay = L.b64d(env["payload"])
        if not L.verify(pay, L.b64d(env["sig"]), cur[env["kid"]]):
            fail("lang.json: signature does not verify")
        m = check_list(json.loads(pay.decode("utf-8")))
        if m["seq"] < self.seq:
            fail(f"lang: seq {m['seq']} is lower than {self.seq} (rollback)")
        if m["seq"] == self.seq and self.pay is not None and env["payload"] != self.pay:
            fail(f"lang: another list with the same seq {m['seq']}")
        if m["issued"] < max(self.c.since or "", self.c.gissued or ""):
            fail(f"lang: issued {m['issued']}, before the key set it must follow (replay)")
        if V._epoch(m["issued"]) > V._epoch(now) + V.SKEW:
            fail("lang: issued in the future")
        self.seq, self.pay = m["seq"], env["payload"]
        return m


# ---------------------------------------------------------------- cutting a language into its parts

def dump(j):
    return json.dumps(j, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def said_in(b):
    """What other languages' puzzles and poems are in a language that comes with the game: its file in lang/, and what the old Icelandic poems say in English."""
    f = SRC / b / "puzzles.json"
    j = L.read_json(f) if f.is_file() else {"schema": 1, "tag": b, "q": {}}
    v = P.CONTENT_SRC / f"verses-{BUILT[b]}.json"
    return dump({**j, "verses": {**j.get("verses", {}), **L.read_json(v)}} if v.is_file() else j)


def own(tag):
    """A language that comes with the game, in the same parts as any other: {part: {path: bytes}}, and its name."""
    c, src = BUILT[tag], P.CONTENT_SRC / "" if BUILT[tag] == "is" else P.CONTENT_SRC / BUILT[tag]
    texts, prof = L.read_json(P.ROOT / f"src/locales/{tag}.json"), L.read_json(P.ROOT / f"src/profiles/{c}.json")
    both = lambda a, b: {"is-GLOBAL": a, "en-GLOBAL": b}
    pub = P.ROOT / "public"
    f, cols = {}, []

    def pic(name, at):
        f[f"{tag}/{name}"] = (pub / at).read_bytes()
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
    spares = L.read_json(src / "backdrops.json")
    for x in spares:
        pic(f"{x['id']}.jpg", f"backdrops/{x['id']}.jpg")
    qs, head = L.read_json(src / "puzzles.json"), {"schema": 1, "tag": tag}
    j = {"letters": {**head, "name": texts["name"], **{k: v for k, v in prof.items() if k != "names"}},
         "content": {**head, **L.read_json(ABOUT)[tag], "collections": cols, "puzzles": qs, "spares": spares},
         "wordinfo": {**head, "info": L.read_json(src / "wordinfo.json")}, "wordtimes": {**head, "times": L.read_json(src / "wordtimes.json")}}
    if (src / "verses.json").is_file():
        j["verses"] = {**head, "verses": L.read_json(src / "verses.json")}
    here = {f"{tag}/{n}.json": dump(x) for n, x in j.items()}
    for b in BUILT:
        if b != tag:
            here[f"{b}/puzzles.json"] = said_in(b)
    for x in sorted((pub / "audio" / prof["names"]).glob("[0-9][0-9].mp3")):
        here[f"{tag}/letters/{x.name}"] = x.read_bytes()
    for q in qs:
        here[f"{tag}/audio/{q['id']}.mp3"] = (pub / "audio" / f"{q['id']}.mp3").read_bytes()
    return {"interface": {f"{tag}/interface.json": dump({"schema": 1, **texts})}, "translations": {f"{tag}/puzzles.json": said_in(tag)}, "content": {**here, **f}}, texts["name"]


def parts_of(tag):
    """{part: {path in lang/: bytes}} of one language, and its name."""
    d = SRC / tag
    has = lambda n, t=tag: (SRC / t / n).is_file()
    raw = lambda n, t=tag: dump(L.read_json(SRC / t / n))            # without the spaces it is written with
    out, name = {}, None
    if has("interface.json"):
        out["interface"] = {f"{tag}/interface.json": raw("interface.json")}
        name = L.read_json(d / "interface.json").get("name")
    if has("puzzles.json"):
        out["translations"] = {f"{tag}/puzzles.json": raw("puzzles.json")}
        for b in BUILT:                                              # puzzles of the game's own languages that come translated into this one alone
            if has("content.json", b) and L.read_json(SRC / b / "content.json").get("translated") == tag:
                out["translations"][f"{b}/content.json"] = raw("content.json", b)
    if has("letters.json") and has("content.json"):
        c = L.read_json(d / "content.json")
        name = name or L.read_json(d / "letters.json").get("name")
        cals = [x for x in c["collections"] if x.get("ev")]
        rest = [x for x in c["collections"] if not x.get("ev")]
        body = lambda cols: [q for q in c["puzzles"] if q["c"] in {x["id"] for x in cols}]
        clip = lambda i: {f"{tag}/audio/{i}.mp3": (d / "audio" / f"{i}.mp3").read_bytes()} if (d / "audio" / f"{i}.mp3").is_file() else {}

        def rest_of(cols, qs):
            f = {}
            for q in qs:
                f.update(clip(q["id"]))
            for x in cols:
                for k in ("picture", "map"):
                    if x.get(k):
                        f[f"{tag}/{x[k]}"] = (d / x[k]).read_bytes()
            return f
        f = {f"{tag}/letters.json": raw("letters.json"), f"{tag}/content.json": dump({**c, "collections": rest, "puzzles": body(rest)})}
        for n in ("verses.json", "wordtimes.json", "wordinfo.json"):
            if has(n):
                f[f"{tag}/{n}"] = raw(n)
        for b in BUILT:                                              # what its puzzles and poems say, in the languages that come with the game
            if has("puzzles.json", b):
                f[f"{b}/puzzles.json"] = said_in(b)
        for x in sorted((d / "letters").glob("[0-9][0-9].mp3")) if (d / "letters").is_dir() else ():
            f[f"{tag}/letters/{x.name}"] = x.read_bytes()
        f.update(rest_of(rest, body(rest)))
        for v in L.read_json(d / "verses.json")["verses"] if has("verses.json") else ():
            f.update(clip(v["id"]))
        out["content"] = f
        for x in cals:                                               # beside the file that speaks for the language (src/found.js): no intro in it
            own = {k: c[k] for k in ("schema", "tag", "translated", "last", "clips") if k in c}
            out[f"cal-{x['ev']}"] = {f"{tag}/content-{x['ev']}.json": dump({**own, "collections": [x], "puzzles": body([x])}), **rest_of([x], body([x]))}
    return out, name


def signed():
    return json.loads(L.b64d(L.read_json(LIST)["payload"])) if LIST.exists() else None


def build(seq):
    """(the list of what lang/ makes now, {path beside the list: bytes})."""
    was = {(l["tag"], p["k"]): p for l in (signed() or {"langs": []})["langs"] for p in l["parts"]}
    langs, tree = [], {}
    dirs = sorted(x.name for x in SRC.iterdir() if x.is_dir() and x.name not in BUILT) if SRC.is_dir() else []
    for tag in [*(BUILT if ABOUT.exists() else ()), *dirs]:
        cut, name = own(tag) if tag in BUILT else parts_of(tag)
        if not cut:
            continue
        parts = []
        for k, files in cut.items():
            l = [{"p": n, "sha256": L.sha256(b), "size": len(b)} for n, b in files.items()]
            old = was.get((tag, k))
            v = 1 if not old else old["v"] if old["files"] == l else old["v"] + 1
            base = f"langs/{tag}/{k}-v{v}/"
            parts.append({"k": k, "v": v, "base": base, "files": l})
            tree.update({base + n: b for n, b in files.items()})
        langs.append({"tag": tag, "name": name or tag, "parts": parts})
    return check_list({"format": 1, "kind": "langs", "seq": seq, "issued": V.now_ts(), "langs": langs}), tree


# ---------------------------------------------------------------- the commands

def reader(now):
    c = V.Client(L.load_app_keys())
    why = c.apply_chain(L.read_chain(P.KEYCHAIN), now)[1]
    if why:
        fail(f"keys.json stops: {why}")
    return Reader(c)


def said(m):
    for l in m["langs"]:
        print(f"  {l['tag']}: " + ", ".join(f"{p['k']} v{p['v']} {sum(f['size'] for f in p['files']) / 1e6:.1f} MB" for p in l["parts"]))


def check():
    now = V.now_ts()
    m, tree = build(1)
    check_files(m, tree.__getitem__)
    if not LIST.exists():
        said(m)
        print(f"{len(m['langs'])} languages ok. The list is not signed yet: langs.py sign")
        return
    s = reader(now).accept(L.read_json(LIST), now)
    print(f"lang.json: seq {s['seq']}, {len(s['langs'])} languages, signed and ok")
    if s["langs"] != m["langs"]:
        print("note: lang/ has changed since it was signed: langs.py sign, then copy")


def live_seq():
    """The seq of the list the line, or the players, get now. 0 where there is none yet."""
    import sign_updates as S
    ch = json.loads((P.ROOT / "version.json").read_text()).get("channel", "") if (P.ROOT / "version.json").exists() else ""
    E = type("At", (), {"mark": "all", "sub": ch + "/" if ch else "", "name": "languages"})()
    return S.live_seq(E, "lang.json") or 0


def sign(a):
    import sign_updates as S
    a, want, offline = list(a), None, "--offline" in a
    a = [x for x in a if x != "--offline"]
    if a[:1] == ["--kid"] and len(a) == 2:
        want = a[1]
    elif a:
        sys.exit(__doc__)
    kid = S.pick_kid(want)
    m, tree = build(max((signed() or {"seq": 0})["seq"], 0 if offline else live_seq()) + 1)
    check_files(m, tree.__getitem__)      # nothing is signed that the app would not take
    pay = L.dumps(m)
    sig = L.sign(pay, L.signer_key(kid))
    if not L.verify(pay, sig, L.spki_b64(L.signer_key(kid))):
        fail("fresh signature does not verify")
    LIST.write_text(json.dumps({"kid": kid, "payload": L.b64(pay), "sig": L.b64(sig)}) + "\n")
    said(m)
    print(f"{LIST.relative_to(P.ROOT)}: seq {m['seq']}, {len(m['langs'])} languages, signed by {kid}. Next: langs.py check, then langs.py copy")


def write_tree(m, tree, to):
    for n in files_of(m):
        (to / n).parent.mkdir(parents=True, exist_ok=True)
        (to / n).write_bytes(tree[n])


def copy():
    """The signed list and what it names into the content repository. Nothing else there is touched, but langs/ holds only what is listed."""
    now = V.now_ts()
    if not (SITE / ".git").exists():
        fail(f"{SITE.relative_to(P.ROOT)} is not here (repos/README.md)")
    if not LIST.exists():
        fail("lang.json is not signed yet")
    s = reader(now).accept(L.read_json(LIST), now)
    m, tree = build(s["seq"])
    if m["langs"] != s["langs"]:
        fail("lang/ has changed since the list was signed: langs.py sign first")
    names = set(files_of(s))
    for f in list((SITE / "langs").rglob("*")) if (SITE / "langs").is_dir() else ():
        if f.is_file() and str(f.relative_to(SITE)) not in names:
            f.unlink()
    write_tree(s, tree, SITE)
    for n in ("lang.json", "keys.json"):
        shutil.copyfile(P.PUB / n, SITE / n)
    for d in sorted((x for x in (SITE / "langs").rglob("*") if x.is_dir()), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    check_files(s, lambda n: (SITE / n).read_bytes())
    print(f"{len(names)} files and the list are in {SITE.relative_to(P.ROOT)}. Next: save it on the line")


def tree_to(a):
    to = Path(a)
    if to.exists() and any(to.iterdir()):
        fail(f"{to} is not empty")
    m, tree = build(1)
    write_tree(m, tree, to)
    print(f"{len(files_of(m))} files in {to}")


if __name__ == "__main__":
    cmd, rest = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    try:
        if cmd == "sign":
            sign(rest)
        elif cmd == "tree" and len(rest) == 1:
            tree_to(rest[0])
        elif cmd == "list" and not rest:
            print(L.dumps(build(1)[0]).decode())
        elif cmd in ("check", "copy") and not rest:
            {"check": check, "copy": copy}[cmd]()
        else:
            sys.exit(__doc__)
    except L.PackError as e:
        sys.exit(f"refused: {e}")
