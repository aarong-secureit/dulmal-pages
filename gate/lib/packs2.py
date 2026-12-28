"""The packs of version 0.3.0 and later: one signed list for all languages, public/content/packs2.json, and its packs under packs2/.

  python3 -I packs2.py make             # every built pack in the catalogs (make_pack.py) in the new form, into public/content/packs2/
  python3 -I packs2.py check            # what is there: the packs, and the list if it is signed, as the app and the gate take them
  python3 -I packs2.py list             # the list as it would be now, not signed, to be read by the tests (test/packlist.js)
  python3 -I packs2.py sign [--kid kN] [--offline]    # writes packs2.json. Asks for the content key's passphrase
  python3 -I packs2.py copy             # what the signed list names, and the list, into repos/content (then: npm run line -- save "…")

Packs are still BUILT with make_pack.py, from content-src/, into packs/ and en/packs/ and the two catalogs. `make` turns each into the new form: the
same puzzles, clips and pictures, byte for byte; only pack.json is written anew. A pack is left out while its catalog entry says "hold": "why".

Build 6 (0.2.31) and before read updates.json and en/updates.json, and refuse this list by its format. Those two lists and their packs are left as they
are (sign_updates.py can still take something down there). The game takes nothing that is not of format 2, so nothing of theirs is used any more.

What is new, beside the README's "updates.json" and "pack.json" (docs/superpowers/specs/2026-12-28-one-game-design.md, "What a pack must say"):
  the list   {"format": 2, "kind": "packs", "seq", "issued", "packs", "gone"?}. seq counts by itself, from 1
  a pack     lang: the language of its puzzles, by its full code; to: what they are translated into; base: packs2/<id>-v<v>/; its picture in covers/, for all languages
    series   what a calendar and an adventure belong to, whatever language: cal-<month>-<a|b> (Year A is the odd years) and adv-<name>. Always there, and on no other pack
    need     a language cannot be played without it: "intro", "start", "learn" (for learners), "verse", "adventure". In place of core. Never on a calendar: this month's is
             always needed
  pack.json  says format 2, lang, to and series too, as the list does
Two packs of one language are never of one series; adventures of one series have the same map (places, ways and prizes: maintainer/series.json).
The app applies the same rules (src/packs.js pkVerify, pkCheck): keep the two in step.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import json, re, shutil
import packlib as L
import paths as P
import verify as V

LIST = P.PUB / "packs2.json"
PACKS = P.PUB / "packs2"
SITE = P.ROOT / "repos" / "content"                    # the content repository, on the line's branch
SERIES = P.ROOT / "maintainer" / "series.json"
TAG = re.compile(r"^[a-z0-9]{2,3}(-[A-Z][a-z]{3})?(-([A-Z0-9]{2,3}|GLOBAL))?\Z")
SER = re.compile(r"^(cal-(0[1-9]|1[0-2])-[ab]|adv-[a-z0-9]{2,20})\Z")
NEED = {"intro": "std", "start": "std", "learn": "std", "verse": "verse", "adventure": "adv"}     # and the kind of pack that can be it
MAX_LIST = 1000
LANG = {"is": ("is-GLOBAL", "en-GLOBAL"), "en": ("en-GLOBAL", "is-GLOBAL")}                      # of the two catalogs: the puzzles, and what they are translated into


def cal_series(ev):
    return f"cal-{ev[5:]}-{L.cal_year(ev).lower()}"


def fail(why):
    raise L.PackError(why)


# ---------------------------------------------------------------- the rules

def check_list(m):
    """The payload of packs2.json, strict."""
    L._fields(m, {"format": int, "kind": str, "seq": int, "issued": str, "packs": list}, {"gone": list}, "packs2", limits={})
    if m["format"] != 2 or m["kind"] != "packs" or m["seq"] < 1 or not V.real_ts(m["issued"]) or len(m["packs"]) > MAX_LIST:
        fail(f"packs2: format 2, kind packs, seq >= 1, issued UTC, at most {MAX_LIST} packs")
    old, series = [], set()
    for p in m["packs"]:
        if not isinstance(p, dict):
            fail("packs2: a pack is an object")
        w = f"packs2: {p.get('id')}"
        for k in ("lang", "to"):
            if not isinstance(p.get(k), str) or not TAG.match(p[k]):
                fail(f"{w}: {k} is a language by its full code")
        if p["lang"] == p["to"]:
            fail(f"{w}: translated into its own language")
        kind, s = p.get("kind"), p.get("series")
        if (kind in ("event", "adv")) != ("series" in p):
            fail(f"{w}: a calendar and an adventure have a series, and no other pack")
        if s is not None:
            if not isinstance(s, str) or not SER.match(s) or s.startswith("cal-") != (kind == "event"):
                fail(f"{w}: series")
            if kind == "event" and (not L.EV.match(str(p.get("ev"))) or s != cal_series(p["ev"])):
                fail(f"{w}: the series of {p.get('ev')} is not {s}")
            if (p["lang"], s) in series:
                fail(f"{w}: two packs of {p['lang']} in {s}")
            series.add((p["lang"], s))
        if "need" in p and NEED.get(p["need"] if isinstance(p["need"], str) else None) != kind:
            fail(f"{w}: need {p['need']!r} on a pack of kind {kind}")
        base = p.get("base")
        if base != f"packs2/{p.get('id')}-v{p.get('v')}/":
            fail(f"{w}: base")
        if "core" in p:
            fail(f"{w}: core is of format 1")
        old.append({**{k: v for k, v in p.items() if k not in ("lang", "to", "series", "need")}, "base": base[0:5] + base[6:]})
    # all the rest is as it was: ids, versions, times, names, files and their sizes, what is taken down
    for i in range(0, max(1, len(old)), L.MAX_PACKS):
        V.check_manifest({"format": 1, "seq": m["seq"], "issued": m["issued"], "packs": old[i:i + L.MAX_PACKS], **({"gone": m["gone"]} if "gone" in m else {})})
    if len({p["id"] for p in m["packs"]}) != len(m["packs"]):
        fail("packs2: a pack is there twice")
    return m


def as_old(pk):
    """pack.json in the form the older rules know, once what is new in it has been looked at (check_pack)."""
    if not isinstance(pk, dict) or pk.get("format") != 2:
        fail("pack.json: format 2")
    return {**{k: v for k, v in pk.items() if k not in ("lang", "to", "series")}, "format": 1}


def base_of(lang):
    E = next((P.EDITIONS[c] for c, (g, _) in LANG.items() if g == lang), None)
    return L.base_ids(E) if E else (set(), set())


def check_pack(p, blobs):
    """One pack of the list against its files (name -> bytes): exactly those listed, and each what it says it is. Returns pack.json."""
    w = p["base"]
    if sorted(blobs) != sorted(f["p"] for f in p["files"]):
        fail(f"{w}: files do not match the list")
    for f in p["files"]:
        b = blobs[f["p"]]
        if len(b) != f["size"] or L.sha256(b) != f["sha256"]:
            fail(f"{w}{f['p']}: size or SHA-256 differs from the list")
    pk = json.loads(blobs["pack.json"].decode("utf-8"))
    old = as_old(pk)
    if any(pk.get(k) != p.get(k) for k in ("lang", "to", "series")):
        fail(f"{w}pack.json: lang, to or series differs from the list")
    L.validate_pack(old, *base_of(p["lang"]), warn=False)
    if (pk["pack"], pk["v"], pk["ts"], L.pack_count(pk)) != (p["id"], p["v"], p["ts"], p["n"]):
        fail(f"{w}pack.json: id, v, ts or count differs from the list")
    if [f["p"] for f in p["files"]] != L.pack_files(pk):
        fail(f"{w}: the order of the files")
    for kind, k in (("event", "ev"), ("adv", "adv")):
        if (p["kind"] == kind) != any(k in c for c in pk["cols"]):
            fail(f"{w}: kind and {k} disagree")
    if (p["kind"] == "verse") != ("vs" in pk) or p["kind"] == "event" and {c["ev"] for c in pk["cols"] if "ev" in c} != {p["ev"]}:
        fail(f"{w}: what it holds is not what the list says")
    for n, b in blobs.items():
        if n.endswith(".mp3"):
            L.check_mp3(b)
        elif n.endswith(".pic.jpg"):
            L.check_pic(b, any(c["id"] == n[:-8] and "adv" in c for c in pk["cols"]))
        elif n.endswith(".jpg"):
            L.check_jpeg(b)
    return pk


def check_files(m, root):
    """Every pack of a list payload, and the packs' pictures, as they lie under root. Returns {pack id: pack.json}."""
    out = {}
    for p in m["packs"]:
        d = root / p["base"]
        out[p["id"]] = check_pack(p, {f.name: f.read_bytes() for f in d.iterdir()} if d.is_dir() else {})
        if "cover" in p:
            n = L.cover_file(p["id"], p["cover"]["sha256"])
            b = (root / n).read_bytes()
            if len(b) != p["cover"]["size"] or L.sha256(b) != p["cover"]["sha256"]:
                fail(f"{n}: size or SHA-256 differs from the list")
            L.check_cover(b)
    maps = {}
    for p in m["packs"]:
        if p["kind"] == "adv":
            maps.setdefault(p["series"], []).append((p["id"], road(out[p["id"]]["cols"][0]["adv"])))
    for s, l in maps.items():
        if any(r != l[0][1] for _, r in l):
            fail(f"{s}: the maps of {', '.join(i for i, _ in l)} are not alike")
    return out


