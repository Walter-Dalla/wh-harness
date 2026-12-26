#!/usr/bin/env bash
# Prints the dispatch prompt of a /wh:implementation lane or QA, with the same labels the agents read, and writes
# the code QA diff. Stdout is the prompt and nothing else.
#
#   lane_prompt.sh <slug> <lane> [--qa] [--remote <r>] [--main <b>] [--continuation <text>]
#                  [--retest <ids>] [--areas <text>] [--verify <ids>] [--gates yes|no] [--retro yes|no]
#
# --main and --remote default to the run's own: the MAIN= and REMOTE= lines impl_env.sh left in .impl/<slug>/env
# (a run on `master`, or on a base branch the owner named, needs no flag); without that file, main and origin.
# `Profile:` is the copy in the integration worktree (.claude/worktrees/impl-<slug>) when it has one: the clone's
# checkout stays on <main> and its profile goes stale as soon as a lane updates it.
# Run at the repository root (any branch). Without --qa: the lane prompt (needs .impl/<slug>/<lane>.md and the branch
# impl/<slug>; the port is the word after `port ` on the lane file's first line, else —; `Kind:` is simple or complex,
# from the lane file's `Kind:` header line read by lane_kind of lane_scope_lib.sh, and complex when that line is
# missing or not valid: a lane written by hand still dispatches, plan_lint.sh is the gate). `Known red:` is
# .impl/<slug>/known-red.md when the orchestrator wrote one (not empty): reds already at the base; else —. Both QA
# prompts end with the same `Known red:` line.
# --qa with a lane: fetches <remote>, writes `git diff <merge-base>...<remote>/impl/<slug>-<lane>` to
# .impl/<slug>/qa/<lane>.diff and prints the code QA prompt; its `Plan:` field is `Plan: <path>, Decisions at lines
# <a>-<b>.` when PLAN.md exists and has a Decisions block (up to the line before the next `## ` heading, else the end
# of the file; a block that starts with a `Decisions:` line and not with a `## Decisions` heading also ends before the
# first table row), so the QA reads only that.
# --qa code: the same diff over <remote>/impl/<slug> against <main> (no lane file, `Plan:` with the path alone). --qa
# final: fetches and prints the final QA prompt (no diff). --retro no (QA prompts): the `Retro:` field is `—` and the
# QA writes no retro (small task). --retest (QA prompts): `Output:` and `Retro:` are qa/<lane>-retest.md and
# retros/qa-<lane>-retest.md, never an earlier run's files: when qa/<lane>-retest.md exists, the suffix is -retest-2,
# then -retest-3…, the first whose qa/<lane>-retest-<n>.md does not exist.
# Exit 1 with `LANE_PROMPT FAILED: <reason>`: bad call, not the root, lane file missing, ref missing.
set -u

fail() { echo "LANE_PROMPT FAILED: $*"; exit 1; }
usage() { fail "usage: lane_prompt.sh <slug> <lane> [--qa] [--remote <r>] [--main <b>] [--continuation <text>] [--retest <ids>] [--areas <text>] [--verify <ids>] [--gates yes|no] [--retro yes|no]"; }

[ $# -ge 2 ] || usage
slug=$1; lane=$2; shift 2
case $slug in *[!a-z0-9-]*|'') fail "slug '$slug' is not kebab-case" ;; esac
case $lane in *[!A-Za-z0-9_-]*|'') fail "lane '$lane' is not a lane name" ;; esac

qa=0; remote=; main=
continuation='from scratch'; retest=no; areas=none; verify=—; gates=no; retro=yes
while [ $# -gt 0 ]; do
  case $1 in
    --qa) qa=1; shift; continue ;;
    --remote|--main|--continuation|--retest|--areas|--verify|--gates|--retro)
      [ $# -ge 2 ] && [ -n "$2" ] || fail "$1 without a value" ;;
    *) fail "unknown option $1" ;;
  esac
  case $1 in
    --remote) remote=$2 ;;
    --main) main=$2 ;;
    --continuation) continuation=$2 ;;
    --retest) retest=$2 ;;
    --areas) areas=$2 ;;
    --verify) verify=$2 ;;
    --gates) gates=$2 ;;
    --retro) retro=$2 ;;
  esac
  shift 2
done
case $gates in yes|no) ;; *) fail "--gates is yes or no, not '$gates'" ;; esac
case $retro in yes|no) ;; *) fail "--retro is yes or no, not '$retro'" ;; esac

# The template ends each free text with a period: one already at the end is not doubled.
continuation=${continuation%.}; retest=${retest%.}; areas=${areas%.}; verify=${verify%.}

root=$(git rev-parse --show-toplevel 2>/dev/null) || fail "not inside a git repository"
[ "$root" = "$(pwd -P)" ] || fail "run at the repository root ($root), not in $(pwd -P)"
plugin=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd) || fail "cannot resolve the plugin root"
gitbin=$(command -v git)
impl=$root/.impl/$slug
fact() { [ -f "$impl/env" ] && sed -n "s/^$1=//p" "$impl/env" | head -n 1; }
[ -n "$main" ] || main=$(fact MAIN)
[ -n "$main" ] || main=main
[ -n "$remote" ] || remote=$(fact REMOTE)
[ -n "$remote" ] || remote=origin
profroot=$root
[ -f "$root/.claude/worktrees/impl-$slug/.claude/profile/implementation.md" ] && profroot=$root/.claude/worktrees/impl-$slug
profile="Profile: $profroot/.claude/profile/implementation.md and _common.md."
lanefile=$impl/$lane.md

