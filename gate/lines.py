"""Lines: versions that are being made, or are out in a store's testing group, with content of their own.

A line is a branch of the content repo named like a version (v0.4.0). It is published beside the players' content, in a
folder of that name, by the same gate: every commit signed by a pinned person, forward only, content the app would accept.
Nothing has to be set up for a new one, and when its branch is deleted its folder goes.

  python3 -I gate/lines.py want CONTENT_REFS PAGES_REFS
      The lines there are to be, as JSON for lines.json: {line: "content commit-pages commit"}. The two files are what
      `git ls-remote` says of the two repos. When it is the same as the live lines.json, no line has changed.
  python3 -I gate/lines.py stage --content DIR --pages DIR --pins PINS --live URL --out _site --want JSON
      Stages each into OUT/<line>/ and writes OUT/lines.json.

A line may need a newer gate than the players' content has (a new format, say). So when the pages repo has a branch of the
same name, that branch's gate and pins decide for the line, provided its newest commit is signed by a releaser of THIS
branch's pins. It decides for its own folder only.

A line that is refused is left out, and said to be: it can never hold back what players get. The players' content is
staged first, by gate.sh as always, and a refusal there still stops everything.
A line that could not be looked at (no network, the site in trouble) is tried TRIES times, and is then left out too, but
not written into lines.json: so the next run finds that something is still to be done, and takes it. One that was refused
is written there, since it would only be refused again until its branch moves.
Exit 0 done (also when a line was refused), 2 usage or something could not be read.
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
LINE = re.compile(r"^v(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,4})\Z")
SHA = re.compile(r"^[0-9a-f]{40}\Z")
MOST = 3        # the newest ones: each is a whole set of content, and the site has room for only so much
TRIES = 3
WAIT = float(os.environ.get("GATE_WAIT", "10"))      # seconds before the next try
num = lambda v: tuple(map(int, v[1:].split(".")))


def refs(path):
    out = {}
    for l in Path(path).read_text().splitlines():
        sha, _, ref = l.partition("\t")
        name = ref.removeprefix("refs/heads/")
        if SHA.match(sha) and ref.startswith("refs/heads/") and LINE.match(name):
            out[name] = sha
    return out


def want(content, pages):
    c, p = refs(content), refs(pages)
    return {v: f"{c[v]}-{p.get(v, 'main')}" for v in sorted(c, key=num)[-MOST:]}


def git(repo, *a, **k):
    return subprocess.run(["git", "-C", str(repo), "-c", "core.attributesFile=/dev/null", *a], capture_output=True, **k)


def released(repo, sha, pins):
    """Signed by a releaser of these pins? As gate.sh signer_of: only an SSH signature by a pinned key counts"""
    r = git(repo, "-c", "gpg.program=false", "-c", "gpg.x509.program=false", "-c", "gpg.ssh.program=ssh-keygen",
            "-c", f"gpg.ssh.allowedSignersFile={Path(pins).resolve() / 'allowed_signers'}", "verify-commit", "--raw", sha, text=True)
    return r.returncode == 0 and re.search(r'Good "git" signature for release-\S+ with', r.stdout + r.stderr) is not None


def there(live, line):
    """Is the line live already? (its release.json)"""
    if not live.startswith("https://"):
        return (Path(live) / line / "release.json").exists()
    try:
        with urllib.request.urlopen(f"{live.rstrip('/')}/{line}/release.json?gate=1", timeout=30):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


class Later(Exception):
    """It could not be told now, and may be another time"""


def one(o, v, tips, known):
    """Stages one line. Returns ("", what to say) or (why it is refused, ""); raises Later"""
    out, (content, pages) = Path(o.out), tips.split("-")
    with tempfile.TemporaryDirectory(prefix="dulmal-line-") as t:
        gate, pins = HERE, Path(o.pins).resolve()
        if pages != "main":
            if not released(o.pages, pages, o.pins):
                return f"the pages repo's branch {v} ({pages[:7]}) is not signed by a releaser", ""
            a = git(o.pages, "archive", pages, "gate", "pins")
            if a.returncode or subprocess.run(["tar", "-x", "-C", t], input=a.stdout, capture_output=True).returncode:
                raise Later(f"the gate of its branch in the pages repo could not be taken out ({a.stderr.decode(errors='replace').strip()[:120]})")
            gate, pins = Path(t) / "gate", Path(t) / "pins"
        tip = git(o.content, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{v}^{{commit}}", text=True).stdout.strip()
        live = o.live.rstrip("/") + "/" + v
        first = not there(o.live, v)
        if first and not o.live.startswith("https://"):
            Path(live).mkdir(parents=True, exist_ok=True)
        r = subprocess.run([str(gate / "gate.sh"), "--content", o.content, "--branch", v, "--pins", str(pins), "--live", live,
                            "--out", str(out / v), "--again", *(["--first", "--known", known] if first else [])], capture_output=True, text=True)
        said = (r.stdout + r.stderr).strip()
        print("\n".join(f"  {l}" for l in said.splitlines()))
        if tip != content:
            raise Later("its branch moved while the gate was looking: the next run takes it")
        last = (said.splitlines() or ["no reason given"])[-1]
        if r.returncode == 2:                       # gate.sh: something could not be read
            raise Later(last)
        return (last, "") if r.returncode else ("", f"{content[:7]}, {'its own gate' if pages != 'main' else 'the gate of main'}")


def stage(o):
    lines, out = json.loads(o.want), Path(o.out)
    if not (out / "release.json").exists():
        print("the players' content is not staged: it comes first")
        return 2
    known = json.loads((out / "release.json").read_text())["commit"]      # let through a moment ago: a new line is judged from there on
    if bad := [v for v in lines if not LINE.match(v)]:
        print(f"{bad[0]}: not a line")
        return 2
    done = {}
    for v, tips in lines.items():
        for n in range(1, TRIES + 1):
            try:
                why, how = one(o, v, tips, known)
                done[v] = tips
            except Exception as e:                  # whatever it is, it is this line's alone
                why, how = f"{e or type(e).__name__} (not settled: the next run looks again)", ""
            if not why:
                print(f"line {v}: staged ({how})")
                break
            shutil.rmtree(out / v, ignore_errors=True)
            if v in done or n == TRIES:
                print(f"::warning::line {v} is left out: {why}")
                break
            time.sleep(WAIT * n)
    (out / "lines.json").write_text(json.dumps(done, sort_keys=True) + "\n")
    return 0


def main(a):
    if len(a) == 3 and a[0] == "want":
        print(json.dumps(want(a[1], a[2]), sort_keys=True))
        return 0
    if a and a[0] == "stage":
        p = argparse.ArgumentParser()
        for k in ("--content", "--pages", "--pins", "--live", "--out", "--want"):
            p.add_argument(k, required=True)
        return stage(p.parse_args(a[1:]))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