def road(adv):
    """An adventure's map, whatever language: its places, where each leads and what it pays."""
    return adv["ps"], [(n["n"], n["next"], n.get("prize")) for n in adv["nodes"]]


def files_of(m):
    """Every file a list names, as a path beside it."""
    return [p["base"] + f["p"] for p in m["packs"] for f in p["files"]] + [L.cover_file(p["id"], p["cover"]["sha256"]) for p in m["packs"] if "cover" in p]


class Reader:
    """What a device keeps of this list, over what verify.py Client keeps of the keys: the seq floor, and the list accepted last."""

    def __init__(self, client):
        self.c, self.seq, self.pay = client, 0, None

    def accept(self, env, now):
        L._fields(env, {"kid": str, "payload": str, "sig": str}, {}, "packs2.json")
        cur = {k["kid"]: k["pub"] for k in self.c.keys}
        if env["kid"] not in cur:
            fail(f"packs2.json: {env['kid']} is not in the current key set {list(cur)}")
        pay = L.b64d(env["payload"])
        if not L.verify(pay, L.b64d(env["sig"]), cur[env["kid"]]):
            fail("packs2.json: signature does not verify")
        m = check_list(json.loads(pay.decode("utf-8")))
        if m["seq"] < self.seq:
            fail(f"packs2: seq {m['seq']} is lower than {self.seq} (rollback)")
        if m["seq"] == self.seq and self.pay is not None and env["payload"] != self.pay:
            fail(f"packs2: another list with the same seq {m['seq']}")
        if m["issued"] < max(self.c.since or "", self.c.gissued or ""):
            fail(f"packs2: issued {m['issued']}, before the key set it must follow (replay)")
        if V._epoch(m["issued"]) > V._epoch(now) + V.SKEW:
            fail("packs2: issued in the future")
        self.seq, self.pay = m["seq"], env["payload"]
        return m


