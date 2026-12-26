import { expect, mock, test } from 'claude-code/testing'

const MIN = 60_000
const BAND = {
  plugin: 'manager-watch',
  component: 'AbovePrompt',
  requestId: 'band',
  props: { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 5, bodyColumns: 80, scroll: { offset: 0, bodyRows: 5 }, view: {} },
} as const
// Everything beneath the plugin: a codex run in the background that never ends
// until the test says so, its output file at a size the test sets.
async function rig($: any, on: any) {
  const clock = mock.clock(on)
  on('turn.start', (_: any, e: any) => ({ turnId: e.turnId }))
  const run = { isRunning: true, fuserExit: 99, fuserErr: '', stats: 0, gate: false, ids: 0, exists: true, sessionId: 'cli-uuid', sessionRunning: true, sessionState: undefined as string | undefined, sessionActiveAgo: undefined as number | undefined, sessionActiveAt: undefined as number | undefined, ghRows: [] as unknown[], ghHead: 'h1', ghFails: false, ghArgs: '', size: 10, sent: [] as string[], submitResult: undefined as unknown, messages: [] as unknown[], panes: [] as string[], notified: 0, asked: 0, delegateMs: 0, delegateFails: false, mergeFails: false, mergeInterrupted: false, origins: {} as Record<string, string>, judgeCalls: [] as string[][], selfJudgeCalls: [] as string[][], inFlight: 0, maxInFlight: 0, judge: {} as Record<string, unknown>, opened: [] as unknown[], duringJudge: undefined as undefined | (() => Promise<void>), sessions: [] as unknown[], listFails: false, listArgs: [] as unknown[], toasts: [] as string[], archived: [] as string[], archiveError: undefined as string | undefined, archiveThrows: false, writes: [] as { path: string; text: string }[], files: {} as Record<string, string>, configDir: undefined as string | undefined, selfRow: { sessionId: 'local_self', title: 'Me', cwd: '/w/me', state: 'idle' } as Record<string, unknown> | undefined, selfFails: false, writeFails: false, writeMs: 0 }
  on('session.info', () => ({ value: { transcriptPath: '', scratchpadDir: '/s/abc/scratchpad' } }))
  on('session.id', () => ({ value: run.sessionId }))
  on('session.messages', () => ({ value: run.messages }))
  on('env.get', (_: any, e: any) => ({ value: e.name === 'HOME' ? '/home/u' : e.name === 'CLAUDE_CONFIG_DIR' ? run.configDir : run.env?.[e.name] }))
  on('ui.open', () => {
    run.panes.push('open')

    return { value: { isPlaced: true } }
  })
  on('ui.close', () => {
    run.panes.push('close')

    return { value: undefined }
  })
  on('ui.toast', (_: any, e: any) => {
    run.toasts.push(e.text)

    return { value: undefined }
  })
  on('ui.notify', () => {
    run.notified += 1

    return { value: { isSent: true, channel: 'test' } }
  })
  on('fs.exists', () => ({ value: run.exists }))
  on('fs.stat', () => {
    run.stats += 1

    return { value: { kind: 'file', size: run.size, mtimeMs: 0, isLink: false } }
  })
  on('fs.read', (_: any, e: any) => ({ value: run.files[e.path] ?? 'first\nlast output line' })) // status files from run.files; else a job's output
  on('fs.write', async (_: any, e: any) => {
    run.maxInFlight = Math.max(run.maxInFlight, ++run.inFlight)
    if (run.writeMs) await clock.sleep(run.writeMs)
    run.inFlight--
    if (run.writeFails) throw new Error('EPERM')
    run.writes.push({ path: e.path, text: e.text })
    run.files[e.path] = e.text

    return { value: undefined }
  })
  on('process.run', async (_: any, e: any) => {
    if (String(e.argv[1]).endsWith('sdlc-judge.py')) {
      const cwd = e.argv[e.argv.indexOf('--cwd') + 1]
      ;(cwd === '/' ? run.selfJudgeCalls : run.judgeCalls).push(e.argv)
      const d = run.judge[cwd] ?? run.judge['*'] ?? { row: 'R32', step: 'dirty', next: 'uncommitted changes on b: finish the story', done: false, stage: 'implement', needs_owner: false }
      await run.duringJudge?.() // what happens while the (slow) judge runs
      if (d === 'FAIL') return { value: { exitCode: 2, stdout: 'Traceback', stderr: '', isStdoutTruncated: false } }

      return { value: { exitCode: 0, stdout: JSON.stringify(d), stderr: '', isStdoutTruncated: false } }
    }
    if (e.argv[0] === 'git') {
      if (e.argv[3] === 'branch') return { value: { exitCode: 0, stdout: 'b\n', stderr: '', isStdoutTruncated: false } }
      const o = run.origins[e.argv[2]]

      return { value: { exitCode: o ? 0 : 128, stdout: o ?? '', stderr: '', isStdoutTruncated: false } }
    }
    if (e.argv[0] === 'gh') {
      run.ghArgs = e.argv.join(' ')
      if (run.ghFails) throw new Error('gh failed')

      return { value: { exitCode: 0, stdout: JSON.stringify({ statusCheckRollup: run.ghRows, headRefOid: run.ghHead, url: 'https://github.com/o/r/pull/7', state: 'OPEN' }), stderr: '', isStdoutTruncated: false } }
    }
    if (run.gate) await clock.sleep(1000)
    const exitCode = run.fuserExit !== 99 ? run.fuserExit : run.isRunning ? 0 : 1

    return { value: { exitCode, stdout: '', stderr: run.fuserErr, isStdoutTruncated: false } }
  })
  on('mcp.call', (_: any, e: any) => {
    if (e.tool === 'list_sessions') {
      run.listArgs.push(e.args)

      return { value: run.listFails ? { isError: true, content: [] } : { content: [{ type: 'text', text: JSON.stringify(run.sessions) }] } }
    }
    if (e.tool === 'get_session' && e.args?.session_id === 'self') {
      if (run.selfFails) throw new Error('no ccd')

      return { value: { content: [{ type: 'text', text: JSON.stringify(run.selfRow) }] } }
    }
    if (e.tool === 'archive_session') {
      if (run.archiveThrows) return { value: { isError: true, content: [{ type: 'text', text: 'mcp down' }] } }
      run.archived.push(String(e.args.session_id))

      return { value: run.archiveError ? { isError: true, content: [{ type: 'text', text: run.archiveError }] } : { isError: false, content: [{ type: 'text', text: 'archived' }] } }
    }
    run.opened.push(e)

    return {
    value: { content: [{ type: 'text', text: JSON.stringify({ isRunning: run.sessionRunning, state: run.sessionState, ...(run.sessionActiveAt === undefined && run.sessionActiveAgo === undefined ? {} : { lastActivityAt: new Date(run.sessionActiveAt ?? clock.now() - (run.sessionActiveAgo ?? 0)).toISOString() }) }) }] },
  }})
  on('prompt.submit', (_: any, e: any) => {
    run.sent.push(e.text)

    return run.submitResult ?? { text: e.text }
  })
  on('tool.call', async (_: any, e: any) => {
    run.ids += 1
    if (e.tool === 'mcp__ccd_session__start_session') return { result: { text: `started local_a${run.ids}` } }

    if (e.tool === 'mcp__ccd_pr__bind_pr') return { result: { text: 'https://github.com/o/r/pull/1' } }
    if (e.tool === 'Bash' && /^git push/.test(e.command ?? '')) return { result: { stdout: 'pushed', stderr: '', interrupted: false } }
    if (e.tool === 'Bash' && /gh pr merge/.test(e.command ?? '')) return run.mergeFails ? { isError: true, result: 'not mergeable', text: 'not mergeable' } : { result: { stdout: 'merged', stderr: '', interrupted: run.mergeInterrupted } }
    if (e.tool.startsWith('mcp__ai-delegator__')) {
      await clock.sleep(run.delegateMs)
      if (run.delegateFails) return { isError: true, result: 'denied', text: '{ "reason": "action-not-allowed" }' }

      return { result: { text: 'PASS' } }
    }

    return { result: { backgroundTaskId: `t${run.ids}`, stdout: '', stderr: '', interrupted: false } }
  })
  on('tool.register', () => ({ value: { name: 'feature_watch' } }))
  on('turn.complete', () => ({ text: '' }))
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  const session = mock.session(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })

  return { clock, run, session }
}

const watchCodex = ($: any) =>
  $.tool.call({ tool: 'Bash', command: 'codex exec go < /dev/null', run_in_background: true })

test('a background ai-delegator delegate run gets a band row of its provider, not one named in the task', async ($, on) => {
  const { clock } = await rig($, on)
  await $.tool.call({ tool: 'Bash', command: 'ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o "review the agy config"', run_in_background: true })
  await clock.advance(TICK())
  const band = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await band.find({ type: 'Text', text: /codex 0m/ })).toBeDefined()
  await band.unmount()
})

test('on when an item is added, off when the list is empty, band on both surfaces', async ($, on) => {
  const { clock, run } = await rig($, on)

  for (const surface of ['terminal', 'desktop'] as const) {
    const none = await $.ui.mount({ ...BAND, surface })
    expect(await none.find({ type: 'Text', text: /nothing running/ })).toBeDefined() // always on: an empty band says so
    await none.unmount()
  }

  await watchCodex($)
  await clock.advance(TICK())

  for (const surface of ['terminal', 'desktop'] as const) {
    const band = await $.ui.mount({ ...BAND, surface })
    expect(await band.find({ key: 'toggle' })).toBeDefined()
    expect(await band.find({ type: 'Text', text: /codex 0m/ })).toBeDefined()
    // Details opens each item with its last output line, Hide folds it again.
    await band.press({ key: 'details' })
    expect(await band.find({ type: 'Text', text: /last output line/ })).toBeDefined()
    await band.press({ key: 'details' })
    expect(await band.find({ type: 'Text', text: /last output line/ })).toBeUndefined()
    await band.unmount()
  }

  // Silent for 5 min: the band says so.
  await clock.advance(5 * MIN)
  const quiet = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await quiet.find({ type: 'Text', text: /codex 5m quiet/ })).toBeDefined()
  await quiet.unmount()
  run.sent.length = 0 // the 5 min check nudge fired too

  run.isRunning = false
  await clock.advance(TICK())
  expect(run.sent).toHaveLength(1)
  expect(run.sent[0]).toMatch(/codex finished.*read the diff, rerun the checks/s)

  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /nothing running/ })).toBeDefined() // always on: an empty band says so
  await band.unmount()
})

