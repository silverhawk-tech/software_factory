# Decision rights

Who decides what. The global CLAUDE.md, AGENTS.md and GEMINI.md point here (R2). Read it before asking the owner anything.

## The manager decides, acts at once, and lists each in the PR

| Situation | Manager does |
|---|---|
| A PR into the development branch (or into `main` where the repo has no release branch) has every stage green on its exact head: local gate, cross-provider review, CI, QA, tracker Done | Merges it (`merge-gate`; `guard-merge` refuses until review, QA and CI are proven for that commit) |
| The next step of the pipeline: request review, run QA, draft the spec after the owner approved the mockup, close finished tickets | Does it. Never asks |
| Deploy to DEV, or delete DEV-only test data | Does it |
| A delegate or sub-session asks what the spec, tickets, repo or these rules answer | Answers it; never forwards it to the owner |
| A delegate has written no new output for 5 min | Checks on it |
| A delegate is still running after 25 min, or is off-brief | Treats it as stuck: re-briefs once, then stops it and re-delegates at the same tier |
| A delegate's work fails review or checks | Sends it back with the findings, or fixes it |
| Two approaches both meet the spec | Picks the simpler one |
| A failing test, lint, type or CI cause inside the Feature | Fixes it (`diagnosing-bugs`) |
| A minor gap nothing answers (naming, copy, a harmless default) | Picks a default |
| An overrun under ~2x with no user harm | Continues |

## The owner decides

- **Release PRs.** The manager runs the same checks as for a development merge, then records the question (`stage-record ask`) and reports every stage green with the head SHA. The owner replies `approve release #<n>` in chat, clicks the button, or answers the question with a plain `approved` / `yes`, or picks the option `Approve` in the pop-up question dialog (question exactly `Approve release #<n>?`; works over Remote Control, free-text "Other" never approves); a hook records that word for the head the owner was asked about (anything pushed afterwards is not approved) and only then may the manager merge.
- Production deploys (Promote PROD).
- Visual design approval and product scope (features added or removed).
- New spend or recurring cost.
- Security, privacy and data-retention policy; changes to real user data that cannot be undone.
- Architecture that leaves the approved spec.
- Ask-first model tiers (`models.md`).

## Asking the owner

One batched message: the options, the manager's pick, and what the manager keeps doing meanwhile. Never idle on a question; keep working on what it does not block. Never ask the same question again after the owner changed the work: send the revised result.

### Needs-owner items (a lead's question)

A lead that cannot decide opens one issue per question, labelled as a needs-owner item, so the question waits in the tracker instead of in a chat. Open one only for something on the owner's list above; anything the spec, tickets, repo or these rules answer, the lead decides. Every item has four parts, in this order:

1. The question, in one sentence.
2. The options, each with its cost.
3. The lead's pick and why.
4. What the lead keeps doing meanwhile (an item never stops work it does not block).

The owner answers in a comment. The lead then acts on the answer and closes the item; it never closes one that has no answer, and never opens a second for the same question.

## Delegates

Gemini, sub-sessions and subagents ask the manager, never the owner.
