"""The site pages: static pages from this repo's site/ folder (privacy policy, support), deployed beside the content.

  python3 -I gate/site.py hash SITE         prints the pages' hash (what site.json on the live site records)
  python3 -I gate/site.py stage SITE OUT    copies the pages into OUT (already staged by check.py), writes site.json

The pages come from this repo (owner only, signed commits on main), never from the content repo. They may not
touch what the app reads: a page whose path is already staged (keys.json, updates.json, release.json, a pack file)
or that sits where content goes (packs/, and en/: the English edition's list and packs) is refused, and so is anything but a plain file of a known type, or a page
with a placeholder left in (__LIKE_THIS__). Exit 0 done, 3 refused, 2 usage.
"""
import hashlib, json, re, sys
from pathlib import Path

TYPES = {".html", ".css", ".txt", ".svg", ".png", ".ico"}
RESERVED = {"keys.json", "updates.json", "app.json", "release.json", "site.json", "lines.json", "packs", "covers", "content", "en"}
LINE = re.compile(r"^v\d")            # a folder of a version being made (gate/lines.py)
PLACEHOLDER = re.compile(rb"__[A-Z][A-Z0-9_]*__")


def refuse(why):
    print(f"REFUSED (site pages): {why}")
    sys.exit(3)


def pages(site):
    """Every page as (relative path, bytes), sorted. Refuses symlinks, odd types and unsafe names."""
    site = Path(site)
    if not site.is_dir() or site.is_symlink():
        refuse(f"{site} is not a folder")
    out = []
    for p in sorted(site.rglob("*")):
        rel = p.relative_to(site).as_posix()
        if p.is_symlink():
            refuse(f"{rel}: a symlink")
        if p.is_dir():
            continue
        if not p.is_file():
            refuse(f"{rel}: not a plain file")
        if p.suffix.lower() not in TYPES:
            refuse(f"{rel}: type {p.suffix or '(none)'} is not one of {', '.join(sorted(TYPES))}")
        if rel.split("/")[0] in RESERVED or LINE.match(rel) or any(s.startswith(".") for s in rel.split("/")):
            refuse(f"{rel}: a name the content or the gate uses, or a hidden file")
        data = p.read_bytes()
        m = PLACEHOLDER.search(data)
        if m:
            refuse(f"{rel}: placeholder {m.group().decode()} left in")
        out.append((rel, data))
    if not out:
        refuse(f"{site} has no pages")
    return out


def digest(items):
    h = hashlib.sha256()
    for rel, data in items:
        h.update(rel.encode() + b"\0" + hashlib.sha256(data).hexdigest().encode() + b"\n")
    return h.hexdigest()


def main(a):
    if len(a) == 2 and a[0] == "hash":
        print(digest(pages(a[1])))
        return 0
    if len(a) == 3 and a[0] == "stage":
        items, out = pages(a[1]), Path(a[2])
        if not out.is_dir():
            print(f"{out}: not staged")
            return 2
        for rel, _ in items:
            if (out / rel).exists():
                refuse(f"{rel}: already staged by the content")
        for rel, data in items:
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            (out / rel).write_bytes(data)
        (out / "site.json").write_text(json.dumps({"format": 1, "hash": digest(items)}) + "\n")
        print(f"site pages: staged {len(items)} file(s)")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