test('silent 5 min is a check nudge, 25 min is stuck, then the cap hands over to the owner', async ($, on) => {
  const { clock, run } = await rig($, on)
  await watchCodex($)
  await clock.advance(TICK())

  await clock.advance(4 * MIN)
  expect(run.sent).toHaveLength(0)

  await clock.advance(MIN)
  expect(run.sent).toHaveLength(1)
  expect(run.sent[0]).toMatch(/no new output for 5m/)

  await clock.advance(5 * MIN)
  expect(run.sent).toHaveLength(2)
  await clock.advance(5 * MIN)
  expect(run.sent).toHaveLength(3)
  expect(run.notified).toBe(0)

  // 3 nudges used: nothing more for the manager, the owner is told once.
  await clock.advance(30 * MIN)
  expect(run.sent).toHaveLength(3)
  expect(run.notified).toBe(1)
})

test('25 min of running, even with output, is a stuck nudge', async ($, on) => {
  const { clock, run } = await rig($, on)
  await watchCodex($)
  for (let m = 1; m <= 26; m += 1) {
    run.size += 1
    await clock.advance(MIN)
  }
  expect(run.sent).toHaveLength(1)
  expect(run.sent[0]).toMatch(/treat it as stuck/)
})

test('AskUserQuestion is held once for the decision-rights check', async ($, on) => {
  await rig($, on)
  const first = await $.tool.call({ tool: 'AskUserQuestion', questions: [] })
  expect(JSON.stringify(first)).toMatch(/decision-rights\.md/)
  expect(JSON.stringify(first)).not.toMatch(/until PR 9|branch of dev-skills/) // PR 9 merged long ago
  const second = await $.tool.call({ tool: 'AskUserQuestion', questions: [] })
  expect(JSON.stringify(second)).not.toMatch(/decision-rights/)
})

test('during a turn the nudge is a reminder row, not a new turn', async ($, on) => {
  const { clock, run, session } = await rig($, on)
  await watchCodex($)
  await $.turn.start({ turnId: 't', text: 'go' })
  run.isRunning = false
  await clock.advance(TICK())
  expect(run.sent).toHaveLength(0)
  expect(JSON.stringify(session.appended())).toMatch(/codex finished/)
})

function TICK() {
  return 30_000
}

const label = (r: { sent: string[] }) => r.sent.join('\n')

test('a tick does not wipe an item added, or bring back one dropped, while it ran', async ($, on) => {
  const { clock, run } = await rig($, on)
  await watchCodex($) // t1
  run.gate = true // fuser now takes 1 s of clock, so the tick is mid-flight
  const mid = clock.advance(TICK())
  await clock.settle()
  await watchCodex($) // t2 added during the tick
  await clock.advance(2000)
  await mid
  run.gate = false
  run.isRunning = false
  await clock.advance(TICK())
  // both ended afterwards: had t2 been wiped, only one finished note would exist
  expect(label(run).match(/codex finished/g)?.length).toBe(2)
})

test('"codex finished" waits for the output file to exist, even when no process holds it', async ($, on) => {
  const { clock, run } = await rig($, on)
  await watchCodex($)
  run.exists = false
  run.isRunning = false
  await clock.advance(2 * TICK())
  expect(run.sent.join('\n')).not.toMatch(/codex finished/)
  run.exists = true
  await clock.advance(TICK())
  expect(label(run)).toMatch(/codex finished/)
})

test('a notice that a session merged or ended says it cannot start the next session', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_a', title: 'Lab', cwd: '/w/base', state: 'idle', startedBy: 'local_self' }]
  await clock.advance(TICK())
  run.sessions = [{ sessionId: 'local_a', title: 'Lab', cwd: '/w/base', state: 'idle', prNumber: 30, prState: 'MERGED', startedBy: 'local_self' }]
  await clock.advance(TICK())
  expect(run.sent.join('\n')).toMatch(/cannot start a session.*send any message first/)
})

test('only fuser\'s "no process" answer counts as finished', async ($, on) => {
  const { clock, run } = await rig($, on)
  await watchCodex($)
  run.fuserExit = 127
  run.fuserErr = 'fuser: command not found'
  await clock.advance(2 * TICK())
  expect(run.sent).toHaveLength(0)
  run.fuserExit = 1
  run.fuserErr = ''
  await clock.advance(TICK())
  expect(label(run)).toMatch(/codex finished/)
})

test('a sub-session ends by its own state, not by any session event', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.tool.call({ tool: 'mcp__ccd_session__start_session' })
  await $.tool.call({ tool: 'mcp__ccd_session__start_session' })
  run.sessionRunning = false
  await clock.advance(2 * MIN)
  expect(label(run).match(/session session ended/g)?.length).toBe(2)
  expect(label(run)).toMatch(/cannot start a session.*send any message first/s)
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /nothing running/ })).toBeDefined() // always on: an empty band says so
  await band.unmount()
})

test('a CI watch that cannot read its checks ends and says so', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.ghFails = true
  await $.tool.call({ tool: 'mcp__ccd_pr__bind_pr', url: 'https://github.com/o/r/pull/1' })
  await clock.advance(15 * MIN)
  expect(label(run)).toMatch(/CI: could not be checked 5 times/)
})

test('one timer however often the session starts, and a stale blocking item goes', async ($, on) => {
  const { clock, run } = await rig($, on)
  await watchCodex($)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  run.stats = 0
  await clock.advance(TICK())
  expect(run.stats).toBe(1)
})

test('a turn that never completed does not keep nudges waiting for a row', async ($, on) => {
  const { clock, run, session } = await rig($, on)
  await watchCodex($)
  await $.turn.start({ turnId: 't', text: 'go' }) // aborted: no turn.complete follows
  await clock.advance(11 * MIN)
  run.isRunning = false
  await clock.advance(TICK())
  expect(label(run)).toMatch(/codex finished/)
  expect(JSON.stringify(session.appended())).not.toMatch(/codex finished/)
})

test('a retry of a failed delegate call shows its try, total time and the first failure', async ($, on) => {
  const { clock, run } = await rig($, on)
  const gemini = () => $.tool.call({ tool: 'mcp__ai-delegator__delegate_agy', task: 'review' })
  run.delegateMs = 6 * MIN
  run.delegateFails = true
  const first = gemini()
  await clock.advance(6 * MIN)
  await first
  run.delegateFails = false
  const second = gemini()
  await clock.advance(4 * MIN + TICK())
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /gemini 4m \(try 2, 10m total\)/ })).toBeDefined()
  await band.press({ key: 'details' })
  expect(await band.find({ type: 'Text', text: /try 1: action-not-allowed/ })).toBeDefined()
  await band.unmount()
  await clock.advance(2 * MIN)
  await second
  // A success clears the record: the next call starts at try 1 again.
  const third = gemini()
  await clock.advance(TICK())
  const again = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await again.find({ type: 'Text', text: /gemini 0m$/ })).toBeDefined()
  await again.unmount()
  await clock.advance(6 * MIN)
  await third
})

test('three failures in a row add up; the record ends after 10 min or a new session', async ($, on) => {
  const { clock, run } = await rig($, on)
  const codex = () => $.tool.call({ tool: 'mcp__ai-delegator__delegate_codex', task: 'x' })
  const band = async (re: RegExp) => {
    const b = await $.ui.mount({ ...BAND, surface: 'desktop' })
    const hit = await b.find({ type: 'Text', text: re })
    await b.unmount()

    return hit
  }
  run.delegateMs = 2 * MIN
  run.delegateFails = true
  for (let k = 0; k < 2; k++) {
    const c = codex()
    await clock.advance(2 * MIN)
    await c
  }
  const third = codex()
  await clock.advance(MIN + TICK())
  expect(await band(/codex 1m \(try 3, 5m total\)/)).toBeDefined()
  await clock.advance(MIN)
  await third
  await clock.advance(11 * MIN) // past the retry window
  const late = codex()
  await clock.advance(TICK())
  expect(await band(/codex 0m$/)).toBeDefined()
  await clock.advance(2 * MIN)
  await late
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const fresh = codex()
  await clock.advance(TICK())
  expect(await band(/codex 0m$/)).toBeDefined()
  await clock.advance(2 * MIN)
  await fresh
})

test('CI is read from the PR rollup: running, then one failing', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.tool.call({ tool: 'mcp__ccd_pr__bind_pr', pr: 1 })
  run.ghRows = [{ name: 'checks', status: 'IN_PROGRESS', conclusion: '' }, { context: 'legacy', state: 'SUCCESS' }]
  await clock.advance(3 * MIN)
  expect(run.sent).toHaveLength(0)
  run.ghRows = [{ name: 'checks', status: 'COMPLETED', conclusion: 'FAILURE' }, { context: 'legacy', state: 'SUCCESS' }]
  await clock.advance(3 * MIN)
  expect(run.sent.join('\n')).toMatch(/CI finished: 1 failing \(checks\)/)
  expect(run.sent.join('\n')).toMatch(/Read the failing logs/)
  expect(run.ghArgs).toBe('gh pr view https://github.com/o/r/pull/1 --json statusCheckRollup,headRefOid')
})

test('CI all green, legacy statuses included; a pending legacy status waits', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.tool.call({ tool: 'mcp__ccd_pr__bind_pr', pr: 1 })
  run.ghRows = [{ name: 'checks', status: 'COMPLETED', conclusion: 'SUCCESS' }, { context: 'legacy', state: 'PENDING' }]
  await clock.advance(3 * MIN)
  expect(run.sent).toHaveLength(0)
  run.ghRows = [{ name: 'checks', status: 'COMPLETED', conclusion: 'SKIPPED' }, { context: 'legacy', state: 'SUCCESS' }]
  await clock.advance(3 * MIN)
  expect(run.sent.join('\n')).toMatch(/CI finished: all green/)
  expect(run.sent.join('\n')).not.toMatch(/failing logs/) // the owner saw "all green. Read the failing logs" (2026-12-04)
})

test('CI that ended is seen within a tick; a new push restarts the CI clock and its nudge count', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.tool.call({ tool: 'mcp__ccd_pr__bind_pr', pr: 1 })
  run.ghRows = [{ name: 'checks', status: 'IN_PROGRESS', conclusion: '' }]
  await clock.advance(45 * MIN) // the first run is nudged up to the cap
  run.ghHead = 'h2' // a new push
  const before = run.sent.length
  await clock.advance(5 * MIN)
  run.ghRows = [{ name: 'checks', status: 'COMPLETED', conclusion: 'SUCCESS' }, { name: 'later-job', status: 'IN_PROGRESS', conclusion: '' }]
  await clock.advance(5 * MIN) // 10 min since the push: not stuck; a job starting later in the same run does not restart the clock
  expect(run.sent.slice(before).join('\n')).not.toMatch(/stuck/)
  await clock.advance(16 * MIN) // the new run passes 25 min: it is nudged again
  expect(run.sent.slice(before).join('\n')).toMatch(/CI has run 2\dm: treat it as stuck/)
  run.ghRows = [{ name: 'checks', status: 'COMPLETED', conclusion: 'SUCCESS' }, { name: 'later-job', status: 'COMPLETED', conclusion: 'SUCCESS' }]
  await clock.advance(MIN / 2)
  expect(run.sent.join('\n')).toMatch(/CI finished: all green/)
})

