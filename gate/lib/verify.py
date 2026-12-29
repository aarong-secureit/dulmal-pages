"""Check what is about to be published exactly as the app will: the key chain keys.json from the app's built-in
keys, updates.json with the resulting key set, then every listed pack file (size, SHA-256, pack.json, MP3 header).

  python3 -I verify.py              # public/content/ as it stands; exit 1 on any failure
  python3 -I verify.py --ed en      # one edition only (is: Icelandic, en: English)

Without --ed both editions are checked: the Icelandic list public/content/updates.json, which must be there, and the
English list public/content/en/updates.json if it is there, and app.json if it is there (sign_app.py). Each list is read as a device of its own edition reads it
(the edition mark "ed" in the signed payload, README.md "Client rules"), so a list sitting at the other edition's
address fails here. These two lists are what Build 6 (0.2.31) and before read; packs2.json, of 0.3.0 and later, is checked too
when it is there (packs2.py), and so is lang.json, the languages that are downloaded (langs.py).

The Client class is a reference model of the app's rules (README.md "Client rules"), state included: the
self-test drives it through rotation, gaps, forged entries, root resets and stale devices. It is not the app's code.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calendar, json, re, time
import packlib as L
import paths as P

MAX_CHAIN = 1000     # entries in keys.json
SKEW = 2 * 86400     # issued may be at most two days ahead of the device clock


def now_ts():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _epoch(ts):
    return calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))


def real_ts(ts):
    """The pattern and a real moment: 2099-99-99T99:99:99Z fits the pattern and is none (the app refuses it too)."""
    if not isinstance(ts, str) or not L.TS.match(ts):
        return False
    try:
        _epoch(ts)
    except (ValueError, OverflowError):
        return False
    return True


def check_manifest(m, ed=None):
    """updates.json payload, strict (same as the app's pkVerify). ed: the edition mark the reader expects. None is the
    Icelandic edition, whose list has no "ed" field at all (its payload is what it always was); "en" is the English
    edition, whose list must carry "ed": "en". Anything else refuses the whole list: this is what stops a validly
    signed list of one edition from being served at the other's address."""
    if isinstance(m, dict):
        if ed is None and "ed" in m:
            raise L.PackError(f"updates: this list is marked for another edition (ed {m['ed']!r}); "
                              "the Icelandic list carries no ed")
        if ed is not None and m.get("ed") != ed:
            raise L.PackError(f"updates: this is not the {ed} edition's list: ed must be {ed!r}, "
                              + (f"it is {m['ed']!r}" if "ed" in m else "there is none (the Icelandic list?)"))
    L._fields(m, {"format": int, "seq": int, "issued": str, "packs": list, **({"ed": str} if ed else {})},
              {"gone": list}, "updates", limits={})
    # gone: content taken down, by id (a puzzle's, a collection's or a pack's). Not empty, no id twice, and never a
    # pack the same list still carries.
    if "gone" in m:
        g = m["gone"]
        if (not 1 <= len(g) <= L.MAX_GONE or len(set(map(str, g))) != len(g)
                or not all(isinstance(x, str) and (L.CID.match(x) or L.QID.match(x)) for x in g)
                or any(isinstance(p, dict) and p.get("id") in g for p in m["packs"])):
            raise L.PackError("updates: gone is a list of 1 to 2000 different puzzle, collection or pack ids, "
                              "none of them a pack this list carries")
    if m["format"] != 1 or m["seq"] < 1 or not real_ts(m["issued"]) or len(m["packs"]) > L.MAX_PACKS:
        raise L.PackError("updates: format 1, seq >= 1, issued UTC, at most 200 packs")
    ids = set()
    for p in m["packs"]:
        L._fields(p, {"id": str, "v": int, "ts": str, "kind": str, "name": dict, "desc": dict, "n": int, "base": str,
                      "files": list}, {"ev": str, "core": bool, "soon": str, "cover": dict}, "updates.packs[]")
        # soon: not to be installed before this moment (UTC). cover: the pack's own picture in the content manager
        if "soon" in p and not real_ts(p["soon"]):
            raise L.PackError(f"updates: pack entry {p.get('id')}: soon is a real UTC time such as 2027-01-01T00:00:00Z")
        if "cover" in p:
            L._fields(p["cover"], {"sha256": str, "size": int}, {}, f"{p.get('id')}.cover")
            if not L.HEX64.match(p["cover"]["sha256"]) or not 1 <= p["cover"]["size"] <= L.MAX_COVER:
                raise L.PackError(f"updates: pack entry {p.get('id')}: its picture is at most {L.MAX_COVER // 1024} KB")
        if "core" in p and (p["core"] is not True or p["kind"] == "event"):
            raise L.PackError(f"updates: pack entry {p.get('id')}: core is true or left out, never on a calendar")
        if (not L.CID.match(p["id"]) or p["id"] in ids or not 1 <= p["v"] <= 9999 or not L.TS.match(p["ts"])
                or p["kind"] not in ("std", "event", "verse", "adv") or (p["kind"] == "event") != ("ev" in p)
                or ("ev" in p and not L.EV.match(p["ev"])) or p["base"] != f"packs/{p['id']}-v{p['v']}/"
                or not 1 <= p["n"] <= (L.VS_MAX if p["kind"] == "verse" else L.ADV_MAX if p["kind"] == "adv" else 2000)
                or (len(p["files"]) != 1 if p["kind"] == "verse"
                    else not p["n"] + 1 <= len(p["files"]) <= p["n"] + 1 + L.MAX_BG + L.MAX_PIC)):
            raise L.PackError(f"updates: pack entry {p.get('id')}")
        for k, lim in (("name", 40), ("desc", 160)):
            L._fields(p[k], {"is": str, "en": str}, {}, f"{p['id']}.{k}", limits={})
            if not all(0 < L.jslen(x) <= lim for x in p[k].values()):   # as the app counts (UTF-16)
                raise L.PackError(f"{p['id']}.{k}: 1..{lim} characters")
        names = set()
        for i, f in enumerate(p["files"]):
            L._fields(f, {"p": str, "sha256": str, "size": int}, {}, f"{p['id']}.files[{i}]")
            ok = L.HEX64.match(f["sha256"]) and f["size"] >= 1 and f["p"] not in names
            if i == 0:
                ok = ok and f["p"] == "pack.json" and f["size"] <= L.MAX_PACK_JSON
            elif i <= p["n"]:
                ok = ok and f["p"].endswith(".mp3") and L.QID.match(f["p"][:-4]) and f["size"] <= L.MAX_MP3
            elif f["p"].endswith(".pic.jpg"):
                ok = ok and L.CID.match(f["p"][:-8]) and f["size"] <= L.MAX_PIC_JPG
            else:
                ok = ok and f["p"].endswith(".jpg") and L.CID.match(f["p"][:-4]) and f["size"] <= L.MAX_JPG
            if not ok:
                raise L.PackError(f"{p['id']}.files[{i}]")
            names.add(f["p"])
        if sum(f["size"] for f in p["files"]) > L.MAX_PACK:
            raise L.PackError(f"{p['id']}: the pack's files together are over {L.MAX_PACK // (1024 * 1024)} MB")
        ids.add(p["id"])
    return m


APP_STORES = ("android", "ios")
APP_VERSION = re.compile(r"^(0|[1-9]\d{0,2})\.(0|[1-9]\d{0,2})\.(0|[1-9]\d{0,4})\Z")
APP_SERIES = re.compile(r"^[a-z]{2,20}\Z")
MAX_APP_COLS = 1000    # collections of one edition
MAX_APP_VERS = 200     # versions of one store


def ver(v):
    return tuple(map(int, v.split(".")))


def check_app(m):
    """app.json payload, strict (same as the app's appCheck). One file for both editions and both stores:
    {"format": 1, "kind": "app", "seq", "issued", "stores": {"android"?: [{"v", "crit"?: true}, …], "ios"?: …},
     "cols": {"is": [{"id", "name", "en", "d", "ed", "series"?, "no"?, "in": [{"id": pack, "n": puzzles}]}], "en": […]}}"""
    L._fields(m, {"format": int, "kind": str, "seq": int, "issued": str, "stores": dict, "cols": dict}, {}, "app", limits={})
    if m["format"] != 1 or m["kind"] != "app" or m["seq"] < 1 or not real_ts(m["issued"]):
        raise L.PackError("app: format 1, kind app, seq >= 1, issued UTC")
    L._fields(m["stores"], {}, {s: list for s in APP_STORES}, "app.stores", limits={})
    for s, l in m["stores"].items():          # every version that store has let out, oldest first
        if not 1 <= len(l) <= MAX_APP_VERS:
            raise L.PackError(f"app.stores.{s}: 1 to {MAX_APP_VERS} versions")
        for x in l:
            L._fields(x, {"v": str}, {"crit": bool}, f"app.stores.{s}[]", limits={})
            if not APP_VERSION.match(x["v"]) or x.get("crit", True) is not True:
                raise L.PackError(f"app.stores.{s}: v is a version such as 0.2.30, crit is true or left out")
        if any(ver(a["v"]) >= ver(b["v"]) for a, b in zip(l, l[1:])):
            raise L.PackError(f"app.stores.{s}: oldest first, none twice")
    L._fields(m["cols"], {"is": list, "en": list}, {}, "app.cols", limits={})
    for e, cols in m["cols"].items():
        ids = set()
        if len(cols) > MAX_APP_COLS:
            raise L.PackError(f"app.cols.{e}: at most {MAX_APP_COLS}")
        for c in cols:
            w = f"app.cols.{e}[]"
            L._fields(c, {"id": str, "name": str, "en": str, "d": str, "ed": str, "in": list}, {"series": str, "no": int}, w, limits={})
            if not L.CID.match(c["id"]) or c["id"] in ids or ("series" in c) != ("no" in c):
                raise L.PackError(f"{w}: {c['id']}")
            if "no" in c and not (APP_SERIES.match(c["series"]) and 1 <= c["no"] <= 999):
                raise L.PackError(f"{w}: {c['id']}: series and no")
            for k, lim in (("name", 40), ("en", 40), ("d", 120), ("ed", 120)):
                if L.jslen(c[k]) > lim or (k in ("name", "en") and not c[k]):
                    raise L.PackError(f"{w}: {c['id']}.{k}")
            packs = set()
            for p in c["in"]:
                L._fields(p, {"id": str, "n": int}, {}, f"{w}.in[]", limits={})
                if not L.CID.match(p["id"]) or p["id"] in packs or not 1 <= p["n"] <= 2000:
                    raise L.PackError(f"{w}: {c['id']}: in")
                packs.add(p["id"])
            if not 1 <= len(packs) <= L.MAX_PACKS:
                raise L.PackError(f"{w}: {c['id']}: in names its packs")
            ids.add(c["id"])
    return m


def app_cols(E, m):
    """The ordinary collections (no calendar, no adventure, none in beta) that the packs of list payload m bring, and how many puzzles of
    each are in which pack: what app.json tells of edition E. The newest pack decides a collection's name, as in the app."""
    out = {}
    for p in sorted((p for p in m["packs"] if p["kind"] == "std"), key=lambda p: p["ts"]):
        pk = json.loads((E.PUB / p["base"] / "pack.json").read_bytes())
        for c in pk["cols"]:
            n = sum(q["c"] == c["id"] for q in pk["q"])
            if c.get("beta") or "ev" in c or "adv" in c or not n:
                continue
            was = out.get(c["id"], {"in": []})
            out[c["id"]] = {**{k: c[k] for k in ("id", "name", "en", "d", "ed", "series", "no") if k in c},
                            "in": was["in"] + [{"id": p["id"], "n": n}]}
    return list(out.values())


def check_pack_on_disk(p, base_cols, base_q, E=None):
    """One manifest entry against the files in public/content/<base> (what the app downloads); for the English
    edition (E, a paths.Edition) public/content/en/<base>."""
    d = (E or P.IS).PUB / p["base"]
    on_disk = sorted(f.name for f in d.iterdir()) if d.is_dir() else []
    if on_disk != sorted(f["p"] for f in p["files"]):
        raise L.PackError(f"{p['base']}: files on disk do not match the list")
    blobs = {}
    for f in p["files"]:
        b = (d / f["p"]).read_bytes()
        if len(b) != f["size"] or L.sha256(b) != f["sha256"]:
            raise L.PackError(f"{p['base']}{f['p']}: size or SHA-256 differs from the list")
        blobs[f["p"]] = b
    if "cover" in p:
        name = L.cover_file(p["id"], p["cover"]["sha256"])
        b = ((E or P.IS).PUB / name).read_bytes()
        if len(b) != p["cover"]["size"] or L.sha256(b) != p["cover"]["sha256"]:
            raise L.PackError(f"{name}: size or SHA-256 differs from the list")
        L.check_cover(b)
    pk = json.loads(blobs["pack.json"].decode("utf-8"))
    L.validate_pack(pk, base_cols, base_q, warn=False)
    if (pk["pack"], pk["v"], pk["ts"], L.pack_count(pk)) != (p["id"], p["v"], p["ts"], p["n"]):
        raise L.PackError(f"{p['base']}pack.json: id, v, ts or count differs from the list")
    if [f["p"] for f in p["files"]] != L.pack_files(pk):
        raise L.PackError(f"{p['base']}: files are not pack.json, the audio in puzzle order, then the backdrops, then the hidden pictures, each in collection order")
    if (p["kind"] == "event") != any("ev" in c for c in pk["cols"]):
        raise L.PackError(f"{p['base']}: kind and ev disagree")
    if (p["kind"] == "adv") != any("adv" in c for c in pk["cols"]):
        raise L.PackError(f"{p['base']}: an adventure pack, and only an adventure pack, carries adv")
    if (p["kind"] == "verse") != ("vs" in pk):
        raise L.PackError(f"{p['base']}: a verse pack, and only a verse pack, carries vs")
    for n, b in blobs.items():
        if n.endswith(".mp3"):
            L.check_mp3(b)
        elif n.endswith(".pic.jpg"):
            L.check_pic(b, any(c["id"] == n[:-8] and "adv" in c for c in pk["cols"]))
        elif n.endswith(".jpg"):
            L.check_jpeg(b)
    return pk


def listed_files(m):
    """Every file a list names, as a path beside it: the packs' files and the packs' own pictures."""
    return ([p["base"] + f["p"] for p in m["packs"] for f in p["files"]]
            + [L.cover_file(p["id"], p["cover"]["sha256"]) for p in m["packs"] if "cover" in p])


def pack_fingerprint(p):
    return (p["id"], p["v"], p["ts"], tuple(f["sha256"] for f in p["files"]))


class Client:
    """State a device keeps (README "Client rules"). app: {"roots": {rN: "ssh-ed25519 …"}, "genesis": {"seq", "keys"}}.
    ed: the edition this device runs, as the mark its list must carry (None: Icelandic, no mark; "en": English). A
    device reads one edition's list only, so its seq floor and accepted list are that edition's: the two editions
    count their seq apart, and a device that holds both keeps one such state for each."""

    def __init__(self, app, ed=None):
        self.ed = ed
        self.roots = dict(app["roots"])
        self.seq = app["genesis"]["seq"]
        self.rseq = app["genesis"]["rseq"]   # seq of the last root set applied
        self.keys = [dict(k) for k in app["genesis"]["keys"]]   # age order, oldest first
        self.useq = 0                 # updates.json seq floor
        self.aseq = 0                 # app.json's own seq floor
        self.apay = None
        self.upay = None              # payload of the list at that seq: another list with the same seq is refused
        self.since = ""               # issued time of the last root set: a list issued before it is refused
        self.gissued = app["genesis"].get("issued", "")   # the app's floor (GENESIS_ISSUED): nothing issued before it
        self.manifest = None
        self.recheck = False          # set after a root reset: prune installed packs at the next good updates.json
        self.installed = {}           # pack id -> fingerprint (id, v, ts, file hashes)

    def kids(self):
        return [k["kid"] for k in self.keys]

    def _apply(self, e, now):
        m, pay, sigs = L.open_entry(e)
        if _epoch(m["issued"]) > _epoch(now) + SKEW:
            raise L.PackError(f"seq {m['seq']}: issued in the future")
        cur = {k["kid"]: k["pub"] for k in self.keys}
        by_root = any(k in self.roots and L.root_verify(pay, s, self.roots[k]) for k, s in sigs)
        if m["op"] == "set":
            if not by_root:
                raise L.PackError(f"seq {m['seq']}: set without a valid root signature")
            self.keys = [dict(k) for k in m["keys"]]
            self.rseq = m["seq"]
            self.useq, self.upay, self.manifest, self.recheck = 0, None, None, True
            self.since = m["issued"]
        else:
            by_key = any(k in cur and L.verify(pay, s, cur[k]) for k, s in sigs)
            if not (by_key or by_root):
                raise L.PackError(f"seq {m['seq']}: add not signed by a current key or a root key")
            new = m["key"]
            if new["kid"] in cur or new["kid"] in self.roots:
                raise L.PackError(f"seq {m['seq']}: {new['kid']} is already a key")
            if "replaces" in m:                        # the key it names goes, whatever the set's size
                if m["replaces"] not in cur:
                    raise L.PackError(f"seq {m['seq']}: replaces {m['replaces']}, which is not in the set")
                self.keys = [k for k in self.keys if k["kid"] != m["replaces"]]
            elif len(self.keys) >= L.MAX_KEYS:
                self.keys = self.keys[1:]              # with two keys and none named, the oldest goes
            self.keys.append({"kid": new["kid"], "pub": new["pub"]})
        self.seq = m["seq"]

    def apply_chain(self, chain, now):
        """Apply keys.json's entries in order. Returns (entries applied, why it stopped or None)."""
        n = 0
        if len(chain) > MAX_CHAIN:
            return n, f"more than {MAX_CHAIN} entries"
        for i, e in enumerate(chain):
            try:                                       # every entry must be well formed, also one already applied
                m, _, _ = L.open_entry(e)
                if _epoch(m["issued"]) > _epoch(now) + SKEW:
                    raise L.PackError("issued in the future")
            except (L.PackError, KeyError, TypeError) as x:
                return n, f"entry {i}: {x}"
            seq = m["seq"]
            if m["op"] == "add":                       # adds count on from the device's place
                if seq <= self.seq:
                    continue
                if seq != self.seq + 1:
                    return n, f"gap: add has seq {seq}, expected {self.seq + 1}"
            else:                                      # a root set may sit behind it (a thief moved it ahead)
                if seq <= self.rseq:
                    continue
                if seq > self.seq + 1:
                    return n, f"gap: set has seq {seq}, at most {self.seq + 1}"
            try:
                self._apply(e, now)
            except L.PackError as x:
                return n, str(x)
            n += 1
        return n, None

    def accept_updates(self, env, now):
        L._fields(env, {"kid": str, "payload": str, "sig": str}, {}, "updates.json")
        cur = {k["kid"]: k["pub"] for k in self.keys}
        if env["kid"] not in cur:
            raise L.PackError(f"updates.json: {env['kid']} is not in the current key set {self.kids()}")
        pay = L.b64d(env["payload"])
        if not L.verify(pay, L.b64d(env["sig"]), cur[env["kid"]]):
            raise L.PackError("updates.json: signature does not verify")
        m = check_manifest(json.loads(pay.decode("utf-8")), self.ed)
        if m["seq"] < self.useq:
            raise L.PackError(f"updates: seq {m['seq']} is lower than {self.useq} (rollback)")
        if m["seq"] == self.useq and self.upay is not None and env["payload"] != self.upay:
            raise L.PackError(f"updates: another list with the same seq {m['seq']}")
        if self.since and m["issued"] < self.since:
            raise L.PackError(f"updates: issued {m['issued']}, before the root set of {self.since} (replay)")
        if self.gissued and m["issued"] < self.gissued:
            raise L.PackError(f"updates: issued {m['issued']}, before the app's genesis of {self.gissued} (replay)")
        if _epoch(m["issued"]) > _epoch(now) + SKEW:
            raise L.PackError("updates: issued in the future")
        self.useq, self.upay, self.manifest = m["seq"], env["payload"], m
        if self.recheck:
            keep = {pack_fingerprint(p) for p in m["packs"]}
            self.installed = {i: f for i, f in self.installed.items() if f in keep}
            self.recheck = False
        return m

    def accept_app(self, env, now):
        """app.json: the same envelope, keys and rules as a list, with a seq of its own."""
        L._fields(env, {"kid": str, "payload": str, "sig": str}, {}, "app.json")
        cur = {k["kid"]: k["pub"] for k in self.keys}
        if env["kid"] not in cur:
            raise L.PackError(f"app.json: {env['kid']} is not in the current key set {self.kids()}")
        pay = L.b64d(env["payload"])
        if not L.verify(pay, L.b64d(env["sig"]), cur[env["kid"]]):
            raise L.PackError("app.json: signature does not verify")
        m = check_app(json.loads(pay.decode("utf-8")))
        if m["seq"] < self.aseq:
            raise L.PackError(f"app: seq {m['seq']} is lower than {self.aseq} (rollback)")
        if m["seq"] == self.aseq and self.apay is not None and env["payload"] != self.apay:
            raise L.PackError(f"app: another file with the same seq {m['seq']}")
        if m["issued"] < max(self.since or "", self.gissued or ""):
            raise L.PackError(f"app: issued {m['issued']}, before the key set it must follow (replay)")
        if _epoch(m["issued"]) > _epoch(now) + SKEW:
            raise L.PackError("app: issued in the future")
        self.aseq, self.apay = m["seq"], env["payload"]
        return m

    def install(self, pack_id):
        p = next(p for p in self.manifest["packs"] if p["id"] == pack_id)
        self.installed[pack_id] = pack_fingerprint(p)


def check_edition(E, app, chain, now, show_keys):
    """One edition's list and every pack it names, as a device of that edition takes them. Raises on any failure."""
    c = Client(app, E.mark)
    n, why = c.apply_chain(chain, now)
    if show_keys:
        print(f"keys.json: {len(chain)} entries, {n} applied from genesis seq {app['genesis']['seq']}; "
              f"key set {c.kids()} at seq {c.seq}, rseq {c.rseq}")
    if why:
        raise L.PackError(f"keys.json stops: {why}")
    if not E.UPDATES.exists():
        raise L.PackError(f"{E.UPDATES.relative_to(P.ROOT)} missing: run sign_updates.py{E.flag}")
    env = L.read_json(E.UPDATES)
    m = c.accept_updates(env, now)
    print(f"{E.sub}updates.json: seq {m['seq']}, signed by {env['kid']}, {len(m['packs'])} packs"
          + (f" ({E.name} edition, ed {m['ed']!r})" if E.mark else ""))
    base_cols, base_q = L.base_ids(E)
    for p in m["packs"]:
        check_pack_on_disk(p, base_cols, base_q, E)
        print(f"  {E.sub}{p['base']}: {p['n']} {'stanzas' if p['kind'] == 'verse' else 'puzzles'} ok")
    return m


def check_appinfo(app, chain, now, lists):
    """app.json, if there is one, as a device takes it. lists: {edition code: list payload}, to say when it is behind them."""
    c = Client(app)
    c.apply_chain(chain, now)
    env = L.read_json(P.APPINFO)
    m = c.accept_app(env, now)
    st = ", ".join(f"{s} {' '.join(x['v'] + ('!' if x.get('crit') else '') for x in l)}" for s, l in m["stores"].items()) or "no store yet"
    print(f"app.json: seq {m['seq']}, signed by {env['kid']}, {st}; collections {len(m['cols']['is'])} + {len(m['cols']['en'])}")
    for code, lst in lists.items():
        if m["cols"][code] != app_cols(P.EDITIONS[code], lst):
            print(f"note: app.json does not tell of the {code} packs as they are now. Run sign_app.py (the app still works: a pack it does "
                  "not know is shown under its own name)")


def main(a=()):
    only, rest = P.pop_ed(a, default=None)
    if rest:
        sys.exit(__doc__)
    ok = True
    now = now_ts()
    # No --ed: the Icelandic list, which must be there, and the English one once it exists
    editions = [only] if only else [P.IS] + ([P.EN] if P.EN.UPDATES.exists() else [])
    try:
        app = L.load_app_keys()
        ref = P.ROOT / "src" / "keys.js"          # where the app keeps ROOTS and GENESIS
        if ref.exists():
            js = ref.read_text(encoding="utf-8")
            miss = [k["kid"] for k in app["genesis"]["keys"] if k["pub"] not in js]
            rs = re.search(r"const ROOTS=\{([^}]*)\}", js)
            if not rs or dict(re.findall(r"(r\d+):'([^']*)'", rs.group(1))) != app["roots"]:
                miss.append("ROOTS")
            ep = re.search(r"GENESIS=\{epoch:(\d+),seq:(\d+),rseq:(\d+)", js)
            g = app["genesis"]
            gi = re.search(r"const GENESIS_ISSUED='([^']*)'", js)
            if (gi.group(1) if gi else "") != g.get("issued", ""):
                miss.append("GENESIS_ISSUED")
            if miss or not ep or tuple(map(int, ep.groups())) != (g["epoch"], g["seq"], g["rseq"]):
                print(f"warning: src/keys.js and app-keys.json differ ({', '.join(miss) or 'epoch/seq/rseq'}): "
                      "app-keys.json must match the app players run")
        chain = L.read_chain(P.KEYCHAIN)
    except (L.PackError, OSError, ValueError, KeyError) as e:
        print(f"FAILED: {e}")
        editions, ok = [], False
    lists = {}
    for i, E in enumerate(editions):              # one edition failing does not hide the other's result
        try:
            lists[E.code] = check_edition(E, app, chain, now, i == 0)
        except (L.PackError, OSError, ValueError, KeyError) as e:
            print(f"FAILED{f' ({E.name} edition)' if E.mark else ''}: {e}")
            ok = False
    if ok and P.APPINFO.exists():
        try:
            check_appinfo(app, chain, now, lists)
        except (L.PackError, OSError, ValueError, KeyError) as e:
            print(f"FAILED: {e}")
            ok = False
    if ok and not only and (P.PUB / "packs2.json").exists():      # the list of 0.3.0 and later (packs2.py)
        import packs2
        try:
            packs2.check()
        except (L.PackError, OSError, ValueError, KeyError) as e:
            print(f"FAILED: {e}")
            ok = False
    if ok and not only and (P.PUB / "lang.json").exists():        # the languages that are downloaded (langs.py)
        import langs
        try:
            langs.check()
        except (L.PackError, OSError, ValueError, KeyError) as e:
            print(f"FAILED: {e}")
            ok = False
    print("all checks passed" if ok else "do not publish")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
