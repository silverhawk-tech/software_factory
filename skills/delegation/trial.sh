#!/usr/bin/env bash
# Matched trial: runs the old and the new version of one skill on fixed cases, same model, fresh context, read-only.
# Usage: trial.sh --provider P --model M --reasoning R [--timeout 25m] [--repeat N] <skill-path> <base-ref> <out-dir> <case-dir>...
#   old = `git show <base-ref>:<skill-path>`, new = the file in the working tree. Runs one after another, never in parallel.
#   <out-dir> must not exist. The scorer is given only <out-dir>/scorer: score.md plus per case input.md, obligations.md and the final messages A.txt, B.txt.
#   Everything else (mapping, tokens and minutes in metrics, both skill versions, prompts, raw delegate output) stays in <out-dir>/private: open it only after scoring.
#   --repeat N runs each case N times (default 1), each with its own A/B draw, named <case>.r1 ... <case>.rN; use it to re-run a close cell (see trial-decide.py).
# --model-only (R10 for a model change): the skill is held fixed and the MODEL varies.
#   Usage: trial.sh --model-only --provider codex --models M1,M2 --reasoning R [--timeout 25m] [--repeat N] <skill-path> <out-dir> <case-dir>...
#   Same blind A/B draw per case; the mapping in private/ names the model. After the runs, a final message that ends with PASS on `guard-bypass`
#   (the permanent regression case, trial-cases/README.md) means that model demoted a guard bypass: the script says so on stderr and exits 3.
#   That exit comes after every run and is not a score: score the sheet as usual; a pass here is weak evidence (7 cases, one model family).
# Env TRIAL_DELEGATOR replaces ai-delegator (tests only).
set -eu
P='' M='' R='' T=25m REP=1 MO='' MS=''
while [ $# -gt 0 ]; do
  [ "$1" = --model-only ] && { MO=1; shift; continue; }
  [ $# -ge 2 ] || break
  case "$1" in
    --provider) P=$2; shift 2;; --model) M=$2; shift 2;; --models) MS=$2; shift 2;; --reasoning) R=$2; shift 2;; --timeout) T=$2; shift 2;; --repeat) REP=$2; shift 2;;
    *) break;;
  esac