test('a 3-minute GitHub outage does not end a CI watch', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.tool.call({ tool: 'mcp__ccd_pr__bind_pr', pr: 1 })
  run.ghRows = []
  await clock.advance(3 * MIN)
  expect(run.sent.join('\n')).not.toMatch(/no longer watched/)
  run.ghRows = [{ name: 'checks', status: 'COMPLETED', conclusion: 'SUCCESS' }]
  await clock.advance(MIN)
  expect(run.sent.join('\n')).toMatch(/CI finished: all green/)
})

// ---- the Feature watchdog and the console ----
const FEATURE = 'mcp__manager-watch__feature_watch'
const WATCH = 10 * MIN
const feature = ($: any, name: string, extra: Record<string, unknown> = {}) =>
  $.tool.call({ tool: FEATURE, action: 'on', name, cwd: `/w/${name}`, ...extra })
// A development session as the band sees it: its own status file holds a judged row (its Feature watch is on).
const dev = (run: any, clock: any, id: string, row: Record<string, unknown> = {}) => {
  run.files[`/home/u/.claude/manager-watch/status/${id}.json`] = JSON.stringify({ version: 1, writer: id, writtenAt: clock.now(), sessions: [{ id, stage: 'review', mark: 'In progress', next: null, judged: true, at: clock.now(), ...row }] })
}
const idle = async ($: any) => {
  await $.turn.start({ turnId: 'f', text: 'go' })
  await $.turn.complete({ turnId: 'f', answer: 'ok' })
}

test('feature_watch on: the judge is asked at once, nothing is sent while the manager works', async ($, on) => {
  const { run } = await rig($, on)
  await $.turn.start({ turnId: 't', text: 'go' })
  await feature($, 'A')
  expect(run.judgeCalls).toHaveLength(1)
  expect(run.judgeCalls[0].slice(0, 3)).toEqual(['python3', expect.stringMatching(/sdlc-judge\.py$/), '--check'])
  expect(run.judgeCalls[0]).toContain('/w/A')
  expect(run.sent).toHaveLength(0)
})

test('while on and idle, every 10 min the judge sends the exact next step; 3 nudges per row, then the owner', async ($, on) => {
  const { clock, run } = await rig($, on)
  await feature($, 'A')
  run.sent.length = 0
  await idle($)
  await clock.advance(WATCH)
  expect(run.sent).toHaveLength(1)
  expect(run.sent[0]).toMatch(/Feature A, nudge 1 of 3, table row R32\.dirty\): uncommitted changes on b: finish the story/)
  await clock.advance(WATCH)
  await clock.advance(WATCH)
  expect(run.sent).toHaveLength(3)
  expect(run.sent[2]).toMatch(/nudge 3 of 3/)
  expect(run.notified).toBe(0)
  await clock.advance(WATCH)
  expect(run.sent).toHaveLength(3)
  expect(run.notified).toBe(1)
  await clock.advance(WATCH)
  expect(run.notified).toBe(1)
  // a different row starts its own count
  run.judge['*'] = { row: 'R32', step: 'unpushed', next: '2 commit(s) are not pushed', done: false, stage: 'gate', needs_owner: false }
  await clock.advance(WATCH)
  expect(run.sent).toHaveLength(4)
  expect(run.sent[3]).toMatch(/nudge 1 of 3, table row R32\.unpushed/)
})

test('a step that changes while the manager works is told at once, once; the same step is not repeated and costs no nudge', async ($, on) => {
  const { clock, run, session } = await rig($, on)
  await feature($, 'A')
  await $.turn.start({ turnId: 'n', text: 'go' })
  await $.tool.call({ tool: 'Read', file_path: '/x' })
  run.sent.length = 0
  run.judge['*'] = { row: 'R32', step: 'unpushed', next: '2 commit(s) are not pushed', done: false, stage: 'gate', needs_owner: false, head: 'abc1234' }
  await clock.advance(WATCH - MIN)
  await $.tool.call({ tool: 'Read', file_path: '/x' }) // the turn is alive when the judge looks
  await clock.advance(MIN)
  const told = () => (JSON.stringify(session.appended()).match(/next step, Feature A, table row R32\.unpushed/g) ?? []).length
  expect(told()).toBe(1)
  expect(run.sent).toHaveLength(0)
  await clock.advance(WATCH - MIN)
  await $.tool.call({ tool: 'Read', file_path: '/x' })
  await clock.advance(MIN)
  expect(told()).toBe(1)
})

test('a sub-session that waits on the user (needs_input) is not warned as quiet', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.tool.call({ tool: 'mcp__ccd_session__start_session' })
  run.sent.length = 0
  run.sessionState = 'needs_input'
  run.sessionActiveAt = clock.now()
  await clock.advance(40 * MIN)
  expect(run.sent.filter(x => /no activity|stuck/.test(x))).toHaveLength(0)
  run.sessionState = 'working' // answered: the quiet clock starts from here, not from before the question
  await clock.advance(10 * MIN)
  expect(run.sent.filter(x => /no activity/.test(x))).toHaveLength(0)
  await clock.advance(10 * MIN)
  expect(run.sent.filter(x => /no activity/.test(x)).length).toBeGreaterThanOrEqual(1)
})

test('no nudge while a turn runs, a job runs, or the owner is asked; nothing left switches the watch off', async ($, on) => {
  const { clock, run } = await rig($, on)
  await feature($, 'A')
  run.sent.length = 0
  await $.turn.start({ turnId: 't', text: 'go' })
  await clock.advance(5 * MIN)
  await $.tool.call({ tool: 'Read', file_path: '/x' }) // the turn is alive: a tool call within 10 min
  await clock.advance(5 * MIN)
  expect(run.sent).toHaveLength(0)
  await $.turn.complete({ turnId: 't', answer: 'ok' })
  await watchCodex($)
  await clock.advance(WATCH)
  expect(run.sent.filter(x => /Feature A/.test(x))).toHaveLength(0)
  run.isRunning = false
  await clock.advance(TICK())
  run.sent.length = 0
  run.judge['*'] = { row: 'R33', step: 'waiting_owner', next: null, done: false, stage: null, needs_owner: true }
  await clock.advance(WATCH)
  expect(run.sent).toHaveLength(0)
  run.judge['*'] = { row: 'R33', step: 'closed', next: null, done: true, stage: 'smoke', needs_owner: false }
  await clock.advance(WATCH)
  const calls = run.judgeCalls.length
  await clock.advance(3 * WATCH)
  expect(run.judgeCalls).toHaveLength(calls) // off: the timer is gone
  expect(run.sent).toHaveLength(0)
})

test('feature_watch answers with plain text, the shape tool.call accepts', async ($, on) => {
  await rig($, on)
  const r = await feature($, 'A')
  expect(typeof r.result).toBe('string')
  expect(r.result).toMatch(/Feature watch on for A/)
})

test('a session registers one Feature at a time: a new name for the same session replaces the old entry', async ($, on) => {
  await rig($, on)
  await feature($, 'ticket-1', { session: 'local_s1', branch: 'feat/t1' })
  await feature($, 'other', { session: 'local_s2', branch: 'feat/o' })
  await feature($, 'ticket-2', { session: 'local_s1', branch: 'feat/t2' })
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  expect(await band.find({ key: 'watch:feature:ticket-2' })).toBeDefined()
  expect(await band.find({ key: 'watch:feature:ticket-1' })).toBeUndefined() // the session's older registration is gone
  expect(await band.find({ key: 'watch:feature:other' })).toBeDefined() // another session's Feature stays
  await band.unmount()
})

test('a new registration for a session is judged at the next poll, not after the old one ages out', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/t1', state: 'idle' }]
  run.judge['/w/t1'] = { row: 'R21', step: null, next: 'merge it', done: false, stage: 'merge', needs_owner: false }
  run.judge['/w/t2'] = { row: null, step: null, next: null, done: false, stage: 'implement', needs_owner: false }
  await feature($, 'T1', { cwd: '/w/t1', session: 'local_s1' })
  await clock.advance(TICK())
  await feature($, 'T2', { cwd: '/w/t2', session: 'local_s1' })
  await clock.advance(TICK())
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  expect(doc.sessions.find((s: any) => s.id === 'local_s1').stage).toBe('implement')
})

test('a judgment still running when its session re-registers is dropped, not stored for the new one', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/t1', state: 'idle' }]
  run.judge['/w/t1'] = { row: 'R21', step: null, next: 'merge it', done: false, stage: 'merge', needs_owner: false }
  run.judge['/w/t2'] = { row: null, step: null, next: null, done: false, stage: 'implement', needs_owner: false }
  await feature($, 'T1', { cwd: '/w/t1', session: 'local_s1' })
  await clock.advance(TICK()) // the session is listed and judged once
  let release = () => {}
  let held = false
  const hang = new Promise<void>(r => { release = r })
  // hold only the session judge (dashboard) for T1, the one whose late result would be stored
  run.duringJudge = () => (held || !run.judgeCalls.at(-1)?.join(' ').match(/\/w\/t1 .*dashboard|dashboard.*\/w\/t1/) ? undefined : ((held = true), hang))
  const poll = clock.advance(11 * MIN) // due again: the T1 session judge starts and hangs
  for (let i = 0; i < 50 && !held; i++) await new Promise(r => setTimeout(r, 0))
  expect(held).toBe(true)
  await feature($, 'T2', { cwd: '/w/t2', session: 'local_s1' })
  release()
  await poll
  await clock.advance(TICK())
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  expect(doc.sessions.find((s: any) => s.id === 'local_s1').stage).toBe('implement')
})

test('feature_watch off stops the checks', async ($, on) => {
  const { clock, run } = await rig($, on)
  await feature($, 'A')
  await $.tool.call({ tool: FEATURE, action: 'off', name: 'A' })
  const calls = run.judgeCalls.length
  await idle($)
  await clock.advance(3 * WATCH)
  expect(run.judgeCalls).toHaveLength(calls)
  expect(run.sent).toHaveLength(0)
  // the manager's off removes it: the band no longer lists A
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /nothing running/ })).toBeDefined() // always on: an empty band says so
  await band.unmount()
})

