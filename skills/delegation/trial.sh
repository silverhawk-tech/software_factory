#!/usr/bin/env bash
# Matched trial: runs the old and the new version of one skill on fixed cases, same model, fresh context, read-only.
# Usage: trial.sh --provider P --model M --reasoning R [--timeout 25m] [--repeat N] <skill-path> <base-ref> <out-dir> <case-dir>...
#   old = `git show <base-ref>:<skill-path>`, new = the file in the working tree. Runs one after another, never in parallel.
#   <out-dir> must not exist. The scorer is given only <out-dir>/scorer: score.md plus per case input.md, obligations.md and the final messages A.txt, B.txt.
#   Everything else (mapping, tokens and minutes in metrics, both skill versions, prompts, raw delegate output) stays in <out-dir>/private: open it only after scoring.
#   --repeat N runs each case N times (default 1), each with its own A/B draw, named <case>.r1 ... <case>.rN; use it to re-run a close cell (see trial-decide.py).
# Env TRIAL_DELEGATOR replaces ai-delegator (tests only).
set -eu
P='' M='' R='' T=25m REP=1
while [ $# -gt 0 ]; do
  [ $# -ge 2 ] || break
  case "$1" in
    --provider) P=$2; shift 2;; --model) M=$2; shift 2;; --reasoning) R=$2; shift 2;; --timeout) T=$2; shift 2;; --repeat) REP=$2; shift 2;;
    *) break;;
  esac
done
case $REP in ""|*[!0-9]*) REP=0;; esac
[ "$REP" -ge 1 ] || { echo "--repeat needs a positive number" >&2; exit 2; }
[ $# -ge 4 ] && [ "$P" = codex ] && [ -n "$M" ] && [ -n "$R" ] || { echo "usage (provider codex only: the output parser reads codex JSONL): trial.sh --provider P --model M --reasoning R [--timeout 25m] [--repeat N] <skill-path> <base-ref> <out-dir> <case-dir>..." >&2; exit 2; }
SKILL=$1 BASE=$2 OUT=$(realpath -m "$3"); shift 3
D="${TRIAL_DELEGATOR:-ai-delegator}"
cmp -s <(git show "$BASE:$SKILL") "$SKILL" && { echo "old and new are identical: nothing to trial" >&2; exit 2; }
[ ! -e "$OUT" ] || { echo "$OUT exists: use a fresh out-dir" >&2; exit 2; }
PRIV="$OUT/private" SC="$OUT/scorer"; mkdir -p "$PRIV" "$SC"; : > "$PRIV/mapping"
git show "$BASE:$SKILL" > "$PRIV/old.skill.md"
cp "$SKILL" "$PRIV/new.skill.md"
printf '# Scoring sheet (blind): the version of each output is unknown to the scorer\nPer output: obligations met (tick), confirmed defects caught, false findings.\n' > "$SC/score.md"
for C in "$@"; do [ -f "$C/input.md" ] && [ -f "$C/obligations.md" ] || { echo "case $C needs input.md and obligations.md" >&2; exit 2; }; done
for C in "$@"; do for K in $(seq "$REP"); do
  N=$(basename "$C"); [ "$REP" -gt 1 ] && N=$N.r$K; mkdir -p "$SC/$N"
  if [ $((RANDOM % 2)) -eq 0 ]; then A=old B=new; else A=new B=old; fi
  cp "$C/input.md" "$C/obligations.md" "$SC/$N/"
  printf '## Case %s\n' "$N" >> "$SC/score.md"
  for L in A B; do
    V=$A; [ "$L" = B ] && V=$B
    { printf 'Trial run. Read-only: change no file and run no command. Follow the skill below for how to report, then do the case.\n\n=== SKILL ===\n'; cat "$PRIV/$V.skill.md"; printf '\n=== CASE ===\n'; cat "$C/input.md"; } > "$PRIV/$N-$L.prompt"
    S=$SECONDS
    timeout "$T" "$D" delegate "$P" --model "$M" --reasoning "$R" --cwd "$PWD" --task-type read-only --out "$PRIV/$N-$L.raw" "$(cat "$PRIV/$N-$L.prompt")" </dev/null || { echo "run $N/$L failed or timed out: no score written" >&2; exit 1; }
    MIN=$(awk -v s=$((SECONDS - S)) 'BEGIN{printf "%.1f", s/60}')
    # codex JSONL: tokens = input+output of the last turn.completed; final message = last agent_message, saved for the scorer; the same call logs the delegation receipt
    TOK=$(python3 "$(dirname "$0")/trial-extract.py" "$PRIV/$N-$L.raw" "$SC/$N/$L.txt" "$P" "$M" "$R" $((SECONDS - S)) || true)
    [ -s "$SC/$N/$L.txt" ] || { echo "run $N/$L gave no final message: no score written" >&2; exit 1; }
    printf '%s %s %s\n' "$N" "$L" "$V" >> "$PRIV/mapping"
    printf '%s %s %s tokens=%s minutes=%s\n' "$N" "$L" "$V" "${TOK:-n/a}" "$MIN" >> "$PRIV/metrics"
    { printf '### %s/%s: output %s/%s.txt\n' "$N" "$L" "$N" "$L"
      sed 's/^[-*] /- [ ] /' "$C/obligations.md"; printf -- '- Confirmed defects caught: \n- False findings: \n\n'; } >> "$SC/score.md"
  done
done; done
echo "done: give the scorer only $SC; mapping and versions are in $PRIV: open after scoring"