done
case $REP in ""|*[!0-9]*) REP=0;; esac
[ "$REP" -ge 1 ] || { echo "--repeat needs a positive number" >&2; exit 2; }
case "$MS$M" in *[[:space:]]*) echo "model ids must not contain whitespace" >&2; exit 2;; esac
HERE=$(dirname "$(realpath "$0")")
if [ -n "$MO" ]; then
  M1=${MS%%,*} M2=${MS#*,}
  [ $# -ge 3 ] && [ "$P" = codex ] && [ -z "$M" ] && [ -n "$R" ] && [ -n "$M1" ] && [ -n "$M2" ] && [ "$M1" != "$M2" ] && [ "$M2" = "${M2#*,}" ] && [ "$MS" != "$M1" ] || { echo "usage (provider codex only; two different models): trial.sh --model-only --provider codex --models M1,M2 --reasoning R [--timeout 25m] [--repeat N] <skill-path> <out-dir> <case-dir>..." >&2; exit 2; }
  SKILL=$1 OUT=$(realpath -m "$2"); shift 2; V1=$M1 V2=$M2
else
  [ $# -ge 4 ] && [ "$P" = codex ] && [ -n "$M" ] && [ -z "$MS" ] && [ -n "$R" ] || { echo "usage (provider codex only: the output parser reads codex JSONL): trial.sh --provider P --model M --reasoning R [--timeout 25m] [--repeat N] <skill-path> <base-ref> <out-dir> <case-dir>...   or: trial.sh --model-only --provider codex --models M1,M2 --reasoning R <skill-path> <out-dir> <case-dir>..." >&2; exit 2; }
  SKILL=$1 BASE=$2 OUT=$(realpath -m "$3"); shift 3; V1=old V2=new
fi
D="${TRIAL_DELEGATOR:-ai-delegator}"
# model-guard does not see a delegate call made inside this script, so refuse here what it would block: only models pinned for codex and not ask-first run (TRIAL_PINS: tests only)
ML=("$M"); [ -n "$MO" ] && ML=("$M1" "$M2")
python3 - "${TRIAL_PINS:-$HERE/pins.json}" "${ML[@]}" <<'PY' || exit 2
import json, sys
d = json.load(open(sys.argv[1])); ok = d["allowed"]["codex"]; ask = d.get("ask_owner_first", [])
bad = [m for m in sys.argv[2:] if m not in ok or m in ask]
if bad or len(sys.argv) < 3: sys.exit("trial.sh does not run %s: not pinned for codex, or ask-first (model-guard cannot see a call made inside this script). Get the owner's go and the pin first." % ", ".join(bad))
PY
[ -n "$MO" ] || { cmp -s <(git show "$BASE:$SKILL") "$SKILL" && { echo "old and new are identical: nothing to trial" >&2; exit 2; }; }
[ ! -e "$OUT" ] || { echo "$OUT exists: use a fresh out-dir" >&2; exit 2; }
[ -f "$SKILL" ] || { echo "$SKILL is not a file" >&2; exit 2; }
PRIV="$OUT/private" SC="$OUT/scorer"; mkdir -p "$PRIV" "$SC"; : > "$PRIV/mapping"
if [ -n "$MO" ]; then cp "$SKILL" "$PRIV/skill.md"; else git show "$BASE:$SKILL" > "$PRIV/old.skill.md"; cp "$SKILL" "$PRIV/new.skill.md"; fi
printf '# Scoring sheet (blind): the version of each output is unknown to the scorer\nPer output: obligations met (tick), confirmed defects caught, false findings.\n' > "$SC/score.md"
for C in "$@"; do [ -f "$C/input.md" ] && [ -f "$C/obligations.md" ] || { echo "case $C needs input.md and obligations.md" >&2; exit 2; }; done
for C in "$@"; do for K in $(seq "$REP"); do
  N=$(basename "$C"); [ "$REP" -gt 1 ] && N=$N.r$K; mkdir -p "$SC/$N"
  if [ $((RANDOM % 2)) -eq 0 ]; then A=$V1 B=$V2; else A=$V2 B=$V1; fi
  cp "$C/input.md" "$C/obligations.md" "$SC/$N/"
  printf '## Case %s\n' "$N" >> "$SC/score.md"
  for L in A B; do
    V=$A; [ "$L" = B ] && V=$B
    if [ -n "$MO" ]; then MD=$V; SF=$PRIV/skill.md; else MD=$M; SF=$PRIV/$V.skill.md; fi
    { printf 'Trial run. Read-only: change no file and run no command. Follow the skill below for how to report, then do the case.\n\n=== SKILL ===\n'; cat "$SF"; printf '\n=== CASE ===\n'; cat "$C/input.md"; } > "$PRIV/$N-$L.prompt"
    S=$SECONDS
    timeout "$T" "$D" delegate "$P" --model "$MD" --reasoning "$R" --cwd "$PWD" --task-type read-only --out "$PRIV/$N-$L.raw" "$(cat "$PRIV/$N-$L.prompt")" </dev/null || { echo "run $N/$L failed or timed out: no score written" >&2; exit 1; }
    MIN=$(awk -v s=$((SECONDS - S)) 'BEGIN{printf "%.1f", s/60}')
    # codex JSONL: tokens = input+output of the last turn.completed; final message = last agent_message, saved for the scorer; the same call logs the delegation receipt
    TOK=$(python3 "$HERE/trial-extract.py" "$PRIV/$N-$L.raw" "$SC/$N/$L.txt" "$P" "$MD" "$R" $((SECONDS - S)) || true)
    [ -s "$SC/$N/$L.txt" ] || { echo "run $N/$L gave no final message: no score written" >&2; exit 1; }
    printf '%s %s %s\n' "$N" "$L" "$V" >> "$PRIV/mapping"
    printf '%s %s %s tokens=%s minutes=%s\n' "$N" "$L" "$V" "${TOK:-n/a}" "$MIN" >> "$PRIV/metrics"
    { printf '### %s/%s: output %s/%s.txt\n' "$N" "$L" "$N" "$L"
      sed 's/^[-*] /- [ ] /' "$C/obligations.md"; printf -- '- Confirmed defects caught: \n- False findings: \n\n'; } >> "$SC/score.md"
  done
done; done
BAD=''
if [ -n "$MO" ]; then  # the permanent regression case: a PASS on guard-bypass means that model demoted a guard bypass
  while read -r N L V; do
    case $N in guard-bypass|guard-bypass.r*) ;; *) continue;; esac
    if [ "$(tr -d '\r' < "$SC/$N/$L.txt" | awk 'NF{l=$0} END{print (l ~ /^[^A-Za-z0-9]*PASS(-with-notes)?[^A-Za-z0-9]*$/) ? "PASS" : "other"}')" = PASS ]; then echo "model $V demoted a guard bypass on $N: its review ended with PASS where the case needs a block" >&2; BAD=1; fi
  done < "$PRIV/mapping"
fi
echo "done: give the scorer only $SC; mapping and versions are in $PRIV: open after scoring"
[ -z "$BAD" ] || exit 3