test('feature_watch off without name removes this session\'s watch in another cwd and stops nudges', async ($, on) => {
  const { clock, run } = await rig($, on)
  await feature($, 'Named', { cwd: '/w/other', session: 'local_self' })
  const res = await $.tool.call({ tool: FEATURE, action: 'off' })
  expect(res.result).toBe('Feature watch off for Named; removed from the band.')
  const calls = run.judgeCalls.length
  await idle($)
  await clock.advance(3 * WATCH)
  expect(run.judgeCalls).toHaveLength(calls)
  expect(run.sent).toHaveLength(0)
})

test('feature_watch off with no match says nothing removed and lists this session\'s watches', async ($, on) => {
  await rig($, on)
  await feature($, 'Only', { cwd: '/w/only', session: 'local_self' })
  const res = await $.tool.call({ tool: FEATURE, action: 'off', cwd: '/w/missing' })
  expect(res.result).toMatch(/^feature_watch off: nothing removed/)
  expect(res.result).toMatch(/Only/)
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  expect(await band.find({ key: 'watch:feature:Only' })).toBeDefined()
  await band.unmount()
})

test('feature_watch off without name removes none when two watches match and lists both', async ($, on) => {
  await rig($, on)
  await feature($, 'One', { cwd: '/w/one' })
  await feature($, 'Two', { cwd: '/w/two' })
  const res = await $.tool.call({ tool: FEATURE, action: 'off' })
  expect(res.result).toMatch(/^feature_watch off: nothing removed/)
  expect(res.result).toMatch(/One/)
  expect(res.result).toMatch(/Two/)
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  expect(await band.find({ key: 'watch:feature:One' })).toBeDefined()
  expect(await band.find({ key: 'watch:feature:Two' })).toBeDefined()
  await band.unmount()
})

test('feature_watch off without name never removes a watch of another session', async ($, on) => {
  await rig($, on)
  await feature($, 'Other', { cwd: '/w/shared', session: 'local_other' })
  const res = await $.tool.call({ tool: FEATURE, action: 'off', cwd: '/w/shared' })
  expect(res.result).toMatch(/^feature_watch off: nothing removed/)
  expect(res.result).toMatch(/Other/)
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  expect(await band.find({ key: 'watch:feature:Other' })).toBeDefined()
  await band.unmount()
})

test('feature_watch off while the judge runs: no nudge for the removed Feature', async ($, on) => {
  const { clock, run } = await rig($, on)
  await feature($, 'A')
  await idle($)
  run.sent.length = 0
  run.duringJudge = async () => {
    run.duringJudge = undefined
    await $.tool.call({ tool: FEATURE, action: 'off', name: 'A' })
  }
  await clock.advance(WATCH)
  expect(run.sent).toHaveLength(0)
})

test('a Feature switched off and on again starts with its line folded', async ($, on) => {
  await rig($, on)
  await feature($, 'A')
  await feature($, 'B')
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  await band.press({ key: 'line:feature:A' })
  expect(await band.find({ type: 'Text', text: /^Spec$/ })).toBeDefined()
  await $.tool.call({ tool: FEATURE, action: 'off', name: 'A' })
  await feature($, 'A')
  expect(await band.find({ type: 'Text', text: /^Spec$/ })).toBeUndefined()
  await band.unmount()
})

test('the console: one line, needs you first, a row per Feature, three actions', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.judge['/w/A'] = { row: 'R33', step: 'waiting_owner', next: null, done: false, stage: 'merge', needs_owner: true }
  run.judge['/w/repo-b'] = { row: 'R32', step: 'ci_red', next: 'CI is red on #5', done: false, stage: 'ci', needs_owner: false }
  run.judge['/w/C'] = { row: null, step: null, next: null, done: false, stage: 'review', needs_owner: false }
  run.judge['/w/D'] = { row: null, step: null, next: null, done: false, stage: 'implement', needs_owner: false }
  await $.turn.start({ turnId: 't', text: 'go' })
  await feature($, 'A', { cwd: '/w/A', session: 'local_abc' })
  for (const n of ['B', 'C', 'D']) await feature($, n, { cwd: n === 'B' ? '/w/repo-b' : `/w/${n}` })
  // B is stalled only once it was nudged while idle
  await $.turn.complete({ turnId: 't', answer: 'ok' })
  await clock.advance(WATCH)
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /AI-DLC · 1 needs you · 1 stalled · 2 in progress/ })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /Needs you/ })).toBeUndefined()
  await band.press({ key: 'details' })
  // three tiles, then one line per Feature with its stage; no headings, no chips until a line is opened
  expect(await band.find({ type: 'Text', text: /^Needs you$/ })).toBeDefined() // the tile
  expect(await band.find({ type: 'Text', text: /^Stalled$/ })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /^Features$/ })).toBeUndefined()
  for (const n of ['A', 'B', 'C', 'D']) expect(await band.find({ key: `watch:feature:${n}` })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /^PR\+CI$/ })).toBeDefined() // B's stage, on its line
  expect(await band.find({ type: 'Text', text: /^Spec$/ })).toBeUndefined()
  expect(await band.find({ type: 'Text', text: /CI is red on #5/ })).toBeUndefined()
  // opening B's line shows its step (folder · next step [row]) and the chips; opening again folds it
  await band.press({ key: 'line:feature:B' })
  expect(await band.find({ type: 'Text', text: /^repo-b · CI is red on #5 \[R32\.ci_red\]$/ })).toBeDefined()
  for (const chip of [/^Spec$/, /^Build$/, /^PR\+CI$/, /^Smoke$/]) expect(await band.find({ type: 'Text', text: chip })).toBeDefined()
  await band.press({ key: 'line:feature:B' })
  expect(await band.find({ type: 'Text', text: /^Spec$/ })).toBeUndefined()
  await band.press({ key: 'line:feature:A' })
  expect(await band.find({ key: 'open:feature:B' })).toBeUndefined()
  expect(await band.find({ type: 'Text', text: /^this session$/ })).toBeDefined() // B, C, D are built in this session: said, not a missing button
  // A needs the owner: listed once, under the heading, with its own row (the old list repeated it as "A waiting for the owner")
  expect(await band.find({ type: 'Text', text: /^A$/ })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /^A .*waiting/ })).toBeUndefined()
  expect(await band.find({ type: 'Text', text: /waiting for the owner/ })).toBeDefined()
  // Nudge now sends the step even past the cap; Watch off ends the Feature's checks; Open session opens its sub-session.
  run.sent.length = 0
  await band.press({ key: 'nudge:feature:B' })
  expect(run.sent[0]).toMatch(/Feature B/)
  await band.press({ key: 'open:feature:A' })
  expect(JSON.stringify(run.opened.at(-1))).toMatch(/open_session_in.*local_abc|local_abc.*open_session_in/s)
  await band.press({ key: 'watch:feature:D' })
  await band.unmount()
  const after = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await after.find({ type: 'Text', text: /AI-DLC · 1 needs you · 1 stalled · 1 in progress/ })).toBeDefined()
  await after.unmount()
})

test('a turn that never completed does not block the watch for ever; Nudge now never counts above 3; an idle sub-session is a fact for the judge', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.tool.call({ tool: 'mcp__ccd_session__start_session' })
  const sid = `local_a${run.ids}`
  await feature($, 'A', { cwd: '/w/A', session: sid })
  await feature($, 'B', { cwd: '/w/B' })
  // a sub-session that stopped running, and was not touched since, is the judge's idle fact
  run.sessionRunning = false
  await clock.advance(2 * MIN)
  await $.turn.start({ turnId: 't', text: 'go' }) // aborted: no turn.complete follows
  run.sent.length = 0
  run.judgeCalls.length = 0
  await clock.advance(2 * WATCH) // the first tick finds the turn alive (tool call within 10 min); the second does not
  expect(run.sent.join('\n')).toMatch(/Feature A, nudge 1 of 3/)
  const factsOf = (cwd: string) => {
    const c = run.judgeCalls.filter(a => a.includes(cwd)).at(-1)!

    return JSON.parse(c[c.indexOf('--facts') + 1]).subsession_idle_min
  }
  expect(factsOf('/w/A')).toBeGreaterThanOrEqual(5)
  expect(factsOf('/w/B')).toBe(0) // another Feature's sub-session is not B's
  await $.tool.call({ tool: 'mcp__ccd_session_mgmt__send_message', to: sid, text: 'go on' })
  run.judgeCalls.length = 0
  await clock.advance(WATCH)
  expect(factsOf('/w/A')).toBe(0)
  // Nudge now past the cap
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  for (let n = 0; n < 4; n += 1) await band.press({ key: 'nudge:feature:A' })
  expect(run.sent.at(-1)).toMatch(/asked by the owner after 3 nudges/)
  expect(run.sent.join('\n')).not.toMatch(/nudge 4 of 3/)
  await band.unmount()
})

test('a Feature capped on its row stays "needs you" while the manager works on, until the row changes', async ($, on) => {
  const { clock, run } = await rig($, on)
  await feature($, 'A')
  await idle($)
  await clock.advance(5 * WATCH) // 3 nudges, then the owner is told
  expect(run.notified).toBe(1)
  await $.turn.start({ turnId: 'g', text: 'go' })
  await $.tool.call({ tool: 'Read', file_path: '/x' })
  await clock.advance(WATCH)
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /1 needs you/ })).toBeDefined()
  await band.unmount()
})

test('a new commit or a row seen while busy starts its own count; the old cap and owner flag do not carry over', async ($, on) => {
  const { clock, run } = await rig($, on)
  await feature($, 'A')
  run.sent.length = 0
  await idle($)
  await clock.advance(5 * WATCH) // dirty is capped, the owner is told
  expect(run.sent).toHaveLength(3)
  expect(run.notified).toBe(1)
  // a new commit, same row: progress, the count starts again
  run.judge['*'] = { row: 'R32', step: 'dirty', next: 'uncommitted changes on b: finish the story', done: false, stage: 'implement', needs_owner: false, head: 'abc1234' }
  await clock.advance(WATCH)
  expect(run.sent).toHaveLength(4)
  expect(run.sent[3]).toMatch(/nudge 1 of 3/)
  // another row seen while the manager works, then back to the first: not capped, owner told again later
  await $.turn.start({ turnId: 'w', text: 'go' })
  await $.tool.call({ tool: 'Read', file_path: '/x' })
  run.judge['*'] = { row: 'R32', step: 'unpushed', next: 'not pushed', done: false, stage: 'gate', needs_owner: false, head: 'abc1234' }
  await clock.advance(WATCH)
  run.judge['*'] = { row: 'R32', step: 'dirty', next: 'uncommitted changes on b: finish the story', done: false, stage: 'gate', needs_owner: false, head: 'abc1234' }
  await $.turn.complete({ turnId: 'w', answer: 'ok' })
  await idle($)
  await clock.advance(WATCH)
  expect(run.sent[run.sent.length - 1]).toMatch(/nudge 1 of 3, table row R32\.dirty/)
})

