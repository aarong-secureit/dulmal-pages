#!/usr/bin/env bash
# The dulmal content gate: decides whether the content repo's release branch may go live, and stages it.
# GitHub does not decide; this does (the same model as website-docker's deploy-production.sh, verify_release).
#
#   gate/gate.sh --content DIR --branch release --pins pins --live https://SITE/ --out _site [--first] [--site DIR]
#
#   DIR     a fresh clone of the content repo (origin/<branch> is what would go live)
#   pins    this repo's pins/: who may release, GitHub's signing key, the app's keys and built-in ids
#   live    the live site: its release.json says which content commit runs now
#   site    this repo's own static pages (privacy policy, support), staged beside the content by gate/site.py.
#           When only they changed (the content commit is the live one), the live commit is staged again with
#           them: its commits were checked when it went live, so only check.py runs.
#
# A release is accepted only if
#   1. the branch's newest commit was made by a RELEASER: their SSH key (principal release-<name> in
#      pins/allowed_signers), or a GitHub pull-request MERGE COMMIT (two parents, "Merge pull request #...")
#      that GitHub signed (pins/github-web-flow.asc) with a releaser as author (pins/github_identities);
#   2. EVERY commit it brings (live..new; with --first, all of history) is signed by a pinned person, release or
#      author: an SSH key, or for a commit GitHub signed, again only a pull-request merge commit. GitHub also
#      signs squashes, rebases and web edits, and those keep whatever author e-mail was typed: they prove nothing;
#   3. the branch moved FORWARD: the live commit is on the new tip's first-parent history;
#   4. the content passes check.py: what the app would accept, keys.json only grows, updates.json seq goes up.
# Exit 0: staged in --out, deploy it. 10: nothing new. 3: refused. 2: usage, or something could not be read.
set -euo pipefail

CONTENT="" BRANCH="" PINS="" LIVE="" OUT="" FIRST=0 SITE=""
while (( $# )); do
  case "$1" in
    --content) CONTENT="$2"; shift 2 ;; --branch) BRANCH="$2"; shift 2 ;; --pins) PINS="$2"; shift 2 ;;
    --live) LIVE="$2"; shift 2 ;; --out) OUT="$2"; shift 2 ;; --first) FIRST=1; shift ;; --site) SITE="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$CONTENT" && -n "$BRANCH" && -n "$PINS" && -n "$LIVE" && -n "$OUT" ]] || { sed -n 4,9p "$0" >&2; exit 2; }