# ---------------------------------------------------------------- making and signing

def needs(meta):
    """What a pack marked core in a catalog is needed for."""
    return {"std": "start", "verse": "verse", "adv": "adventure"}[meta["kind"]] if meta.get("core") else None


def adv_series(lang, col):
    s = L.read_json(SERIES) if SERIES.exists() else {}
    return next((k for k, v in s.items() if v.get("versions", {}).get(lang) == col), None)


def entries(warn=print):
    """[(catalog entry, edition, the pack in its older form, its folder)] of all that are to be in the list, in the catalogs' order."""
    out = []
    for code, E in P.EDITIONS.items():
        for pid, meta in (L.read_json(E.CATALOG) if E.CATALOG.exists() else {}).items():
            if meta.get("hold"):
                warn(f"left out: {meta['name']['en']} ({pid}): {meta['hold']}")
                continue
            d = E.PACKS / f"{pid}-v{meta['v']}"
            out.append((pid, meta, E, code, d))
    return out


def body_of(pid, meta, code, d):
    old = json.loads((d / "pack.json").read_bytes())
    lang, to = LANG[code]
    s = cal_series(meta["ev"]) if meta["kind"] == "event" else adv_series(lang, old["cols"][0]["id"]) if meta["kind"] == "adv" else None
    if meta["kind"] == "adv" and not s:
        fail(f"{pid}: which series is this adventure of? Write it in maintainer/series.json")
    return {"format": 2, **{k: old[k] for k in ("pack", "v", "ts")}, "lang": lang, "to": to, **({"series": s} if s else {}), **{k: v for k, v in old.items() if k not in ("format", "pack", "v", "ts")}}