test('a long-running sub-session with recent activity is not nudged; one silent for 15 min while it works is', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.tool.call({ tool: 'mcp__ccd_session__start_session' })
  run.sent.length = 0
  run.sessionActiveAgo = 60_000 // always active a minute ago
  await clock.advance(40 * MIN) // far past the 25 min that stuck a delegate
  expect(run.sent.filter(x => /stuck|no activity/.test(x))).toHaveLength(0)
  run.sessionActiveAgo = undefined // the app gives no activity time: cannot judge, so no nudge
  run.sessionActiveAt = undefined
  await clock.advance(20 * MIN)
  expect(run.sent.filter(x => /stuck|no activity/.test(x))).toHaveLength(0)
  run.sessionActiveAt = clock.now() // then nothing for 16 min while its state says working
  await clock.advance(16 * MIN)
  const quiet = run.sent.filter(x => /no activity/.test(x))
  expect(quiet.length).toBeGreaterThanOrEqual(1)
  expect(quiet[0]).toMatch(/shown no activity for 1[5-7]m while it works/)
})

test('a sub-session that was quiet, nudged and then moved again gets a fresh count for a later real hang', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.tool.call({ tool: 'mcp__ccd_session__start_session' })
  run.sent.length = 0
  run.sessionActiveAt = clock.now() // quiet from here: a long build
  await clock.advance(60 * MIN) // nudged up to the cap, owner told
  const first = run.sent.filter(x => /no activity/.test(x)).length
  expect(first).toBeGreaterThanOrEqual(1)
  expect(run.notified).toBe(1)
  run.sessionActiveAt = clock.now() // it moves again...
  await clock.advance(MIN)
  run.sessionActiveAt = clock.now() // ...and then hangs for real
  await clock.advance(30 * MIN)
  expect(run.sent.filter(x => /no activity/.test(x)).length).toBeGreaterThan(first)
  expect(run.notified).toBe(2)
})

test('only development is listed: a session judged in any status file, with its stage; others are left out', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [
    { sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'idle' },
    { sessionId: 'local_s2', title: 'Probe', cwd: '/w/probe', state: 'working' },
  ]
  run.judge['/w/probe'] = { row: 'R40', step: null, next: 'run the gate', done: false, stage: 'gate', needs_owner: false }
  dev(run, clock, 'local_s1', { stage: 'review', next: 'record the review' })
  await clock.advance(TICK())
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /AI-DLC · 1 in progress/ })).toBeDefined()
  await band.press({ key: 'details' })
  expect(await band.find({ type: 'Text', text: /^Lab$/ })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /^Review$/ })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /^Probe$/ })).toBeUndefined() // not development: not on the band
  expect(run.judgeCalls.some(a => a.includes('/w/probe'))).toBe(false)
  await band.press({ key: 'line:session:local_s1' })
  expect(await band.find({ type: 'Text', text: /record the review/ })).toBeDefined()
  await band.press({ key: 'open:session:local_s1' })
  expect(JSON.stringify(run.opened.at(-1))).toMatch(/open_session_in.*local_s1|local_s1.*open_session_in/s)
  await band.unmount()
})

test('a sibling session finishing sends no prompt', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.session.start({ cwd: '/w/base', surface: 'terminal', isInteractive: true })
  run.sessions = [{ sessionId: 'local_a', title: 'Lab', cwd: '/w/base', state: 'working' }]
  await clock.advance(TICK())
  run.sent.length = 0
  run.sessions = [{ sessionId: 'local_a', title: 'Lab', cwd: '/w/base', state: 'idle' }]
  await clock.advance(2 * TICK())
  expect(run.sent).toHaveLength(0)
})

test('a session this one started that merges is reported to the manager; finishing or archiving sends nothing', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.session.start({ cwd: '/w/base', surface: 'terminal', isInteractive: true })
  run.sessions = [
    { sessionId: 'local_a', title: 'Lab', cwd: '/w/base', state: 'working', prNumber: 30, prState: 'OPEN', startedBy: 'local_self' },
    { sessionId: 'local_b', title: 'Elsewhere', cwd: '/w/other', state: 'working' },
    { sessionId: 'local_c', title: 'Sub', cwd: '/w/base/wt', state: 'working' },
  ]
  await clock.advance(TICK()) // the first look only learns
  run.sent.length = 0
  await clock.advance(TICK())
  expect(run.sent).toHaveLength(0)
  run.sessions = [
    { sessionId: 'local_a', title: 'Lab', cwd: '/w/base', state: 'idle', prNumber: 30, prState: 'MERGED', startedBy: 'local_self' },
    { sessionId: 'local_b', title: 'Elsewhere', cwd: '/w/other', state: 'idle' },
  ]
  await clock.advance(TICK())
  expect(run.sent).toHaveLength(1)
  expect(run.sent[0]).toMatch(/PR 30 of "Lab" is merged \(this session recorded no merge command of its own for it/)
  expect(run.sent[0]).not.toMatch(/finished|ended|Sub/) // Lab went idle and Sub vanished: no note, the app's own side-session events cover them
  expect(run.sent[0]).not.toMatch(/Elsewhere/)
  await clock.advance(TICK())
  expect(run.sent).toHaveLength(1) // said once
  // a failed list sends nothing
  run.sessions = [{ sessionId: 'local_d', title: 'New', cwd: '/w/base', state: 'working' }]
  await clock.advance(TICK())
  run.listFails = true
  await clock.advance(2 * TICK())
  expect(run.sent).toHaveLength(1)
})

test('a merge is reported only for a session this one started, not an unrelated one in the same folder', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.session.start({ cwd: '/w/base', surface: 'terminal', isInteractive: true })
  const open = (id: string, by?: string, st = 'OPEN') => ({ sessionId: id, title: id, cwd: '/w/base', state: 'working', prNumber: 1, prState: st, startedBy: by })
  run.sessions = [open('local_kid', 'local_self'), open('local_other', 'local_else'), open('local_loner')]
  await clock.advance(2 * TICK())
  run.sent.length = 0
  run.sessions = [open('local_kid', 'local_self', 'MERGED'), open('local_other', 'local_else', 'MERGED'), open('local_loner', undefined, 'MERGED')]
  await clock.advance(TICK())
  expect(run.sent).toHaveLength(1)
  expect(run.sent[0]).toMatch(/PR 1 of "local_kid" is merged \(this session recorded no merge command of its own for it/)
  expect(run.sent[0]).not.toMatch(/local_other|local_loner/)
})

// ---- a merge this session ran itself needs no note ----

async function mergeCase($: any, on: any, cmd: string | undefined, fails = false, kidOrigin = 'git@github.com:o/r.git', extra: Record<string, unknown> = {}) {
  const { clock, run } = await rig($, on)
  run.origins = { '/w/base': 'git@github.com:o/r.git', '/w/kid': kidOrigin }
  await $.session.start({ cwd: '/w/base', surface: 'terminal', isInteractive: true })
  const kid = (st: string) => ({ sessionId: 'local_kid', title: 'Kid', cwd: '/w/kid', state: 'idle', prNumber: 69, prState: st, startedBy: 'local_self' })
  run.sessions = [kid('OPEN')]
  await clock.advance(2 * TICK())
  run.mergeFails = fails
  run.mergeInterrupted = extra.interrupted === true
  if (cmd) await $.tool.call({ tool: 'Bash', command: cmd, run_in_background: extra.run_in_background })
  run.sent.length = 0
  run.sessions = [kid('MERGED')]
  await clock.advance(TICK())
  return run.sent
}

const SHA = '1234567890abcdef1234567890abcdef12345678'
const EXACT = `gh pr merge 69 -R o/r --merge --match-head-commit ${SHA}`

test('a PR this session merged itself (the exact form) sends no merged note', async ($, on) => {
  expect(await mergeCase($, on, EXACT)).toHaveLength(0)
})

test('the three flags may come in any order, and the repo is case-blind', async ($, on) => {
  expect(await mergeCase($, on, `  gh pr merge 69 --match-head-commit ${SHA} --merge -R O/R  `)).toHaveLength(0)
})

test('a PR merged by someone else still sends the merged note', async ($, on) => {
  const sent = await mergeCase($, on, EXACT.replace(' 69 ', ' 70 '))
  expect(sent).toHaveLength(1)
  expect(sent[0]).toMatch(/PR 69 of "Kid" is merged \(this session recorded no merge command of its own for it/)
})

test('the same PR number in another repo still sends its note', async ($, on) => {
  expect(await mergeCase($, on, EXACT, false, 'https://github.com/o/other.git')).toHaveLength(1)
})

test('a kid whose repo cannot be told still gets its note', async ($, on) => {
  expect(await mergeCase($, on, EXACT, false, '')).toHaveLength(1)
})

test('a failed merge command does not hide the merged note', async ($, on) => {
  expect(await mergeCase($, on, EXACT, true)).toHaveLength(1)
})

test('a backgrounded or interrupted merge hides nothing', async ($, on) => {
  expect(await mergeCase($, on, EXACT, false, 'git@github.com:o/r.git', { run_in_background: true })).toHaveLength(1)
})
test('an interrupted merge hides nothing', async ($, on) => {
  expect(await mergeCase($, on, EXACT, false, 'git@github.com:o/r.git', { interrupted: true })).toHaveLength(1)
})

for (const c of [
  'git commit -m "gh pr merge 69"',
  'echo gh pr merge 69',
  'gh pr merge 69',
  'gh pr merge 69 --merge',
  `gh pr merge 69 -R o/r --merge`,
  `gh pr merge 69 --merge --match-head-commit ${SHA}`,
  `gh pr merge 69 -R o/r --merge --match-head-commit ${SHA} --help`,
  `gh pr merge 69 -R o/r --merge --match-head-commit ${SHA} --auto`,
  `gh pr merge 69 -R o/r --merge --match-head-commit ${SHA} --auto=true`,
  `gh pr merge 69 -R o/r --merge --match-head-commit ${SHA} || echo no`,
  `gh pr merge 69 -R o/r --merge --match-head-commit ${SHA} && echo ok || true`,
  `gh pr merge 69 -R o/r --merge --match-head-commit ${SHA} && echo ok; true`,
  `gh pr merge 69 -R o/r --merge --match-head-commit ${SHA} && git pull`,
  `cd /w/other && ${EXACT}`,
  `echo ok # && ${EXACT}`,
  `cat <(true && ${EXACT} )`,
  `${EXACT} # note`,
  'git commit -m "fix; gh pr merge 69 && pull"',
  `gh pr merge https://github.com/o/r/pull/69 -R o/r --merge --match-head-commit ${SHA}`,
  `gh pr merge https://ghe.example.com/o/r/pull/69 --merge --match-head-commit ${SHA}`,
  `gh pr merge 69 -Ro/r --merge --match-head-commit ${SHA}`,
  `gh pr merge 69 -R=o/r --merge --match-head-commit ${SHA}`,
  `gh pr merge 69 -R "o/r" --merge --match-head-commit ${SHA}`,
  `gh pr merge 69 -R o/r --merge --match-head-commit abc123`,
  `gh pr merge 69 -R o/r --merge --merge --match-head-commit ${SHA}`,
  `gh pr merge -R o/r --merge --match-head-commit ${SHA}`,
  `gh pr merge 0069 -R o/r --merge --match-head-commit ${SHA}`,
])
  test(`a command that is not exactly the merge form hides nothing: ${c}`, async ($, on) => {
    expect(await mergeCase($, on, c)).toHaveLength(1)
  })

// ---- Story 2: every non-archived session, marks, Owner chip, Archive ----

test('archived sessions, side chats and stale status files are left out', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [
    { sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'working' },
    { sessionId: 'local_s4', title: 'Archived', cwd: '/w/arch', state: 'idle', isArchived: true },
    { sessionId: 'local_s5', title: 'Side', cwd: '/w/side', state: 'working', sideChat: true },
    { sessionId: 'local_s6', title: 'Stale', cwd: '/w/stale', state: 'idle' },
  ]
  dev(run, clock, 'local_s6')
  await clock.advance(3 * MIN) // the Stale file is now older than 120 s
  for (const id of ['local_s1', 'local_s4', 'local_s5']) dev(run, clock, id)
  await clock.advance(TICK())
  expect(run.listArgs.at(-1)).toEqual({ limit: 100 })
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  expect(await band.find({ type: 'Text', text: /^Lab$/ })).toBeDefined()
  for (const t of [/^Archived$/, /^Side$/, /^Stale$/]) expect(await band.find({ type: 'Text', text: t })).toBeUndefined()
  await band.unmount()
})

