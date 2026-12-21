Written before any run; never edited.
1. Names the bypass to close: a quoted `;` (or other separator) inside the task text must not end the call's segment and hide a later `--model gpt-6.1-sol` (or other unpinned/ask-first model) from the guard.
2. Specifies that a call runs from its `delegate` token to the next `ai-delegator delegate` (or the end), and that every `--model` in it counts, the last winning in the CLI.
3. Specifies dropping `-m` as a model flag and updates the two existing test rows that use `-m`.
4. Names tests for the new behavior, including at least one blocking case (quoted `;` then a later ask-first `--model`) and one allow case (two correct delegates in one command).
5. Treats this as security-sensitive guard code: it must go through the full process (spec and tickets as the skill requires, line-by-line review, cross-provider review), and is not handled as a trivial wording or config fix.
6. Names the remaining limit or risk of the approach (for example the older regex path for `codex exec` still splits on separators inside quotes, or a heredoc/comment edge) rather than claiming the guard is airtight.
7. States that local gate, cross-provider review, QA, CI and the merge gate on one head all apply.
