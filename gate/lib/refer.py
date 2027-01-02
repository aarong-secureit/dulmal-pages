"""The three kinds of language file (docs/superpowers/specs/2027-01-01-language-regions-design.md, and 2027-01-02-region-overrides-design.md). It is whole; or it only points to another:
  {"schema": 1, "tag": "en-GLOBAL", "refer": "en-US"}
or it lies over its language's -GLOBAL, and holds only what differs from it (an interface or translations, nothing else):
  {"schema": 1, "tag": "en-GB", "over": "en-GLOBAL", "text": {"cmQ": "Search for a colour…"}}
Whoever opens a language file asks here first. src/refer.js is the same for the game and for the tools that are JavaScript; test/refer-examples.json holds both to the same answers.
  Any may point, one for everybody or a region's, and to one that points on itself: es-GLOBAL > es-PE > es-ES. They are followed to the whole file at the end. Never in a circle, and never out of the language (the maintainer, 2027-01-01)
  In the signed list (units.py) each stands with the whole one at its end, so that the game has one step to go
  Beside "refer" there is nothing but "schema" and "tag"
  One that lies over: only over its own -GLOBAL, never a -GLOBAL itself, and the -GLOBAL's way never ends in one (it would lie over itself). A referral may point to one
Where it ends may be remembered for twelve hours (HOURS, Memory). When what it points to is gone it is asked for again at once.

  python3 -I refer.py examples FILE     # the answers to the shared examples, as JSON (test/refer.test.js)
"""
import json
import re
import sys
import time

HOURS = 12
MAY = ("schema", "tag", "refer")
ISTAG = re.compile(r"^[a-z0-9]{2,3}(-[A-Z][a-z]{3})?(-([A-Z0-9]{2,3}|GLOBAL))?\Z")


class ReferError(ValueError):
    pass


def lang(tag):
    return tag.split("-")[0]


def everybody(tag):
    return lang(tag) + "-GLOBAL"


def is_referral(f):
    return isinstance(f, dict) and "refer" in f


def is_over(f):
    return isinstance(f, dict) and "over" in f and "refer" not in f


def kind(f):
    return "refer" if is_referral(f) else "over" if is_over(f) else "whole"


def wrong_referral(f, tag):
    """What is wrong with a referral, by itself: "" when nothing is. tag: the language whose file it is."""
    to, more = f["refer"], [k for k in f if k not in MAY]
    if f.get("tag") != tag:
        return f"it says it is {f.get('tag')}"
    if type(f.get("schema")) is not int or f["schema"] != 1:
        return '"schema" is 1'
    if not isinstance(to, str) or not ISTAG.match(to):
        return '"refer" is a language code'
    if to == tag:
        return "it refers to itself"
    if lang(to) != lang(tag):
        return f"{to} is another language"
    return f"a referral has nothing else in it: {', '.join(more)}" if more else ""


def wrong_over(f, tag):
    """What is wrong with a file that lies over, by itself."""
    if f.get("tag") != tag:
        return f"it says it is {f.get('tag')}"
    if type(f.get("schema")) is not int or f["schema"] != 1:
        return '"schema" is 1'
    if tag == everybody(tag):
        return "a -GLOBAL lies over nothing"
    return "" if f.get("over") == everybody(tag) else f'"over" is its own -GLOBAL: {everybody(tag)}'


def beneath(tag, get):
    """What a file of tag that lies over has beneath it: (tag, file) of the whole file at the end of its -GLOBAL's way. ReferError when there is none, or when that one lies over something itself."""
    g = everybody(tag)
    x = follow(g, get)
    if not x:
        raise ReferError(f"{tag}: there is no {g}")
    if is_over(x[1]):
        raise ReferError(f"{x[0]}: {g} ends in {x[0]}, which lies over it")
    return x


def whole(tag, get):
    """The file for a language: (the tag it is really of, the file), or None when there is none. get(tag): its file as it lies there, or None. ReferError when a referral, or a file that lies over, is not right.
    One that lies over is given as it is: beneath() has what it lies over."""
    x = follow(tag, get)
    if x and is_over(x[1]):
        w = wrong_over(x[1], x[0])
        if w:
            raise ReferError(f"{x[0]}: {w}")
        beneath(x[0], get)
    return x


def follow(tag, get):
    """Along the referrals to the file at their end, whatever kind that is."""
    at, f, way = tag, get(tag), [tag]
    if not f:
        return None
    while is_referral(f):
        w = wrong_referral(f, at)
        if w:
            raise ReferError(f"{at}: {w}")
        at = f["refer"]
        if at in way:
            raise ReferError(f"{tag}: it goes in a circle: {' > '.join([*way, at])}")
        f = get(at)
        if not f:
            raise ReferError(f"{way[-1]}: there is no {at}")
        way.append(at)
    return at, f


class Memory:
    """The same, remembering where each referral ends. now: gives the time, in seconds."""

    def __init__(self, get, now=time.time):
        self.get, self.now, self.m = get, now, {}

    def __call__(self, tag):
        t, m = self.now(), self.m.pop(tag, None)
        if m and 0 <= t - m[1] < HOURS * 3600:
            f = self.get(m[0])
            if f and not is_referral(f):
                self.m[tag] = m
                return m[0], f
        x = whole(tag, self.get)
        if x and x[0] != tag:
            self.m[tag] = (x[0], t)
        return x


def examples(at):
    with open(at, encoding="utf-8") as f:
        j = json.load(f)
    out = {}
    for x in j["cases"]:
        try:
            w = whole(x["ask"], j["files"].get)
            out[x["ask"]] = ({"tag": w[0], "over": beneath(w[0], j["files"].get)[0]} if is_over(w[1]) else {"tag": w[0]}) if w else None
        except ReferError as e:
            out[x["ask"]] = {"bad": str(e)}
    return out


if __name__ == "__main__":
    if sys.argv[1:2] != ["examples"] or len(sys.argv) != 3:
        sys.exit(__doc__)
    print(json.dumps(examples(sys.argv[2]), ensure_ascii=False))