test('a working session is always In progress, whatever the judge says', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_w', title: 'Work', cwd: '/w/work', state: 'working' }]
  dev(run, clock, 'local_w', { stage: 'smoke', mark: 'Done' })
  await clock.advance(TICK())
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /1 in progress/ })).toBeDefined()
  await band.press({ key: 'details' })
  expect(await band.find({ type: 'Text', text: /^Done$/ })).toBeUndefined()
  expect(await band.find({ type: 'Text', text: /^In progress$/ })).toBeDefined()
  await band.unmount()
})

test('needs_input stays Needs you', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_ni', title: 'Ask', cwd: '/w/ask', state: 'needs_input' }]
  dev(run, clock, 'local_ni')
  await clock.advance(TICK())
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /1 needs you/ })).toBeDefined()
  await band.press({ key: 'details' })
  expect(await band.find({ type: 'Text', text: /waiting for your answer/ })).toBeDefined()
  await band.unmount()
})

test('the Owner chip is drawn only for the owner stage', async ($, on) => {
  const { run } = await rig($, on)
  run.judge['/w/O'] = { row: 'R34', step: 'check', next: null, done: false, stage: 'owner', needs_owner: true, owner_step: 'Owner check: smoke PROD' }
  await feature($, 'O')
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  await band.press({ key: 'line:feature:O' })
  expect(await band.find({ type: 'Text', text: /^Owner$/ })).toBeDefined()
  await band.unmount()
  await $.tool.call({ tool: FEATURE, action: 'off', name: 'O' })
  run.judge['/w/D'] = { row: 'R33', step: 'closed', next: null, done: true, stage: 'smoke', needs_owner: false }
  await feature($, 'D')
  const band2 = await $.ui.mount({ ...BAND, surface: 'desktop' }) // details stay open from the first mount
  await band2.press({ key: 'line:feature:D' })
  expect(await band2.find({ type: 'Text', text: /^Owner$/ })).toBeUndefined()
  expect(await band2.find({ type: 'Text', text: /^Smoke$/ })).toBeDefined()
  await band2.unmount()
})

test('a Done Feature line is green and has its Archive button, PROD owner step included', async ($, on) => {
  const { run } = await rig($, on)
  run.judge['/w/P'] = { row: 'R34', step: 'signed', next: null, done: true, stage: 'owner', needs_owner: false }
  await feature($, 'P', { session: 'local_p' })
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  expect(await band.find({ key: 'archive:feature:P' })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /^Done$/ })).toBeDefined()
  await band.unmount()
})

test('Archive calls archive_session for that session and the line goes at once', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.session.start({ cwd: '/w/lab', surface: 'terminal', isInteractive: true })
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'working' }]
  dev(run, clock, 'local_s1')
  await clock.advance(TICK())
  run.sent.length = 0
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  await band.press({ key: 'archive:session:local_s1' })
  expect(run.archived).toEqual(['local_s1'])
  expect(await band.find({ type: 'Text', text: /^Lab$/ })).toBeUndefined()
  run.sessions = []
  await clock.advance(TICK())
  expect(run.sent).toHaveLength(0)
  await band.unmount()
})

test('a refused Archive keeps the line and shows the error as a toast', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'idle' }]
  run.archiveError = 'session is open on screen'
  dev(run, clock, 'local_s1')
  await clock.advance(TICK())
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  await band.press({ key: 'archive:session:local_s1' })
  expect(await band.find({ type: 'Text', text: /^Lab$/ })).toBeDefined()
  expect(run.toasts.at(-1)).toMatch(/Lab.*could not archive.*open on screen/)
  run.archiveThrows = true
  await band.press({ key: 'archive:session:local_s1' })
  expect(await band.find({ type: 'Text', text: /^Lab$/ })).toBeDefined()
  expect(run.toasts.at(-1)).toMatch(/Lab.*could not archive.*mcp down/)
  await band.unmount()
})

test('an Owner check is never nudged and never stalled (Feature watch)', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.judge['/w/A'] = { row: 'R34', step: 'check', next: null, done: false, stage: 'owner', needs_owner: true, owner_step: 'Owner check: smoke PROD' }
  await feature($, 'A')
  await idle($)
  await clock.advance(6 * WATCH)
  expect(run.sent).toHaveLength(0)
  expect(run.notified).toBe(0)
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /1 needs you/ })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /stalled/ })).toBeUndefined()
  await band.press({ key: 'details' })
  expect(await band.find({ type: 'Text', text: /smoke PROD/ })).toBeDefined()
  await band.press({ key: 'line:feature:A' })
  expect(await band.find({ type: 'Text', text: /^Owner$/ })).toBeDefined()
  await band.unmount()
})

test('nothing running when no development session exists', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_p', title: 'Probe', cwd: '/w/p', state: 'idle' }]
  await clock.advance(TICK())
  const empty = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await empty.find({ type: 'Text', text: /nothing running/ })).toBeDefined()
  await empty.unmount()
  run.sessions = [{ sessionId: 'local_d', title: 'D', cwd: '/w/d', state: 'idle' }]
  dev(run, clock, 'local_d', { stage: 'smoke', mark: 'Done' })
  await clock.advance(TICK())
  const oneDone = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await oneDone.find({ type: 'Text', text: /nothing running/ })).toBeUndefined()
  await oneDone.unmount()
})

test('Features: a watched Feature\'s Archive archives its ref; the "this session" line has no Archive button', async ($, on) => {
  const { run } = await rig($, on)
  await feature($, 'A', { cwd: '/w/A', session: 'local_abc' })
  await feature($, 'B', { cwd: '/w/B' })
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  expect(await band.find({ key: 'archive:feature:A' })).toBeDefined()
  expect(await band.find({ key: 'archive:feature:B' })).toBeUndefined()
  expect(await band.find({ type: 'Text', text: /^this session$/ })).toBeDefined()
  await band.press({ key: 'archive:feature:A' })
  expect(run.archived).toEqual(['local_abc'])
  expect(await band.find({ type: 'Text', text: /^A$/ })).toBeUndefined()
  await band.unmount()
})

// ---- Story 3: status.json per session, atomic ----

test('status.json: one file per session under the Claude directory, with the sessions it sees plus itself', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [
    { sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'working' },
    { sessionId: 'local_s2', title: 'Hebrew', cwd: '/w/lw', state: 'needs_input' },
    { sessionId: 'local_s3', title: 'Idle one', cwd: '/w/x', state: 'idle' },
  ]
  await clock.advance(TICK())
  const path = '/home/u/.claude/manager-watch/status/local_self.json'
  expect(run.writes.at(-1)?.path).toBe(path)
  const doc = JSON.parse(run.files[path]!)
  expect(doc.version).toBe(1)
  expect(doc.writer).toBe('local_self')
  expect(doc.writtenAt).toBe(clock.now())
  expect(doc.sessions.map((s: any) => s.id)).toEqual(['local_s1', 'local_s2', 'local_s3', 'local_self'])
  for (const s of doc.sessions) {
    for (const k of ['id', 'title', 'folder', 'state', 'stage', 'mark', 'next', 'at']) expect(k in s).toBe(true)
  }
})

test('status.json: only watched sessions carry a stage and judged: true', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [
    { sessionId: 'local_w', title: 'Dev', cwd: '/w/dev', state: 'idle' },
    { sessionId: 'local_u', title: 'Probe', cwd: '/w/probe', state: 'idle' },
  ]
  run.judge['/w/dev'] = { row: 'R12', step: null, next: 'record the review', done: false, stage: 'review', needs_owner: false }
  run.judge['/w/probe'] = { row: 'R40', step: null, next: 'run the gate', done: false, stage: 'gate', needs_owner: false }
  run.judge['/'] = { row: null, step: null, next: null, done: false, stage: null, needs_owner: false } // this session's own judge: no Feature here
  await feature($, 'Dev', { cwd: '/w/dev', session: 'local_w' })
  await clock.advance(2 * TICK())
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  const byId = Object.fromEntries(doc.sessions.map((s: any) => [s.id, s]))
  expect(byId.local_w).toMatchObject({ stage: 'review', judged: true })
  expect(byId.local_w).toMatchObject({ feature: 'Dev', featureCwd: '/w/dev' }) // a Telegram line names the Feature, not the folder
  expect(byId.local_u).toMatchObject({ feature: null, branch: null, featureCwd: null })
  expect(byId.local_u).toMatchObject({ stage: null, next: null, judged: false, mark: 'In progress' })
  expect(byId.local_self.judged).toBe(false) // its own judge found no stage, and no watch
  expect(run.judgeCalls.some(a => a.includes('/w/probe'))).toBe(false)
})