def make():
    """packs2/ anew, from the built packs. A folder there that no catalog has any more is taken away."""
    want = set()
    for pid, meta, E, code, d in entries():
        body = body_of(pid, meta, code, d)
        out = PACKS / d.name
        want.add(d.name)
        names = L.pack_files(body)
        if sorted(f.name for f in d.iterdir()) != sorted(names):
            fail(f"{d.name}: files on disk do not match pack.json")
        out.mkdir(parents=True, exist_ok=True)
        for f in out.iterdir():
            if f.name not in names:
                f.unlink()
        (out / "pack.json").write_bytes(L.dumps(body))
        for n in names[1:]:
            shutil.copyfile(d / n, out / n)
        if "cover" in meta:
            n = L.cover_file(pid, meta["cover"]["sha256"])
            if E.PUB != P.PUB:
                (P.PUB / n).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(E.PUB / n, P.PUB / n)
    for f in PACKS.iterdir() if PACKS.is_dir() else ():
        if f.is_dir() and f.name not in want:
            shutil.rmtree(f)
            print(f"taken away: packs2/{f.name}")
    m = payload(1)
    check_files(check_list(m), P.PUB)
    print(f"{len(m['packs'])} packs in packs2/: " + ", ".join(f"{sum(p['lang'] == g for p in m['packs'])} {g}" for g, _ in LANG.values()) + ". Next: packs2.py sign.")


def payload(seq):
    """The list of what lies in packs2/, for the catalogs as they are now."""
    packs = []
    for pid, meta, E, code, d in entries(warn=lambda *a: None):
        body, dir2 = body_of(pid, meta, code, d), PACKS / d.name
        if not dir2.is_dir() or (dir2 / "pack.json").read_bytes() != L.dumps(body):
            fail(f"packs2/{d.name} is not as the catalogs and the built packs are now: run packs2.py make")
        need = needs(meta)
        packs.append({"id": pid, "v": body["v"], "ts": body["ts"], "kind": meta["kind"], "lang": body["lang"], "to": body["to"], **({"ev": meta["ev"]} if "ev" in meta else {}),
                      **({"series": body["series"]} if "series" in body else {}), **({"need": need} if need else {}), "name": meta["name"], "desc": meta["desc"], "n": L.pack_count(body),
                      "base": f"packs2/{d.name}/", "files": [{"p": n, "sha256": L.sha256((dir2 / n).read_bytes()), "size": (dir2 / n).stat().st_size} for n in L.pack_files(body)],
                      **({"soon": meta["soon"]} if meta.get("soon", "") > V.now_ts() else {}), **({"cover": meta["cover"]} if "cover" in meta else {})})
    gone = sorted({x for E in P.EDITIONS.values() if E.GONE.exists() for x in L.read_json(E.GONE)})
    return {"format": 2, "kind": "packs", "seq": seq, "issued": V.now_ts(), "packs": packs, **({"gone": gone} if gone else {})}


