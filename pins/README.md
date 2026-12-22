# Pins

What the gate trusts. Only the owner of this repo changes these, in a commit of their own. Only SSH signatures by
the keys in `allowed_signers` count: GitHub's own signature (web merges and edits) is not trusted, because the author
e-mail on such a commit is whatever its maker set.

| File | What | Where it comes from |
|---|---|---|
| `allowed_signers` | SSH keys that may sign content commits (`release-*`, `author-*`) | each person's signing key `.pub` |
| `known_hosts` | github.com's SSH host key, for cloning the content repo | `gh api meta`, fingerprint `SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU` |
| `app/app-keys.json` | the root and genesis content keys built into the app | dulmal `maintainer/app-keys.json` |
| `app/collections.json`, `app/puzzles.json` | the app's built-in content ids (packs must not reuse them) | dulmal `src/content/` |
| `app/en/collections.json`, `app/en/puzzles.json` | the English edition's built-in content ids (its packs must not reuse them) | dulmal `src/content/en/` |

`app/` changes with each app release that changes keys or built-in content. `gate/lib/` is a copy of the maintainer
kit's `verify.py`, `packlib.py` and `paths.py`: copy them again when the kit's rules change (`test_gate.py` in the dulmal
project checks they match).
