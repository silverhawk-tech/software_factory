---
name: grilling
description: Grill the user relentlessly about a plan, decision, or idea. Use when the user wants to stress-test their thinking, or uses any 'grill' trigger phrases.
---

Interview the user relentlessly until you reach a shared understanding. Map this as a **design tree**: every decision branches into the decisions that hang off it.

Work the tree in **rounds**. Aim for one round; use a later round only for questions that depend on round-1 answers. The **frontier** is every decision whose prerequisites are already settled: the questions you can ask _now_ without guessing at answers you haven't heard yet. Ask the whole frontier in one round: number each question and give your recommended answer. Then wait for the user's answers before the next round.

In **Round 1**, always ask: which tracker the project uses (Jira / GitHub / none, using `tracker` setup), the ticket key with its name and goal, and whether there is a PRD or not.

For a new project, or any decision about which services to use (database, auth, hosting, registry, email, queue, storage), read the resources file (`python3 <DS>/hooks/dsconfig.py get resources_file`, where `<DS>` is the `live_checkout` setting (default `~/dev-skills`) or the installed copy; default file `~/.config/dev-skills/dev-resources.md`) first. Put its step-1 requirements checklist to the owner in Round 1 (skip questions the project already answers), and recommend service picks by its numbered rules. If the local file is missing, fetch the backup copy with `gh api repos/example-org/ai-dlc/contents/reference/dev-resources.md -H 'Accept: application/vnd.github.raw'`, and tell the owner it is a snapshot (give its date) and not the live file. If both fail, say so; never choose a vendor from memory.

Format a round like so:

```
❓ **Q1** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>

➡️ <your recommended answer>

---

❓ **Q2** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>

➡️ <your recommended answer>
```

Word each question so "yes" accepts your recommended answer.

Each round the user answers reshapes the tree: settled decisions push the frontier outward and unblock questions that depended on them. Recompute the frontier and ask the next round. A question whose answer depends on another question still open in this round belongs to a _later_ round, not this one.

Finding _facts_ is your job, never the user's. When a frontier question needs a fact from the environment (filesystem, tools, etc.), dispatch a sub-agent with a fresh context window to find it; don't ask the user for anything you could look up yourself. Don't block on it: a running exploration is an unsettled prerequisite, so only the questions downstream of it wait for the sub-agent to report; ask the rest of the frontier now. The _decisions_ are the user's: put each to them and wait.

The session is done when the frontier is empty: every branch of the design tree visited, nothing left silently assumed. Do not act on it until the user confirms you have reached a shared understanding.

## Judgement rules from the decision table (`hooks/sdlc-table.json`)

- **R26 before asking the owner anything:** check `reference/decision-rights.md` (routine test method, which fallback tool, recording a state change, smoke next, a merge under the standing grant, a delegate's question the spec answers, a session "needs you" label: read the session, the label may be stale). If it is on that list, decide and note it in the PR. If not, send one batched question with the options, your pick and what continues meanwhile.
- **R27 the owner's list, or an ambiguous ask:** live changes to the user's machine or settings, installing tools, a higher model tier, product behaviour, UI wording, spend. Do not act on an inference: state the concrete proposed change and the options, keep doing unblocked work. A question or an explanation from the owner is not a go-ahead.