def signed(f):
    return json.loads(L.b64d(L.read_json(f)["payload"])) if f.exists() else None


def reader(now):
    """A device of today, with the keys of the app and of keys.json."""
    c = V.Client(L.load_app_keys())
    why = c.apply_chain(L.read_chain(P.KEYCHAIN), now)[1]
    if why:
        fail(f"keys.json stops: {why}")
    return Reader(c)


def check():
    now = V.now_ts()
    if not LIST.exists():
        m = check_list(payload(1))
        check_files(m, P.PUB)
        print(f"{len(m['packs'])} packs ok. The list is not signed yet: packs2.py sign")
        return
    m = reader(now).accept(L.read_json(LIST), now)
    check_files(m, P.PUB)
    print(f"packs2.json: seq {m['seq']}, {len(m['packs'])} packs, signed and ok")
    as_now = payload(m["seq"])
    if [as_now[k] for k in ("packs",)] != [m["packs"]] or as_now.get("gone") != m.get("gone"):
        print("note: the catalogs have changed since it was signed: packs2.py make, then sign")


def live_seq():
    """The seq of the list the line, or the players, get now. 0 where there is none yet."""
    import sign_updates as S
    ch = json.loads((P.ROOT / "version.json").read_text()).get("channel", "") if (P.ROOT / "version.json").exists() else ""
    E = type("At", (), {"mark": "all", "sub": ch + "/" if ch else "", "name": "0.3.0"})()
    return S.live_seq(E, "packs2.json") or 0


def sign(a):
    import sign_updates as S
    a, want, offline = list(a), None, "--offline" in a
    a = [x for x in a if x != "--offline"]
    if a[:1] == ["--kid"] and len(a) == 2:
        want = a[1]
    elif a:
        sys.exit(__doc__)
    kid = S.pick_kid(want)
    seq = max((signed(LIST) or {"seq": 0})["seq"], 0 if offline else live_seq()) + 1
    m = check_list(payload(seq))
    check_files(m, P.PUB)              # nothing is signed that the app would not take
    pay = L.dumps(m)
    sig = L.sign(pay, L.signer_key(kid))
    if not L.verify(pay, sig, L.spki_b64(L.signer_key(kid))):
        fail("fresh signature does not verify")
    LIST.write_text(json.dumps({"kid": kid, "payload": L.b64(pay), "sig": L.b64(sig)}) + "\n")
    print(f"{LIST.relative_to(P.ROOT)}: seq {seq}, {len(m['packs'])} packs, signed by {kid}. Next: packs2.py check, then packs2.py copy")


def copy():
    """The signed list and what it names into the content repository. Nothing else there is touched, but packs2/ holds only what is listed."""
    now = V.now_ts()
    if not (SITE / ".git").exists():
        fail(f"{SITE.relative_to(P.ROOT)} is not here (repos/README.md)")
    if not LIST.exists():
        fail("packs2.json is not signed yet")
    m = reader(now).accept(L.read_json(LIST), now)
    check_files(m, P.PUB)
    names = files_of(m)
    for f in (SITE / "packs2").rglob("*") if (SITE / "packs2").is_dir() else ():
        if f.is_file() and str(f.relative_to(SITE)) not in names:
            f.unlink()
    for n in names + ["packs2.json", "keys.json"]:
        (SITE / n).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(P.PUB / n, SITE / n)
    for d in sorted((SITE / "packs2").iterdir()):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    check_files(m, SITE)
    print(f"{len(names)} files and the list are in {SITE.relative_to(P.ROOT)}. Next: npm run line -- save \"…\"")


if __name__ == "__main__":
    cmd, rest = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    try:
        if cmd == "sign":
            sign(rest)
        elif cmd == "list" and not rest:
            print(L.dumps(check_list(payload(1))).decode())
        elif cmd in ("make", "check", "copy") and not rest:
            {"make": make, "check": check, "copy": copy}[cmd]()
        else:
            sys.exit(__doc__)
    except L.PackError as e:
        sys.exit(f"refused: {e}")