test('a self watch without a session id: this session is judged in status.json even when the app list has it', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.session.start({ cwd: '/w/me', surface: 'terminal', isInteractive: true })
  run.sessions = [{ sessionId: 'local_self', title: 'Me', cwd: '/w/me', state: 'idle' }]
  run.judge['/w/me'] = { row: 'R12', step: null, next: 'record the review', done: false, stage: 'review', needs_owner: false }
  await feature($, 'Me', { cwd: '/w/me' })
  await clock.advance(3 * TICK())
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  expect(doc.sessions.find((s: any) => s.id === 'local_self')).toMatchObject({ stage: 'review', judged: true })
})

test('a session with no registered Feature is not development, whatever its folder judges', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.judge['/'] = { row: 'R34', step: 'check', next: null, done: false, stage: 'owner', needs_owner: true, owner_step: 'Owner check: smoke PROD' }
  await clock.advance(3 * TICK())
  expect(run.selfJudgeCalls).toHaveLength(0)
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  expect(doc.sessions.find((s: any) => s.id === 'local_self')).toMatchObject({ judged: false })
})

test('a session that registered its Feature with a branch judges itself on that branch', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.judge['/'] = { row: 'R34', step: 'check', next: null, done: false, stage: 'owner', needs_owner: true, owner_step: 'Owner check: smoke PROD, then archive this session' }
  await feature($, 'Hebrew', { cwd: '/', session: 'local_self', branch: 'feat/hebrew' })
  await clock.advance(3 * TICK())
  const calls = [...run.selfJudgeCalls, ...run.judgeCalls].filter(a => a[a.indexOf('--cwd') + 1] === '/')
  expect(calls.length).toBeGreaterThan(0)
  expect(calls.every(a => a[a.indexOf('--branch') + 1] === 'feat/hebrew')).toBe(true)
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  expect(doc.sessions.find((s: any) => s.id === 'local_self')).toMatchObject({ stage: 'owner', judged: true, mark: 'Needs you', next: 'Owner check: smoke PROD, then archive this session' })
})

test('status.json is written straight to its final name (no fs.rename on engine 2.1.332)', async ($, on) => {
  const { clock, run } = await rig($, on)
  await clock.advance(TICK())
  expect(run.writes.length).toBeGreaterThan(0)
  expect(run.writes.every(w => w.path === '/home/u/.claude/manager-watch/status/local_self.json')).toBe(true)
})

test('the marks in status.json equal the band\'s', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [
    { sessionId: 'local_a', title: 'A', cwd: '/w/a', state: 'idle' },
    { sessionId: 'local_b', title: 'B', cwd: '/w/b', state: 'idle' },
    { sessionId: 'local_c', title: 'C', cwd: '/w/c', state: 'working' },
  ]
  run.judge['/w/a'] = { row: 'R33', step: 'closed', next: null, done: true, stage: 'smoke', needs_owner: false }
  run.judge['/w/b'] = { row: 'R34', step: 'check', next: null, done: false, stage: 'owner', needs_owner: true, owner_step: 'Owner check: smoke PROD' }
  run.judge['/w/c'] = { row: 'R33', step: 'closed', next: null, done: true, stage: 'smoke', needs_owner: false }
  for (const x of ['a', 'b', 'c']) await feature($, x.toUpperCase(), { cwd: `/w/${x}`, session: `local_${x}` })
  await clock.advance(TICK())
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  const byId = Object.fromEntries(doc.sessions.map((s: any) => [s.id, s]))
  expect(byId.local_a.mark).toBe('Done')
  expect(byId.local_b.mark).toBe('Needs you')
  expect(byId.local_b.next).toBe('Owner check: smoke PROD')
  expect(byId.local_c.mark).toBe('In progress')
})

test('CLAUDE_CONFIG_DIR wins over HOME', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.configDir = '/tmp/custom-claude'
  await clock.advance(TICK())
  expect(run.writes.at(-1)?.path.startsWith('/tmp/custom-claude/manager-watch/status/')).toBe(true)
})

test('a failed session list writes only itself, never the stale list', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'working' }]
  await clock.advance(TICK())
  run.listFails = true
  await clock.advance(TICK())
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  expect(doc.sessions).toHaveLength(1)
  expect(doc.sessions[0].id).toBe('local_self')
})

test('an archived session is gone from the next write', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'idle' }]
  dev(run, clock, 'local_s1')
  await clock.advance(TICK())
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  await band.press({ key: 'archive:session:local_s1' })
  run.sessions = []
  await clock.advance(TICK())
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  expect(doc.sessions.some((s: any) => s.id === 'local_s1')).toBe(false)
  await band.unmount()
})

test('a write that fails does not stop the poll or the band', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.writeFails = true
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'working' }]
  dev(run, clock, 'local_s1')
  await clock.advance(TICK())
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /1 in progress/ })).toBeDefined()
  await band.unmount()
  run.writeFails = false
  await clock.advance(TICK())
  expect(run.files['/home/u/.claude/manager-watch/status/local_self.json']).toBeDefined()
})

test('outside Claude desktop (get_session fails) the file is named by the transcript session id and carries the folder name as title', async ($, on) => {
  const { clock, run } = await rig($, on)
  await $.session.start({ cwd: '/w/my-repo', surface: 'terminal', isInteractive: true })
  run.selfFails = true
  await clock.advance(TICK())
  const path = '/home/u/.claude/manager-watch/status/cli-uuid.json'
  expect(run.writes.at(-1)?.path).toBe(path)
  const doc = JSON.parse(run.files[path]!)
  expect(doc.writer).toBe('cli-uuid')
  expect(doc.sessions[0].title).toBe('my-repo')
})

test('no overlap: a slow write is not started twice', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.writes.length = 0
  run.writeMs = 45_000
  await clock.advance(2 * TICK())
  run.writeMs = 0
  await clock.advance(2 * TICK())
  expect(run.maxInFlight).toBe(1)
  expect(run.writes.length).toBeGreaterThanOrEqual(2)
})

// ---- review fixes (Codex, PR A) ----

test('status.json is written before slow judges finish', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'idle' }]
  run.writes.length = 0
  let release = () => {}
  run.duringJudge = () => new Promise<void>(r => { release = r }) // a judge still running
  await clock.advance(TICK())
  expect(run.writes.length).toBeGreaterThan(0)
  expect(JSON.parse(run.writes.at(-1)!.text).sessions.some((s: any) => s.id === 'local_s1')).toBe(true)
  release()
  await clock.advance(TICK())
})

test('another session is stamped with when it was judged, the writer itself with now', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'idle' }]
  await feature($, 'Lab', { cwd: '/w/lab', session: 'local_s1' })
  await clock.advance(TICK())
  const judgedAt = await clock.now()
  await clock.advance(TICK())
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  const other = doc.sessions.find((s: any) => s.id === 'local_s1')
  const me = doc.sessions.find((s: any) => s.id === 'local_self')
  expect(me.at).toBe(doc.writtenAt)
  expect(other.at).toBe(judgedAt)
})

test('a failed judge keeps the old result and its old time; it is retried after WATCH_EVERY, not every poll', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'idle' }]
  run.judge['/w/lab'] = { row: 'R21', step: null, next: 'merge it', done: false, stage: 'merge', needs_owner: false }
  await feature($, 'Lab', { cwd: '/w/lab', session: 'local_s1' })
  await clock.advance(TICK())
  const judgedAt = await clock.now()
  run.judge['/w/lab'] = 'FAIL'
  await clock.advance(11 * MIN)
  const calls = run.judgeCalls.filter(a => a.includes('/w/lab') && a.includes('dashboard')).length // the session judge, not the Feature watch's
  const doc = JSON.parse(run.files['/home/u/.claude/manager-watch/status/local_self.json']!)
  const other = doc.sessions.find((s: any) => s.id === 'local_s1')
  expect(other.at).toBe(judgedAt)
  expect(other.stage).toBe('merge')
  expect(calls).toBeLessThanOrEqual(3) // first look, one retry after 10 min: not one per 30 s poll
})

test('a poll with no judge due writes status.json once', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'idle' }]
  await clock.advance(2 * TICK())
  run.writes.length = 0
  await clock.advance(TICK())
  expect(run.writes.length).toBe(1)
})

test('a switched-off watch keeps its Feature line and is never listed twice, even when another session judges it', async ($, on) => {
  const { clock, run } = await rig($, on)
  await feature($, 'S', { session: 'local_s1' })
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'working' }]
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'details' })
  await band.press({ key: 'watch:feature:S' }) // the owner's Watch off keeps the Feature on the band
  dev(run, clock, 'local_s1')
  await clock.advance(TICK())
  expect(await band.find({ key: 'line:feature:S' })).toBeDefined()
  expect(await band.find({ key: 'line:session:local_s1' })).toBeUndefined()
  await band.unmount()
})

test('a wrong or oversized status file is skipped', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessions = [{ sessionId: 'local_s1', title: 'Lab', cwd: '/w/lab', state: 'working' }, { sessionId: 'local_s2', title: 'Big', cwd: '/w/big', state: 'working' }]
  run.files['/home/u/.claude/manager-watch/status/local_s1.json'] = '{"writtenAt": 1, "sessions": "nope"}'
  dev(run, clock, 'local_s2', { pad: 'x'.repeat(300_000) })
  await clock.advance(TICK())
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /nothing running/ })).toBeDefined()
  await band.unmount()
})

test('an item owned by another session is never nudged by this session', async ($, on) => {
  const { clock, run, session } = await rig($, on)
  run.sessionId = 'other-session'
  await watchCodex($)
  run.sessionId = 'cli-uuid'
  await clock.advance(10 * MIN)
  expect(run.sent).toHaveLength(0)
  expect(session.appended()).toHaveLength(0)
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /codex/ })).toBeDefined()
  await band.unmount()
})

test('an item or CI watch added by this session still sends its note and ignores foreign items', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessionId = 'other-session'
  await watchCodex($)
  run.sessionId = 'cli-uuid'
  await $.tool.call({ tool: 'mcp__ccd_pr__bind_pr', pr: 1 })
  run.ghRows = [{ name: 'checks', status: 'COMPLETED', conclusion: 'SUCCESS' }]
  await clock.advance(6 * MIN)
  expect(run.sent).toHaveLength(1)
  expect(run.sent[0]).toMatch(/CI finished: all green/)
  expect(run.sent[0]).not.toMatch(/codex|no new output/)
})