HERE="$(cd "$(dirname "$0")" && pwd)"
# Absolute paths: git runs with -C "$CONTENT", so a relative pins path (gate.yml passes "pins") would be looked up
# inside the content clone, and every signature would read as unsigned.
CONTENT="$(cd "$CONTENT" && pwd)" || exit 2
PINS="$(cd "$PINS" && pwd)" || exit 2
[[ -z "$SITE" ]] || SITE="$(cd "$SITE" && pwd)" || exit 2
[[ "$LIVE" == https://* ]] || LIVE="$(cd "$LIVE" && pwd)" || exit 2
mkdir -p "$(dirname "$OUT")"; OUT="$(cd "$(dirname "$OUT")" && pwd)/$(basename "$OUT")"

# Nothing from the machine's or the content repo's git settings may decide a signature: no system or global
# config, no SSH agent, and every setting that matters is given on the command line (it beats repo config).
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
unset SSH_AUTH_SOCK GIT_DIR GIT_WORK_TREE
for f in allowed_signers github_identities github-web-flow.asc app/app-keys.json app/collections.json app/puzzles.json; do
  [[ -r "$PINS/$f" ]] || { echo "pins missing: $PINS/$f" >&2; exit 2; }
done
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
GH_HOME="$TMP/gnupg"; mkdir -m 700 "$GH_HOME"
GNUPGHOME="$GH_HOME" gpg --batch --quiet --import "$PINS/github-web-flow.asc" 2>/dev/null \
  || { echo "cannot load GitHub's signing key $PINS/github-web-flow.asc" >&2; exit 2; }
G=(git -C "$CONTENT" -c core.attributesFile=/dev/null)

TO="$("${G[@]}" rev-parse --verify --quiet "refs/remotes/origin/$BRANCH^{commit}")" \
  || { echo "no branch origin/$BRANCH in $CONTENT" >&2; exit 2; }

# what runs now: the live site's release.json
if [[ "$LIVE" == https://* ]]; then
  code="$(curl -sS -o "$TMP/release.json" -w '%{http_code}' "${LIVE%/}/release.json?gate=$RANDOM$RANDOM")" \
    || { echo "cannot reach $LIVE" >&2; exit 2; }
  [[ "$code" == 200 ]] || { [[ "$code" == 404 ]] && rm -f "$TMP/release.json" || { echo "live release.json: HTTP $code" >&2; exit 2; }; }
elif [[ -d "$LIVE" ]]; then
  [[ -f "$LIVE/release.json" ]] && cp "$LIVE/release.json" "$TMP/release.json" || true
else
  echo "--live must be an https:// URL (or, for tests, a folder)" >&2; exit 2
fi
FROM=""
if [[ -f "$TMP/release.json" ]]; then
  FROM="$(python3 -I -c 'import json,re,sys; c=json.load(open(sys.argv[1]))["commit"]; assert re.fullmatch(r"[0-9a-f]{40}",c); print(c)' "$TMP/release.json")" \
    || { echo "the live release.json does not name a commit" >&2; exit 2; }
  (( FIRST )) && { echo "REFUSED: --first, but the live site already runs ${FROM:0:7}"; exit 3; }
elif (( ! FIRST )); then
  echo "the live site has no release.json: for the very first publish run with --first" >&2; exit 2
fi
echo "=== content release: ${FROM:+${FROM:0:7} -> }${TO:0:7} (origin/$BRANCH)"
RESTAGE=0
if [[ "$FROM" == "$TO" ]]; then
  [[ -n "$SITE" ]] || { echo "nothing new"; exit 10; }
  want="$(python3 -I "$HERE/site.py" hash "$SITE")" || { rc=$?; echo "$want"; exit "$rc"; }
  if [[ "$LIVE" == https://* ]]; then
    have="$(curl -sS --max-time 20 "${LIVE%/}/site.json?gate=$RANDOM$RANDOM" 2>/dev/null || true)"
  else
    have="$(cat "$LIVE/site.json" 2>/dev/null || true)"
  fi
  have="$(python3 -I -c 'import json,sys; print(json.loads(sys.argv[1]).get("hash",""))' "$have" 2>/dev/null || true)"
  [[ "$want" != "$have" ]] || { echo "nothing new"; exit 10; }
  echo "content unchanged; site pages changed: staging the live commit ${TO:0:7} again with them"
  RESTAGE=1
fi

# signer_of <commit> -> "ssh <principal>", "github <author e-mail>" or "none"
signer_of() {
  local raw p
  if ! raw="$(GNUPGHOME="$GH_HOME" "${G[@]}" -c gpg.program=gpg -c gpg.ssh.program=ssh-keygen \
        -c gpg.ssh.allowedSignersFile="$PINS/allowed_signers" verify-commit --raw "$1" 2>&1)"; then
    echo none; return
  fi
  if grep -q '^\[GNUPG:\] VALIDSIG' <<<"$raw"; then echo "github $("${G[@]}" log -1 --format=%ae "$1")"; return; fi
  p="$(sed -n 's/.*Good "git" signature for \([^ ]*\) with.*/\1/p' <<<"$raw" | head -1)"
  [[ -n "$p" ]] && echo "ssh $p" || echo none
}
github_role() { awk -v e="$1" '!/^#/ && NF >= 2 && tolower($2) == tolower(e) {print $1; exit}' "$PINS/github_identities"; }
role_of() { # <signer line> -> release | author | ""
  case "$1" in
    "ssh release-"*) echo release ;;
    "ssh author-"*)  echo author ;;
    "github "*)      local r; r="$(github_role "${1#github }")"; [[ "$r" == release || "$r" == author ]] && echo "$r" || true ;;
  esac
}
github_pr_merge() { # <commit>: two parents and GitHub's subject
  "${G[@]}" rev-parse --quiet --verify "$1^2" >/dev/null || return 1
  [[ "$("${G[@]}" log -1 --format=%s "$1")" == "Merge pull request #"* ]]
}

if (( ! RESTAGE )); then
s="$(signer_of "$TO")"; r="$(role_of "$s")"
[[ "$r" == release ]] || { echo "REFUSED ${TO:0:7}: the newest commit was not made by a releaser (${s/none/unsigned})"; exit 3; }
if [[ "$s" == "github "* ]] && ! github_pr_merge "$TO"; then
  echo "REFUSED ${TO:0:7}: signed by GitHub, but not a pull-request merge commit - its author e-mail proves nothing (merge with 'Create a merge commit')"; exit 3
fi
if [[ -n "$FROM" ]]; then
  "${G[@]}" cat-file -e "$FROM^{commit}" 2>/dev/null \
    || { echo "REFUSED: the live commit ${FROM:0:7} is not in the content repo (history rewritten?)"; exit 3; }
  # grep without -q reads all of rev-list's output: -q would stop early, git would get SIGPIPE, and pipefail
  # would read a forward move as a failure
  "${G[@]}" rev-list --first-parent "$TO" | grep -x "$FROM" >/dev/null \
    || { echo "REFUSED: origin/$BRANCH did not move forward from what runs (${FROM:0:7} is not on its first-parent history)"; exit 3; }
  list="$("${G[@]}" rev-list "$FROM..$TO")" || { echo "REFUSED: git rev-list failed"; exit 3; }
else
  list="$("${G[@]}" rev-list "$TO")" || { echo "REFUSED: git rev-list failed"; exit 3; }
fi
[[ -n "$list" ]] || { echo "REFUSED: the branch moved but brings no commits - nothing to check"; exit 3; }
bad=0 count=0
for c in $list; do
  count=$((count + 1))
  s="$(signer_of "$c")"; r="$(role_of "$s")"; why="${s/none/unsigned} - not a pinned person"
  if [[ -n "$r" && "$s" == "github "* ]] && ! github_pr_merge "$c"; then
    r=""; why="signed by GitHub but not a pull-request merge commit (squash, rebase or web edit) - its author e-mail proves nothing"
  fi
  if [[ -z "$r" ]]; then
    (( bad < 5 )) && echo "REFUSED: commit ${c:0:7} by $("${G[@]}" log -1 --format='%an <%ae>' "$c") is $why"
    bad=$((bad + 1))
  fi
done
(( bad )) && { echo "($bad of $count commits not signed by a pinned person)"; exit 3; }
echo "ok: released by $(signer_of "$TO" | cut -d' ' -f2), all $count new commit(s) signed by pinned people"
fi

args=(--repo "$CONTENT" --commit "$TO" --pins "$PINS" --live "$LIVE" --out "$OUT")
(( FIRST )) && args+=(--first)
set +e; python3 -I "$HERE/check.py" "${args[@]}"; rc=$?; set -e
(( rc == 0 )) || exit "$rc"
[[ -z "$SITE" ]] || python3 -I "$HERE/site.py" stage "$SITE" "$OUT" || exit $?
exit 0
