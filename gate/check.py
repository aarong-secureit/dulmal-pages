"""The content half of the gate: is this release commit's content what the app would accept, and does it move
the live site forward? Run by gate.sh after the signer checks; never by hand on a working tree.

  python3 -I gate/check.py --repo CONTENT_GIT_DIR --commit SHA --pins PINS --live URL_OR_DIR --out SITE [--first]

Reads the commit's files straight from git objects (no checkout: .gitattributes filters, line-ending conversion and
symlinks never touch the bytes). Then, as the app would, from the app's built-in keys (pins/app/app-keys.json):
  1. keys.json applies fully from genesis, and a device at the LIVE chain also takes the new one;
  2. keys.json only grows: every live entry stays as it was, unless the first changed entry is a root-signed set
     (a recovery that drops a thief's entries, keys.py reset --drop-after);
  3. updates.json verifies with the resulting keys, and its seq is higher than the live one (or the file is
     byte-for-byte the live one);
  4. every listed pack file has its listed size and SHA-256, pack.json passes the strict check, MP3s their header.
Only what the signed list names is staged into SITE, with release.json (the commit, so the next run can check the
branch moved forward). Exit 0 staged, 3 refused, 2 usage or the live site could not be read.

The English edition. When the commit has en/updates.json, steps 3 and 4 run for it too, as an English device would
(the same key chain; pins/app/en/ for its built-in ids): its payload must carry "ed": "en", its seq must be higher
than the live en/updates.json's (its own count, apart from the Icelandic one), and every file it lists under
en/packs/ must match. It and those files are then staged as well. The Icelandic list must carry no "ed", so neither
list passes at the other's address. A bad English list refuses the whole release, the Icelandic part included, and
an English list that is live is never withdrawn (a commit without it is refused), or its seq could start again.
A commit with no en/updates.json, on a site that has none, is handled exactly as before there were editions.

app.json (the newest version in each store, and the collections of each pack; maintainer/sign_app.py) is one file for both
editions. When the commit has it, it must verify with the same keys, with a seq of its own above the live one's (or be the live
file byte for byte). Once live it is never withdrawn, for the same reason.

packs2.json (version 0.3.0 and later: one list for all languages, packs2/ and covers/; maintainer/packs2.py) is judged by the same measure:
signed with the same keys, its own seq above the live one's (or the live file byte for byte), every pack and picture it names as listed,
and once live never withdrawn. The older lists stay beside it, for the games that read them.

lang.json (version 0.3.0 and later: the languages that are downloaded, with their files under langs/; maintainer/langs.py) likewise.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def refuse(why):
    print(f"REFUSED: {why}")
    sys.exit(3)


def git(repo, *args, binary=False):
    r = subprocess.run(["git", "-C", str(repo), "-c", "core.attributesFile=/dev/null", *args],
                       capture_output=True, check=True)
    return r.stdout if binary else r.stdout.decode("utf-8")


def extract(repo, commit, dest):
    """Every file of the commit as its exact blob bytes. Symlinks and submodules are refused, not followed."""
    out = git(repo, "ls-tree", "-r", "-z", "--full-tree", commit, binary=True)
    for rec in filter(None, out.split(b"\0")):
        meta, path = rec.split(b"\t", 1)
        mode, typ, sha = meta.decode().split()
        path = path.decode("utf-8")
        if typ != "blob" or mode not in ("100644", "100755"):
            refuse(f"{path}: not a plain file in git (mode {mode}, {typ}): symlinks and submodules are not allowed")
        if path.startswith("/") or ".." in path.split("/"):
            refuse(f"{path}: unsafe path")
        f = dest / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(git(repo, "cat-file", "blob", sha, binary=True))


def read_live(live, name):
    """A file of the live site, or None if it is not there yet. Any other failure stops the run (exit 2)."""
    try:
        if live.startswith("https://"):
            with urllib.request.urlopen(live.rstrip("/") + "/" + name + "?gate=" + os.urandom(4).hex(),
                                        timeout=30) as r:
                return r.read()
        p = Path(live) / name
        return p.read_bytes() if p.exists() else None
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        print(f"cannot read the live {name}: HTTP {e.code}")
        sys.exit(2)
    except OSError as e:
        print(f"cannot read the live {name}: {e}")
        sys.exit(2)


def main():
    a = argparse.ArgumentParser()
    for k in ("--repo", "--commit", "--pins", "--live", "--out"):
        a.add_argument(k, required=True)
    a.add_argument("--first", action="store_true")
    o = a.parse_args()
    if not (o.live.startswith("https://") or Path(o.live).is_dir()):
        print("--live must be an https:// URL (or, for tests, a folder)")
        return 2

    with tempfile.TemporaryDirectory(prefix="dulmal-gate-") as tmp:
        root = Path(tmp)
        content = root / "public" / "content"
        content.mkdir(parents=True)
        extract(Path(o.repo), o.commit, content)
        # what the checks read besides the content: the app's keys and built-in ids, from the gate's own pins
        (root / "maintainer").mkdir()
        shutil.copy(Path(o.pins) / "app" / "app-keys.json", root / "maintainer" / "app-keys.json")
        (root / "src" / "content" / "en").mkdir(parents=True)
        for n in ("collections.json", "puzzles.json", "en/collections.json", "en/puzzles.json"):
            shutil.copy(Path(o.pins) / "app" / n, root / "src" / "content" / n)
        os.environ["DULMAL_ROOT"] = str(root)
        os.environ["DULMAL_KEYS"] = str(root / "no-private-keys-here")
        sys.path.insert(0, str(HERE / "lib"))
        import packlib as L
        import paths as P
        import verify as V
        import packs2 as N
        import langs as G

        live = {n: read_live(o.live, n) for n in ("keys.json", "updates.json", "release.json", "en/updates.json", "app.json", "packs2.json", "lang.json")}
        if live["release.json"] is None and not o.first:
            print("the live site has no release.json: for the very first publish run with --first")
            return 2
        if live["release.json"] is not None and o.first:
            refuse("--first, but the live site already has a release")

        now = V.now_ts()
        try:
            app = L.load_app_keys()
            new_chain = L.read_chain(content / "keys.json") if (content / "keys.json").exists() else []
            c = V.Client(app)
            n, why = c.apply_chain(new_chain, now)
            if why:
                refuse(f"keys.json does not apply from genesis: {why}")
            print(f"keys.json: {n} entries apply from genesis; key set {c.kids()} at seq {c.seq}, rseq {c.rseq}")

            live_chain = json.loads(live["keys.json"])["chain"] if live["keys.json"] else []
            k = 0
            while k < min(len(live_chain), len(new_chain)) and live_chain[k] == new_chain[k]:
                k += 1
            if k < len(live_chain):
                if k == len(new_chain):
                    refuse(f"keys.json drops live entries {k + 1}..{len(live_chain)} and adds nothing in their place")
                first = json.loads(L.b64d(new_chain[k]["payload"]))
                if first.get("op") != "set":
                    refuse(f"keys.json changes live entry {k + 1}: only a root-signed set may replace live entries")
                print(f"keys.json: live entries {k + 1}..{len(live_chain)} replaced by a root set (recovery)")
            dev = V.Client(app)                 # a device that took everything live
            dev.apply_chain(live_chain, now)
            n2, why = dev.apply_chain(new_chain, now)
            if why or dev.kids() != c.kids():
                refuse(f"a device at the live chain would not reach the same keys: {why or dev.kids()}")

            def edition(E, dev):
                """One edition's list as a device of that edition (dev) takes it, forward from the live one, and
                every pack file it names. Returns the list's payload."""
                name = E.sub + "updates.json"
                raw = (content / name).read_bytes()
                up = json.loads(raw)
                m = dev.accept_updates(up, now)
                if live[name] is not None:
                    old_seq = json.loads(L.b64d(json.loads(live[name])["payload"]))["seq"]
                    if raw != live[name] and m["seq"] <= old_seq:
                        refuse(f"{name} seq {m['seq']} is not higher than the live {old_seq}")
                print(f"{name}: seq {m['seq']}, signed by {up['kid']}, {len(m['packs'])} packs")
                base_cols, base_q = L.base_ids(E)
                for p in m["packs"]:
                    V.check_pack_on_disk(p, base_cols, base_q, E)
                return m

            m = edition(P.IS, c)
            m_en = None
            if (content / "en" / "updates.json").exists():
                en = V.Client(app, P.EN.mark)     # an English device: the same chain, its own list and seq
                en.apply_chain(new_chain, now)
                try:
                    m_en = edition(P.EN, en)
                except (L.PackError, ValueError, KeyError, TypeError, OSError) as e:
                    refuse(f"the English edition (en/): {e}")
            elif live["en/updates.json"] is not None:
                refuse("en/updates.json is live but not in this commit: an edition's list is never withdrawn "
                       "(to take its packs away, publish a list without them)")
            info = content / "app.json"
            if info.exists():
                raw = info.read_bytes()
                a = c.accept_app(json.loads(raw), now)
                if live["app.json"] is not None and raw != live["app.json"]:
                    old_seq = json.loads(L.b64d(json.loads(live["app.json"])["payload"]))["seq"]
                    if a["seq"] <= old_seq:
                        refuse(f"app.json seq {a['seq']} is not higher than the live {old_seq}")
                print(f"app.json: seq {a['seq']}, stores {json.dumps(a['stores'])}")
            elif live["app.json"] is not None:
                refuse("app.json is live but not in this commit: it is never withdrawn, or its seq could start again")
            m2 = None
            if (content / "packs2.json").exists():
                raw = (content / "packs2.json").read_bytes()
                m2 = N.Reader(c).accept(json.loads(raw), now)
                if live["packs2.json"] is not None and raw != live["packs2.json"]:
                    old_seq = json.loads(L.b64d(json.loads(live["packs2.json"])["payload"]))["seq"]
                    if m2["seq"] <= old_seq:
                        refuse(f"packs2.json seq {m2['seq']} is not higher than the live {old_seq}")
                N.check_files(m2, content)
                print(f"packs2.json: seq {m2['seq']}, {len(m2['packs'])} packs")
            elif live["packs2.json"] is not None:
                refuse("packs2.json is live but not in this commit: a list is never withdrawn, or its seq could start again")
            m3 = None
            if (content / "lang.json").exists():
                raw = (content / "lang.json").read_bytes()
                m3 = G.Reader(c).accept(json.loads(raw), now)
                if live["lang.json"] is not None and raw != live["lang.json"]:
                    old_seq = json.loads(L.b64d(json.loads(live["lang.json"])["payload"]))["seq"]
                    if m3["seq"] <= old_seq:
                        refuse(f"lang.json seq {m3['seq']} is not higher than the live {old_seq}")
                G.check_files(m3, lambda n: (content / n).read_bytes())
                print(f"lang.json: seq {m3['seq']}, {len(m3['langs'])} languages")
            elif live["lang.json"] is not None:
                refuse("lang.json is live but not in this commit: a list is never withdrawn, or its seq could start again")
        except (L.PackError, ValueError, KeyError, TypeError, OSError) as e:
            refuse(str(e))

        out = Path(o.out)
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        names = ["updates.json"] + (["keys.json"] if (content / "keys.json").exists() else [])
        names += V.listed_files(m)
        if (content / "app.json").exists():
            names.append("app.json")
        if m_en is not None:                    # the English list and its packs, one folder down
            names += ["en/updates.json"] + ["en/" + n for n in V.listed_files(m_en)]
        if m2 is not None:
            names = list(dict.fromkeys(names + ["packs2.json"] + N.files_of(m2)))     # a picture can be in both an older list and this one
        if m3 is not None:
            names += ["lang.json"] + G.files_of(m3)
        for n in names:
            (out / n).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(content / n, out / n)
        (out / "release.json").write_text(json.dumps(
            {"format": 1, "commit": o.commit, "seq": m["seq"], **({"en_seq": m_en["seq"]} if m_en is not None else {}),
             **({"packs2_seq": m2["seq"]} if m2 is not None else {}),
             **({"lang_seq": m3["seq"]} if m3 is not None else {}),
             "keys": len(new_chain), "at": now}) + "\n")
        skipped = sorted(str(p.relative_to(content)) for p in content.rglob("*") if p.is_file())
        skipped = [s for s in skipped if s not in names]
        print(f"staged {len(names)} files" + (f"; not published (not in the signed list): {', '.join(skipped[:10])}"
                                               if skipped else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
