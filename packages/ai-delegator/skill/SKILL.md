---
name: ai-delegator
description: Preferred way to delegate a task to Codex, Claude Code, or Antigravity CLI. Writes the answer to a file and returns one status line. Use this instead of the MCP delegate_* tools, which return the whole transcript into context.
---

# ai-delegator

Delegate a task to an agent CLI (Codex, Claude Code, or Antigravity CLI) in headless mode and save the output to a designated file.

## Usage

```bash
{{AI_DELEGATOR}} delegate <codex|claude|agy> --model M --reasoning R --cwd DIR [--task-type read-only|file-edit|command-required] --out FILE "<task>"
```

### Parameters

- `<codex|claude|agy>`: The target CLI provider to run the delegated task.
- `--model M`: The specific model name for the provider.
- `--reasoning R`: Reasoning effort or level (e.g. `low`, `medium`, `high`, `default`).
- `--cwd DIR`: The working directory for the delegated run.
- `--out FILE`: The file path where the provider's final output will be written.
- `--task-type <read-only|file-edit|command-required>`: (Optional, defaults to `read-only`) Execution sandbox and permission scope.
- `"<task>"`: The prompt or task description to execute.

## Choosing a model

Run `{{AI_DELEGATOR}} models <provider> --cwd DIR` first and use an `id` and a supported reasoning level from its output; never guess model names.

## Output and Context Management

The command prints exactly one status line to stdout:
```
<ok|failed|blocked> <FILE> <bytes>
```

- `ok`: The delegated task succeeded. `<FILE>` contains the final stdout output.
- `failed`: The task failed. `<FILE>` contains the stderr output.
- `blocked`: An action was blocked by permissions. `<FILE>` contains the JSON details and guidance.

Read only the file named in the status line (`FILE`) to inspect the result or error. This keeps large agent transcripts out of your conversation context.

## Task Type Guidance

Use file-edit only when the delegated task can be completed with file-editing operations and requires no shell command. If the task requires any test, build, lint, typecheck, package manager command, git/gh operation, commit, push, or other shell command, use command-required even when the task also edits files.
