#!/usr/bin/env bash
# Removes the worktrees of one /wh:implementation run, saving what they still hold (cleanup skill § 6, phase 6.4).
#
#   cleanup_worktrees.sh <root> <slug> [--main <branch>] [--integration] [--dry-run]
#
# A worktree belongs to the run when its branch is `impl/<slug>-*`, or `worktree-agent-*` with a HEAD that is a
# commit of `<main>..impl/<slug>`. The integration worktree (branch `impl/<slug>`) only goes with --integration
# (after the push and the PR). For each one of the run: local changes become a commit `wip: <branch>` on its branch;
# then `git worktree remove`, `git branch -D` of a `worktree-agent-*` branch (the `impl/…` branches stay), and
# `git worktree prune` at the end.
# A worktree that is not the run's is removed (`git worktree remove`, no --force; its branch stays) when it is clean
# and merged: it has a branch, not `impl/*`, `worktree-agent-*` or `quick/*` (a flow's, with its own cleanup); it is
# not locked; `git status --porcelain --ignored` is empty (no gitignored file either: remove would delete it); its
# HEAD is an ancestor of <main> and not a commit of
# `git rev-list --first-parent <main>` (a branch created from <main> with no commit of its own, or fast-forwarded,
# stays). Line: `REMOVED: <wt> (<branch>) · clean, merged into <main>` (--dry-run: `WOULD REMOVE: …`), counted in
# `CLEANUP OK`. Every other one is `KEPT: <wt> (<branch or detached>)`, followed by the first that applies:
# ` · local changes`; ` · <n> commit(s) in neither <main> nor a remote`; ` · pushed, not merged into <main>`;
# ` · ignored files` (gitignored files only).
set -u

[ $# -ge 2 ] || { echo "CLEANUP FAILED: usage: cleanup_worktrees.sh <root> <slug> [--main <branch>] [--integration] [--dry-run]"; exit 2; }
root=$1; slug=$2; shift 2
main=main; integration=0; dry=0
while [ $# -gt 0 ]; do
  case $1 in
    --main) main=${2:?--main without a value}; shift 2 ;;
    --integration) integration=1; shift ;;
    --dry-run) dry=1; shift ;;
    *) echo "CLEANUP FAILED: unknown option $1"; exit 2 ;;
  esac
done
g() { git -C "$root" "$@"; }
g rev-parse --show-toplevel >/dev/null 2>&1 || { echo "CLEANUP FAILED: $root is not a git repository"; exit 1; }
root=$(g rev-parse --show-toplevel)
has_integration=0
g show-ref --verify --quiet "refs/heads/impl/$slug" && has_integration=1

removed=0
wt=''; head=''; branch=''; locked=0
mainline=$(g rev-list --first-parent "$main" 2>/dev/null)
# A worktree that is not the run's: removed when clean and merged off the first-parent line of <main>, else KEPT
# with what it holds.
other() {
  local short=$1 dirty=2 ignored=0 merged=0 flow=0 note='' count status
  # dirty: 0 clean, 1 local changes, 2 status unreadable (a missing folder: kept, nothing said). ignored: the
  # worktree holds gitignored files (a .env, notes), which `git worktree remove` would delete with it.
  if status=$(git -C "$wt" status --porcelain --ignored 2>/dev/null); then
    dirty=0
    printf '%s\n' "$status" | grep -q '^!! ' && ignored=1
    printf '%s\n' "$status" | grep -qv -e '^!! ' -e '^$' && dirty=1
  fi
  [ -n "$head" ] && g merge-base --is-ancestor "$head" "$main" 2>/dev/null && merged=1
  case $short in impl/*|worktree-agent-*|quick/*) flow=1 ;; esac
  if [ -n "$short" ] && [ "$flow" = 0 ] && [ "$locked" = 0 ] && [ "$dirty" = 0 ] && [ "$ignored" = 0 ] \
     && [ "$merged" = 1 ] \
     && ! printf '%s\n' "$mainline" | grep -qxF "$head"; then
    if [ "$dry" = 1 ]; then echo "WOULD REMOVE: $wt ($short) · clean, merged into $main"; return 0; fi
    if g worktree remove "$wt" 2>/dev/null; then
      echo "REMOVED: $wt ($short) · clean, merged into $main"; removed=$((removed + 1))
    else
      echo "CLEANUP WARNING: could not remove $wt"
    fi
    return 0
  fi
  if [ "$dirty" = 1 ]; then
    note=' · local changes'
  elif [ "$dirty" = 0 ] && [ -n "$head" ]; then
    count=$(g rev-list --count "$head" --not "$main" --remotes 2>/dev/null) || count=0
    if [ "$count" -gt 0 ]; then
      note=" · $count commit(s) in neither $main nor a remote"
    elif [ "$merged" = 0 ]; then
      note=" · pushed, not merged into $main"
    elif [ "$ignored" = 1 ]; then
      note=' · ignored files'
    fi
  fi
  echo "KEPT: $wt (${short:-detached})$note"
}
flush() {
  [ -n "$wt" ] || return 0
  [ "$wt" != "$root" ] || return 0
  local short=${branch#refs/heads/} mine=0 agent=0
  case $short in
    "impl/$slug-"*) mine=1 ;;
    "impl/$slug") [ "$integration" = 1 ] && mine=1 ;;
    worktree-agent-*)
      agent=1
      if [ "$has_integration" = 1 ] && g merge-base --is-ancestor "$head" "impl/$slug" 2>/dev/null \
         && ! g merge-base --is-ancestor "$head" "$main" 2>/dev/null; then mine=1; fi ;;
  esac
  if [ "$mine" != 1 ]; then other "$short"; return 0; fi
  if [ "$dry" = 1 ]; then echo "WOULD REMOVE: $wt ($short)"; return 0; fi
  if [ -n "$(git -C "$wt" status --porcelain 2>/dev/null)" ]; then
    if [ -z "$short" ]; then git -C "$wt" switch -q -c "wt/$(basename "$wt")"; short="wt/$(basename "$wt")"; fi
    git -C "$wt" add -A && git -C "$wt" commit -q -m "wip: $short" && echo "SAVED: wip: $short $(git -C "$wt" rev-parse --short HEAD)"
  fi
  g worktree unlock "$wt" >/dev/null 2>&1 || true
  if g worktree remove --force "$wt" 2>/dev/null; then
    echo "REMOVED: $wt ($short)"; removed=$((removed + 1))
    if [ "$agent" = 1 ] && [ -n "$short" ]; then g branch -D "$short" >/dev/null 2>&1 && echo "BRANCH DELETED: $short"; fi
  else
    echo "CLEANUP WARNING: could not remove $wt"
  fi
}
while IFS= read -r line; do
  case $line in
    "worktree "*) flush; wt=${line#worktree }; head=''; branch=''; locked=0 ;;
    "HEAD "*) head=${line#HEAD } ;;
    "branch "*) branch=${line#branch } ;;
    locked|"locked "*) locked=1 ;;
    "") ;;
  esac
done < <(g worktree list --porcelain)
flush
[ "$dry" = 1 ] || g worktree prune
echo "CLEANUP OK: $removed worktree(s) removed"
