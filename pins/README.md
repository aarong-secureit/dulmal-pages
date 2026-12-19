# Pins

What the gate trusts. Only the owner of this repo changes these, in a commit of their own.

| File | What | Where it comes from |
|---|---|---|
| `allowed_signers` | SSH keys that may sign content commits (`release-*`, `author-*`) | each person's signing key `.pub` |
| `github_identities` | e-mails GitHub records as the author of a PR merge it signs | each person's GitHub commit e-mail |
| `github-web-flow.asc` | GitHub's signing key for web merges, fingerprint `968479A1AFF927E37D1A566BB5690EEEBB952194` (since 2024-01-16) | `gh api users/web-flow/gpg_keys` |
| `known_hosts` | github.com's SSH host key, for cloning the content repo | `gh api meta`, fingerprint `SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU` |
| `app/app-keys.json` | the root and genesis content keys built into the app | dulmal `maintainer/app-keys.json` |
| `app/collections.json`, `app/puzzles.json` | the app's built-in content ids (packs must not reuse them) | dulmal `src/content/` |

`app/` changes with each app release that changes keys or built-in content. `gate/lib/` is a copy of the maintainer
kit's `verify.py`, `packlib.py` and `paths.py`: copy them again when the kit's rules change (`test_gate.py` in the dulmal
project checks they match).