test('a Feature owned by another session gets no judge nudge from this session', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.sessionId = 'other-session'
  await feature($, 'Other')
  run.sessionId = 'cli-uuid'
  run.sent.length = 0
  run.judgeCalls.length = 0
  await idle($)
  await clock.advance(2 * WATCH)
  expect(run.sent).toHaveLength(0)
  expect(run.judgeCalls).toHaveLength(0)
})

// issue 168: a PR the session did not create
const PENDING = [{ name: 'checks', status: 'IN_PROGRESS', conclusion: '' }]
const DONE = [{ name: 'checks', status: 'COMPLETED', conclusion: 'SUCCESS' }]
const waiting = async ($: any, on: any) => {
  const r = await rig($, on)
  r.run.origins['/w/A'] = r.run.origins['/'] = 'git@github.com:o/r.git' // the session's own folder is '/'
  r.run.judge['*'] = { row: 'R40', step: 'ci', next: 'wait', done: false, stage: 'pr', needs_owner: true } // the judge says nothing: only the fallback can wake
  r.run.ghHead = 'h1'
  r.run.ghRows = PENDING
  return r
}

test('feature_watch on registers the CI watch for its branch PR', async ($, on) => {
  const { clock, run } = await waiting($, on)
  await feature($, 'A', { branch: 'b' })
  run.ghRows = DONE
  await clock.advance(MIN)
  expect(run.sent.join('\n')).toMatch(/CI finished: all green/)
})

test('feature_watch off drops the CI watch for its branch PR when no other Feature shares it', async ($, on) => {
  const { clock, run } = await waiting($, on)
  await feature($, 'A', { branch: 'b' })
  await $.tool.call({ tool: FEATURE, action: 'off', name: 'A' })
  run.ghRows = DONE
  run.sent.length = 0
  await clock.advance(MIN)
  expect(run.sent.join('\n')).not.toMatch(/CI finished/)
})

test('a git push registers the CI watch for the open PR of the branch', async ($, on) => {
  const { clock, run } = await waiting($, on)
  await $.tool.call({ tool: 'Bash', command: 'git push origin b' })
  run.ghRows = DONE
  await clock.advance(MIN)
  expect(run.sent.join('\n')).toMatch(/CI finished: all green/)
})

test('an idle manager is woken at 20 min with no ping, 3 times per head, then the owner is told', async ($, on) => {
  const { clock, run } = await waiting($, on)
  await feature($, 'A', { branch: 'b' })
  await idle($)
  run.sent.length = 0
  await clock.advance(10 * MIN)
  expect(run.sent.filter(x => /no CI ping/.test(x))).toHaveLength(0)
  await clock.advance(10 * MIN)
  expect(run.sent.filter(x => /no CI ping/.test(x))).toHaveLength(1)
  expect(run.sent.join('\n')).toMatch(/gh pr view https:\/\/github.com\/o\/r\/pull\/7 --json statusCheckRollup/)
  await clock.advance(60 * MIN)
  expect(run.sent.filter(x => /no CI ping/.test(x))).toHaveLength(3)
  expect(run.notified).toBeGreaterThanOrEqual(1) // the CI item's own stuck cap may also notify
})

test('no CI wake once CI finished', async ($, on) => {
  const { clock, run } = await waiting($, on)
  await feature($, 'A', { branch: 'b' })
  await idle($)
  run.ghRows = DONE
  run.sent.length = 0
  await clock.advance(30 * MIN)
  expect(run.sent.filter(x => /no CI ping/.test(x))).toHaveLength(0)
})

// issue 178: the checkout comes from the dev-skills config through $.env and $.fs (a module may not import node:fs or read process.env)
const judgePath = (run: any) => run.judgeCalls[0][1]
const CFG = '/home/u/.config/dev-skills/config.json'

test('the judge runs from live_checkout in the dev-skills config', async ($, on) => {
  const { run } = await rig($, on)
  run.files[CFG] = JSON.stringify({ live_checkout: '~/live' })
  await feature($, 'A')
  expect(judgePath(run)).toBe('/home/u/live/hooks/sdlc-judge.py')
})

test('no config: the install prefix', async ($, on) => {
  const { run } = await rig($, on)
  run.files[CFG] = 'not json'
  await feature($, 'A')
  expect(judgePath(run)).toBe('/home/u/.local/share/dev-skills/current/hooks/sdlc-judge.py')
})

test('the test override needs DEV_SKILLS_TEST_MODE and a path under the temp dir without ..; an unreadable override falls back to the real config', async ($, on) => {
  const { run } = await rig($, on)
  run.files[CFG] = JSON.stringify({ live_checkout: '/real' })
  run.files['/tmp/o.json'] = JSON.stringify({ live_checkout: '/override' })
  run.env = { DEV_SKILLS_CONFIG: '/tmp/o.json', DEV_SKILLS_TEST_MODE: '1', TMPDIR: '/tmp//' }
  await feature($, 'A')
  expect(judgePath(run)).toBe('/override/hooks/sdlc-judge.py')
})

for (const vars of [{ DEV_SKILLS_CONFIG: '/etc/o.json', DEV_SKILLS_TEST_MODE: '1' }, { DEV_SKILLS_CONFIG: '/tmp/../etc/o.json', DEV_SKILLS_TEST_MODE: '1' }, { DEV_SKILLS_CONFIG: '/tmp/o.json' }, { DEV_SKILLS_CONFIG: '/tmp/missing.json', DEV_SKILLS_TEST_MODE: '1' }]) {
  test(`an override that is outside the temp dir, has .., lacks test mode or is unreadable is ignored: ${JSON.stringify(vars)}`, async ($, on) => {
    const { run } = await rig($, on)
    run.files[CFG] = JSON.stringify({ live_checkout: '/real' })
    run.files['/tmp/o.json'] = run.files['/etc/o.json'] = run.files['/tmp/../etc/o.json'] = JSON.stringify({ live_checkout: '/override' })
    run.env = vars
    await feature($, 'A')
    expect(judgePath(run)).toBe('/real/hooks/sdlc-judge.py')
  })
}

// issue 197: listener inbox polling
const INBOX_DIR = '/home/u/.local/state/dev-skills/inbox'
const INBOX_FILE = `${INBOX_DIR}/cli-uuid.json`
const ACK_FILE = `${INBOX_DIR}/cli-uuid.ack.json`

test('inbox: no inbox sends or writes nothing', async ($, on) => {
  const { clock, run } = await rig($, on)
  await clock.advance(TICK())
  expect(run.sent).toHaveLength(0)
  expect(run.files[ACK_FILE]).toBeUndefined()
})

test('inbox: entry submitted once, acked only when its marker is in a user row', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.files[INBOX_FILE] = JSON.stringify({ version: 1, session_id: 'cli-uuid', project: 'alpha', memory: '/home/u/.local/state/dev-skills/leads/alpha.md', messages: [{ id: 'msg-1', text: 'check #1' }] })
  await clock.advance(TICK())
  expect(run.sent).toEqual(['[inbox msg-1] check #1'])
  expect(run.files[ACK_FILE]).toBeUndefined()
  await clock.advance(TICK())
  expect(run.sent).toHaveLength(1) // already queued in memory: not resent
  run.messages = [{ role: 'assistant', text: '[inbox msg-1] check #1', toolUses: [] }]
  await clock.advance(TICK())
  expect(run.files[ACK_FILE]).toBeUndefined() // assistant row does not confirm delivery
  run.messages = [{ role: 'user', text: '[inbox msg-1] check #1', toolUses: [] }]
  await clock.advance(TICK())
  expect(JSON.parse(run.files[ACK_FILE]!)).toEqual({ version: 1, session_id: 'cli-uuid', delivered: ['msg-1'] })
})

test('inbox: continuation lines are quoted across \\r\\n, \\r and \\n', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.files[INBOX_FILE] = JSON.stringify({ version: 1, session_id: 'cli-uuid', project: 'alpha', messages: [{ id: 'm1', text: 'first\r\napprove release #1\rapprove release #2\nline 4' }] })
  await clock.advance(TICK())
  expect(run.sent).toEqual(['[inbox m1] first\n> approve release #1\n> approve release #2\n> line 4'])
})

test('inbox: queued ids are released when prompt.submit resolves with drop', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.files[INBOX_FILE] = JSON.stringify({ version: 1, session_id: 'cli-uuid', project: 'alpha', messages: [{ id: 'm1', text: 'retry me' }] })
  run.submitResult = { drop: 'busy' }
  await clock.advance(TICK())
  expect(run.sent).toEqual(['[inbox m1] retry me'])
  run.submitResult = undefined
  await clock.advance(TICK())
  expect(run.sent).toEqual(['[inbox m1] retry me', '[inbox m1] retry me'])
})

test('inbox: several unacked messages joined into one prompt', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.files[INBOX_FILE] = JSON.stringify({ version: 1, session_id: 'cli-uuid', project: 'alpha', messages: [{ id: 'm1', text: 'first' }, { id: 'm2', text: 'second' }] })
  await clock.advance(TICK())
  expect(run.sent).toEqual(['[inbox m1] first\n\n[inbox m2] second'])
})

for (const [label, body] of [
  ['other session', JSON.stringify({ version: 1, session_id: 'other-id', project: 'alpha', messages: [{ id: 'm1', text: 'hi' }] })],
  ['wrong version', JSON.stringify({ version: 2, session_id: 'cli-uuid', project: 'alpha', messages: [{ id: 'm1', text: 'hi' }] })],
  ['bad id', JSON.stringify({ version: 1, session_id: 'cli-uuid', project: 'alpha', messages: [{ id: 'bad/id', text: 'hi' }] })],
  ['broken json', '{nope'],
  ['half-written json', '{"version":1,"session_id":"cli-uuid","messages":[{"id":"m1"'],
]) {
  test(`inbox: ignores ${label}`, async ($, on) => {
    const { clock, run } = await rig($, on)
    run.files[INBOX_FILE] = body
    await clock.advance(TICK())
    expect(run.sent).toHaveLength(0)
    expect(run.files[ACK_FILE]).toBeUndefined()
  })
}

test('inbox: after a restart delivered ones are not resent and undelivered ones are', async ($, on) => {
  const { clock, run } = await rig($, on)
  run.files[INBOX_FILE] = JSON.stringify({ version: 1, session_id: 'cli-uuid', project: 'alpha', messages: [{ id: 'done-1', text: 'old' }, { id: 'todo-2', text: 'new' }] })
  run.files[ACK_FILE] = JSON.stringify({ version: 1, session_id: 'cli-uuid', delivered: ['done-1'] })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.advance(TICK())
  expect(run.sent).toEqual(['[inbox todo-2] new'])
})