rev() { got=$(git rev-parse --verify -q "$1^{commit}") || fail "ref $1 missing"; }
known=—; [ -s "$impl/known-red.md" ] && known=$impl/known-red.md

# lane_kind: the lane-header function shared with plan_lint.sh.
# shellcheck source=lane_scope_lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lane_scope_lib.sh"

if [ "$qa" = 0 ]; then
  [ -f "$lanefile" ] || fail "lane file $lanefile missing"
  rev "impl/$slug"; tip=$got
  first=$(head -n 1 "$lanefile")
  port=—
  if [[ $first =~ (^|[[:space:]])port[[:space:]]+([^[:space:]]+) ]]; then port=${BASH_REMATCH[2]}; fi
  kind=  # set by lane_kind
  lane_kind "$lanefile"
  echo "PLUGIN_ROOT=$plugin"
  echo "Lane: $lane. File: $lanefile. Repo: $root. $profile"
  echo "Branch: impl/$slug-$lane. Base: impl/$slug @ $tip. Remote: $remote."
  echo "Commands: profile § Worktree commands before the 1st command; git = $gitbin -C <worktree> …, one command per call."
  echo "Port: $port. Board: $impl/BOARD.md."
  echo "Kind: ${kind:-complex}."
  echo "Retro: $impl/retros/$lane.md. Checkpoint: $impl/progress/$lane.md."
  echo "Known red: $known."
  echo "Continuation: $continuation."
  exit 0
fi

case $lane in code|final) ;; *) [ -f "$lanefile" ] || fail "lane file $lanefile missing" ;; esac
# A retest never writes over an earlier run's output and retro: -retest, then -retest-2, -retest-3…, the first
# whose qa/<lane>-retest*.md does not exist yet (the retro's existence is not looked at).
run=
if [ "$retest" != no ]; then
  run=-retest; n=1
  while [ -e "$impl/qa/$lane$run.md" ]; do n=$((n + 1)); run=-retest-$n; done
fi
git fetch -q "$remote" >/dev/null 2>&1 || fail "git fetch $remote failed"

if [ "$lane" = final ]; then
  rev "$remote/impl/$slug"; tip=$got
  echo "PLUGIN_ROOT=$plugin"
  echo "Mode: final. Task: $slug. Repo: $root. $profile Plan: $impl/PLAN.md."
  echo "Branch: impl/$slug @ $tip. Diff base: $main. Remote: $remote. Touched areas: $areas."
  retrofile=$impl/retros/qa-final$run.md; [ "$retro" = yes ] || retrofile=—
  echo "Output: $impl/qa/final$run.md. Retro: $retrofile."
  echo "Commands: profile § Worktree commands before the 1st command; git = $gitbin -C <worktree> …, one command per call."
  echo "Retest: $retest."
  echo "Verify: $verify."
  echo "Gates: $gates."
  echo "Known red: $known."
  exit 0
fi

plan=$impl/PLAN.md
if [ "$lane" = code ]; then
  ref=$remote/impl/$slug; branch=impl/$slug; from=$main; lanelabel=all
else
  if [ -f "$impl/PLAN.md" ]; then
    decisions=$(awk '!s && /^(## +)?Decisions([: ]|$)/ { s = NR; heading = ($0 ~ /^##/); next }
      s && !e && (/^## / || (!heading && /^\|/)) { e = NR - 1 }
      END { if (s) { if (!e) e = NR; print s "-" e } }' "$impl/PLAN.md")
    [ -z "$decisions" ] || plan="$plan, Decisions at lines $decisions"
  fi
  ref=$remote/impl/$slug-$lane; branch=impl/$slug-$lane; from=impl/$slug; lanelabel=$lanefile
fi
rev "$ref"; tip=$got
rev "$from"
base=$(git merge-base "$from" "$ref") || fail "no merge base between $from and $ref"
mkdir -p "$impl/qa" || fail "cannot create $impl/qa"
diff=$impl/qa/$lane.diff
git -c core.quotepath=off diff --no-color --no-ext-diff --src-prefix=a/ --dst-prefix=b/ "$base...$ref" > "$diff" \
  || fail "git diff $base...$ref failed"

echo "PLUGIN_ROOT=$plugin"
echo "Mode: code. Task: $slug. Repo: $root. $profile Plan: $plan. Lane: $lanelabel."
echo "Branch: $branch @ $tip. Diff base: $base. Remote: $remote. Diff: $diff."
retrofile=$impl/retros/qa-$lane$run.md; [ "$retro" = yes ] || retrofile=—
echo "Output: $impl/qa/$lane$run.md. Retro: $retrofile."
echo "Commands: git = $gitbin -C $root …, one command per call."
echo "Retest: $retest."
echo "Known red: $known."
