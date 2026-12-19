# dulmal-pages

The content gate for Dulmál, and the GitHub Pages site it deploys. See the dulmal project's `repos/README.md`.

- `gate/gate.sh`: pinned signers, forward only (git). `gate/check.py`: what the app would accept (content).
- `pins/`: who and what the gate trusts. `.github/workflows/gate.yml`: runs the gate and deploys to Pages.

Only the owner commits here. Content changes go to the content repo, never here.
