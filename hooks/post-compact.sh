#!/usr/bin/env bash
# SessionStart (matcher: compact) hook: stdout is added to the model's context.
# {{DS}} in standing-orders.md is this tree's own root, so the paths are right wherever it is installed.
here="$(cd "$(dirname "$0")" && pwd)"
ds="$(dirname "$here")"
text="$(cat "$here/standing-orders.md")"
printf '%s\n' "${text//\{\{DS\}\}/"$ds"}"
