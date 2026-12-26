import { atom, read, update } from 'claude-code'
import type { Register, Timer, EngineInterface } from 'claude-code'

import type { Feature, Health, Item, Kind, Sess } from '../types'

const TICK = 30_000
const STALL = 5 * 60_000
const STUCK = 25 * 60_000
// A sub-session is judged by progress, not by elapsed time: it is stuck only after this long with no new transcript activity while it works.
const SESSION_QUIET = 15 * 60_000
const CI_EVERY = 30_000 // one gh call per tick: the band must not say "running" minutes after CI ended
const CAP = 3
const WATCH_EVERY = 10 * 60_000
const LIST_LIMIT = 100
const STATUS_DIR = 'manager-watch/status'
const STATUS_MAX_AGE = 120_000 // like the service: an older file is a session that stopped writing
const joinPath = (...p: string[]) => p.join('/').replace(/\/+/g, '/')
// The dev-skills checkout the judge runs from. A module may not import node:fs, node:os or read process.env, so the config comes through $.env and $.fs.
// Resolved once; a missing or unreadable config means the install prefix.
let checkoutOnce: Promise<string> | undefined
const checkout = ($: EngineInterface) => (checkoutOnce ??= resolveCheckout($))
// $.env.get takes a literal name, so each call site spells its own; a failed read is "unset"
const safeEnv = async (get: () => Promise<string | undefined>) => {
  try {
    return (await get()) || undefined
  } catch {
    return undefined
  }
}
async function homeEnv($: EngineInterface) {
  const home = (await safeEnv(() => $.env.get('HOME'))) ?? (await safeEnv(() => $.env.get('USERPROFILE'))) ?? ''
  const expandHome = (p: string) => (p === '~' ? home : p.startsWith('~/') ? `${home}/${p.slice(2)}` : p)

  return { safe: safeEnv, home, expandHome }
}
async function resolveCheckout($: EngineInterface): Promise<string> {
  const { safe, home, expandHome } = await homeEnv($)
  const fallback = expandHome('~/.local/share/dev-skills/current')
  // test-only override, like hooks/dsconfig.py: only with DEV_SKILLS_TEST_MODE=1 and a path under the temp dir (no ".."; a symlink cannot be seen from here).
  // An override that cannot be read means "no override", not "no config".
  const tmp = ((await safe(() => $.env.get('TMPDIR'))) ?? '/tmp').replace(/\/+$/, '')
  const test = (await safe(() => $.env.get('DEV_SKILLS_TEST_MODE'))) === '1' ? expandHome((await safe(() => $.env.get('DEV_SKILLS_CONFIG'))) ?? '') : ''
  const xdg = await safe(() => $.env.get('XDG_CONFIG_HOME'))
  const paths = [...(tmp && test.startsWith(`${tmp}/`) && !test.split('/').includes('..') ? [test] : []), joinPath(xdg ? expandHome(xdg) : `${home}/.config`, 'dev-skills', 'config.json')]
  for (const cfg of paths) {
    try {
      const data = JSON.parse(await $.fs.read(cfg)) as { live_checkout?: unknown }

      return typeof data?.live_checkout === 'string' && data.live_checkout ? expandHome(data.live_checkout) : fallback // the first readable config decides
    } catch {
      // missing or unreadable: the next one, then the default
    }
  }

  return fallback
}
// The judge lives in the dev-skills checkout the Stop hook runs from (hooks/README.md, "Wiring the manager judge").
const FEATURE_TOOL = 'mcp__manager-watch__feature_watch'
const ask = async ($: EngineInterface) =>
  `manager-watch: before asking the owner, read ${joinPath(await checkout($), 'reference', 'decision-rights.md')} ` +
  'and decide anything not on the owner\'s list yourself. ' +
  'If this question is on that list, call AskUserQuestion again.'

// The app refuses start_session on a turn a plugin notice began: said once where the next step is usually "start the next session".
const NO_START = ' A notice cannot start a session (the app refuses it): to start the next one, ask the owner to send any message first.'
const items = atom({ plugin: 'manager-watch', key: 'items' } as const, [], {
  shape: 'items-3',
})
const features = atom({ plugin: 'manager-watch', key: 'features' } as const, [], {
  shape: 'features-2',
})
const isDetails = atom({ plugin: 'manager-watch', key: 'isDetails' } as const, false)
// The Features whose line the owner opened to show its step and stage chips.
const opened = atom({ plugin: 'manager-watch', key: 'opened' } as const, [] as string[])
const now = atom({ plugin: 'manager-watch', key: 'now' } as const, 0)
// Every working or waiting session the app lists: the dashboard shows them whether or not a Feature is watched.
const sessions = atom({ plugin: 'manager-watch', key: 'sessions' } as const, [] as Sess[])

type Args = {
  command?: string
  run_in_background?: boolean
  url?: string
}
type Rec = Record<string, unknown>
type Eng = EngineInterface

let timer: Timer | null = null
let isBusy = false
let lastActive = 0
let isTicking = false
let isReminded = false
// The last failed delegate call per provider: a retry soon after carries its time and reason.
const failed = new Map<Kind, { endedAt: number; tries: number; totalMs: number; why: string }>()
const RETRY_WINDOW = 10 * 60_000
const why = (text = '') => /"reason":\s*"([^"]+)"/.exec(text)?.[1] ?? ((text.split('\n')[0] ?? '').slice(0, 40) || 'error')
let watchTimer: Timer | null = null
let isWatching = false
let sessionCwd = ''
let sessTimer: Timer | null = null
let isPolling = false
let isInboxPolling = false
const INBOX_ID_RE = /^[A-Za-z0-9-]{1,64}$/
const inboxQueued = new Set<string>()
const judging = new Set<string>() // one judge run per session at a time
// PRs this session merged itself (a successful `gh pr merge`), as "owner/repo#N": its own merges need no note.
// The repo comes from -R only; a child whose origin cannot be told is unknown: the note is sent.
const ownMerged = new Set<string>()
const repoOfUrl = (u: string) => /github\.com[:/]([^/\s]+\/[^/\s]+?)(?:\.git)?(?:\/|$)/i.exec(u)?.[1]?.toLowerCase()
async function originRepo($: Eng, cwd: string) {
  try {
    const r = await $.process.run(['git', '-C', cwd, 'remote', 'get-url', 'origin'])

    return r.exitCode === 0 ? repoOfUrl(r.stdout.trim()) : undefined
  } catch {
    return undefined
  }
}
// Only this exact shape counts as an own merge: `gh pr merge <N> -R <owner>/<repo> --merge --match-head-commit <40 hex>`, the three
// flags in any order, nothing before or after. Anything else is unknown and the note is still sent.
const SHA = /^[0-9a-f]{40}$/
const REPO = /^[\w.-]+\/[\w.-]+$/
function mergedPr(cmd: string): string | undefined {
  const t = cmd.trim().split(/ +/)
  if (t.length !== 9 || t[0] !== 'gh' || t[1] !== 'pr' || t[2] !== 'merge' || !/^[1-9]\d{0,8}$/.test(t[3])) return undefined
  let repo: string | undefined
  let isMerge = false
  let isSha = false
  for (let i = 4; i < 9; i++) {
    if (t[i] === '-R' && !repo && REPO.test(t[i + 1] ?? '')) repo = t[++i].toLowerCase()
    else if (t[i] === '--merge' && !isMerge) isMerge = true
    else if (t[i] === '--match-head-commit' && !isSha && SHA.test(t[i + 1] ?? '')) (isSha = true), i++
    else return undefined
  }

  return repo && isMerge && isSha ? `${repo}#${t[3]}` : undefined
}
// What each listed session was at the last poll; the first poll only learns, it never reports.
const lastSeen = new Map<string, { isLive: boolean; prState?: string; title: string; cwd: string }>()
// Sub-sessions that stopped running (the manager was told) and that the manager has not touched since: id to when it went idle.
const idleSessions = new Map<string, number>()
let reviewing: Promise<void> = Promise.resolve()
const STALE_BUSY = 10 * 60_000
let regGen = 0 // bumped before and after each registration is stored: a judgment that overlaps one is dropped and redone at the next poll
let own: { id: string; title: string; cwd?: string; state?: string; judgedAt?: number; triedAt?: number; stage?: string; row?: string; next?: string; isDone?: boolean; needsOwner?: boolean; ownerStep?: string } | null = null
let isWriting = false
let isSelfWarm = false

const mins = (ms: number) => `${Math.floor(ms / 60_000)}m`
const PR_URL = /https:\/\/[^\s"\\]+\/pull\/\d+/

const delegateKind = (tool: string): Kind | undefined => {
  const m = /^mcp__ai-delegator__delegate_(codex|agy|claude)$/.exec(tool)

  return m ? ((m[1] === 'agy' ? 'gemini' : m[1]) as Kind) : undefined
}


function fresh(p: Partial<Item> & Pick<Item, 'id' | 'kind' | 'label'>, t: number): Item {
  return {
  startedAt: t,
  size: 0,
  lastGrowthAt: t,
  lastLine: '',
  nudges: 0,
  stallNudgedAt: 0,
  isStuckNudged: false,
  isOwnerTold: false,
  polledAt: t,
    misses: 0,
  ...p,
  }
}

async function send($: Eng, text: string) {
  // A turn that ended without turn.complete would hold isBusy for ever: past
  // 10 min with no tool call, the prompt queues instead of waiting for a row to be read.
  if (isBusy && (await $.clock.now()) - lastActive < 10 * 60_000) {
    await $.session.append({
      message: { type: 'user', content: [{ type: 'text', text }] },
    })
  } else {
    await $.prompt.submit({ text })
  }
}

async function sleepIfEmpty($: Eng) {
  if ((await read($, items)).length === 0 && timer) {
    timer.cancel()
    timer = null
  }
}

async function me($: Eng): Promise<string> {
  try {
    return (await $.session.id()) ?? ''
  } catch {
    return ''
  }
}

async function add($: Eng, p: Partial<Item> & Pick<Item, 'id' | 'kind' | 'label'>) {
  const t = await $.clock.now()
  const owner = await me($)
  await update($, now, () => t)
  await update($, items, l =>
    l.some(i => i.id === p.id) ? l : [...l, fresh({ ...p, owner }, t)],
  )
  if (!timer) timer = $.clock.every(TICK, () => void tick($))
}

async function drop($: Eng, pred: (i: Item) => boolean) {
  await update($, items, l => l.filter(i => !pred(i)))
  await sleepIfEmpty($)
}

async function tail($: Eng, path: string, size: number) {
  const length = Math.min(size, 2000)
  const text = await $.fs.read(path, { as: 'text', offset: size - length, length })
  const lines = text.split('\n').map(s => s.trim()).filter(Boolean)

  return (lines[lines.length - 1] ?? '').slice(0, 200)
}

type Verdict = { note?: string; isGone?: boolean; isIdle?: boolean; activeAt?: number; isGreen?: boolean; head?: string }

// A check that cannot tell counts as a miss; MISSES misses in a row end the watch.
const MISSES = 5

async function checkSession($: Eng, i: Item, t: number): Promise<Verdict | undefined> {
  try {
    const r = await $.mcp.call('ccd_session_mgmt', 'get_session', { session_id: i.ref ?? i.id })
    const text = (r.content as { type: string; text?: string }[] | undefined)?.find(c => c.type === 'text')?.text
    const s = JSON.parse(text ?? '') as { isRunning?: boolean; isArchived?: boolean; state?: string; lastActivityAt?: string | number }
    // A session still starting reads not running: give it a minute before believing it.
    if ((s.isRunning === false || s.isArchived) && t - i.startedAt > 60_000) {
      return { note: `session ${i.label} ended`, isIdle: !s.isArchived }
    }

    // Waiting on the user (an open question) is not quiet: no warning, and the quiet clock starts when it is answered.
    if (s.state === 'needs_input') return { activeAt: t }

    // No activity time (an older app): cannot judge progress, so never call it quiet.
    const la = s.lastActivityAt as string | number | undefined
    const at = typeof la === 'number' ? la : Date.parse(la ?? '')

    return { activeAt: Number.isNaN(at) ? t : at }
  } catch {
    return undefined
  }
}

async function checkCi($: Eng, i: Pick<Item, 'ref'>): Promise<Verdict | undefined> {
  try {
    // gh pr checks has no --json on older gh; the rollup works on every version
    const r = await $.process.run(['gh', 'pr', 'view', i.ref ?? '', '--json', 'statusCheckRollup,headRefOid'])
    type Row = { name?: string; context?: string; conclusion?: string; state?: string; status?: string }
    const pr = JSON.parse(r.stdout) as { statusCheckRollup?: Row[]; headRefOid?: string }
    const rows = (pr.statusCheckRollup ?? []).map(x => ({
      name: x.name ?? x.context ?? '?',
      // a CheckRun has conclusion (empty while running), a legacy status has state
      v: x.conclusion || (x.status && x.status !== 'COMPLETED' ? 'PENDING' : x.state) || 'PENDING',
    }))
    if (rows.length === 0) return undefined
    if (rows.some(x => ['PENDING', 'EXPECTED', 'QUEUED', 'IN_PROGRESS'].includes(x.v))) return { head: pr.headRefOid }
    const bad = rows.filter(x => !['SUCCESS', 'SKIPPED', 'NEUTRAL'].includes(x.v)).map(x => x.name)

    return bad.length ? { note: `CI finished: ${bad.length} failing (${bad.join(', ')})` } : { note: 'CI finished: all green', isGreen: true }
  } catch {
    return undefined
  }
}

async function checkFile($: Eng, i: Item): Promise<Verdict | undefined> {
  try {
    if (!(await $.fs.exists(i.outPath ?? ''))) return {}
    // fuser: exit 1 with nothing on stderr is its "no process" answer. Any
    // other failure (no fuser, no permission) says nothing about the run.
    const r = await $.process.run(['fuser', i.outPath ?? ''])
    if (r.exitCode === 0) return {}

    return r.exitCode === 1 && r.stderr.trim() === '' ? { note: `${i.label} finished` } : undefined
  } catch {
    return undefined
  }
}

async function verdict($: Eng, i: Item, t: number): Promise<Verdict | undefined> {
  if (i.isBlocking) return {}
  if (i.kind === 'agent') {
    const a = (await $.agent.list()).find(x => x.id === i.ref)

    return !a || ['completed', 'failed', 'killed'].includes(a.status)
      ? { note: `subagent ${i.label} ended (${a?.status ?? 'gone'})` }
      : {}
  }
  if (i.kind === 'session') return checkSession($, i, t)
  if (i.kind === 'ci') return t - i.polledAt < CI_EVERY ? {} : checkCi($, i)

  return i.outPath ? checkFile($, i) : {}
}

async function tick($: Eng) {
  // A slow check must not meet the next tick: both would nudge for the same item.
  if (isTicking) return
  isTicking = true
  try {
    await tickOnce($)
  } finally {
    isTicking = false
  }
}

async function tickOnce($: Eng) {
  const t = await $.clock.now()
  const owner = await me($)
  await update($, now, () => t)
  const out: string[] = []
  const patch = new Map<string, Item>()
  const gone = new Set<string>()
  for (const it of (await read($, items)).filter(x => x.owner === owner)) {
    const i = { ...it }
    if (i.outPath) {
      try {
        const { size } = await $.fs.stat(i.outPath)
        if (size > i.size) {
          i.size = size
          i.lastGrowthAt = t
          i.lastLine = await tail($, i.outPath, size)
        }
      } catch {
        // the file does not exist yet
      }
    }
    const v = await verdict($, i, t)
    if (i.kind === 'session' && v?.activeAt !== undefined) {
      if (v.activeAt > i.lastGrowthAt) {
        // It moved again: a quiet spell that was nudged (a long build) must not use up the cap of a later real hang.
        i.nudges = 0
        i.isOwnerTold = false
      }
      i.lastGrowthAt = Math.max(i.lastGrowthAt, v.activeAt)
    }
    if (i.kind === 'ci' && t - i.polledAt >= CI_EVERY) i.polledAt = t
    if (i.kind === 'ci' && v?.head) {
      // a new push is a new run: its own clock and its own nudge count (the first sighting only records the head)
      if (i.head && v.head !== i.head) {
        i.startedAt = t
        i.nudges = 0
        i.stallNudgedAt = 0
        i.isOwnerTold = false
      }
      i.head = v.head
    }
    if (v?.note) {
      if (i.kind === 'session' && v.isIdle) idleSessions.set(i.ref ?? i.id, t)
      out.push(`${v.note}. ${i.kind !== 'ci' ? 'Verify it: read the diff, rerun the checks yourself.' : v.isGreen ? 'Take the next gate step on that head.' : 'Read the failing logs, not the summary.'}`)
      gone.add(i.id)
      continue
    }
    // A CI item is only asked every CI_EVERY: the ticks between say nothing.
    if (i.kind !== 'ci' || t - it.polledAt >= CI_EVERY) {
      i.misses = v === undefined ? i.misses + 1 : 0
      // CI is asked 4x as often as before (30 s, was 2 min): it gets 4x the misses, so a short GitHub outage still does not end the watch
      if (i.misses >= (i.kind === 'ci' ? MISSES * 4 : MISSES)) {
        out.push(`${i.label}: could not be checked ${MISSES} times in a row, so it is no longer watched. Check it by hand.`)
        gone.add(i.id)
        continue
      }
    }
    let due: string | undefined
    const isSession = i.kind === 'session'
    if (!isSession && t - i.startedAt >= STUCK && t - i.stallNudgedAt >= STALL) {
      due = `${i.label} has run ${mins(t - i.startedAt)}: treat it as stuck. Stop it (TaskStop), then re-delegate a smaller task.`
    } else if (isSession && t - i.lastGrowthAt >= SESSION_QUIET && t - i.stallNudgedAt >= STALL) {
      due = `${i.label} has shown no activity for ${mins(t - i.lastGrowthAt)} while it works: open it and look. If it is stuck, stop it and restart with a smaller task.`
    } else if (i.outPath && t - i.lastGrowthAt >= STALL && t - i.stallNudgedAt >= STALL) {
      due = `${i.label} wrote no new output for ${mins(t - i.lastGrowthAt)}: check it (output ${i.outPath}).`
    }
    if (due && !i.isBlocking) {
      if (i.nudges >= CAP) {
        if (!i.isOwnerTold) {
          i.isOwnerTold = true
          void $.ui.notify(`manager-watch: ${i.label} still needs a look; the manager was nudged ${CAP} times.`)
          $.ui.toast(`${i.label}: nudge cap reached, owner please check`)
        }
      } else {
        i.nudges += 1
        i.stallNudgedAt = t
        out.push(due)
      }
    }
    patch.set(i.id, i)
  }
  // By id against the list as it is now: an item added or dropped meanwhile stays so.
  await update($, items, cur => cur.filter(x => !gone.has(x.id)).map(x => patch.get(x.id) ?? x))
  await sleepIfEmpty($)
  if (out.length) await send($, `manager-watch:\n- ${out.join('\n- ')}${out.some(o => o.startsWith('session ')) ? `\n${NO_START.trim()}` : ''}`)
}


// ---- Feature watchdog: the manager switches it on at the start of a Feature and off at its end ----

type Decision = {
  row: string | null
  step: string | null
  next: string | null
  done: boolean
  stage: string | null
  needs_owner: boolean
  owner_step?: string | null
  head?: string | null
}

const keyOf = (d: Decision) => `${d.row}.${d.step ?? ''}@${d.head ?? ''}` // a new commit is progress: the count starts again

// The judge's own check (sdlc-judge.py --check) says what is left; the table decides, this code never does.
async function judge($: Eng, f: Pick<Feature, 'cwd' | 'ref' | 'branch'>, isOther = false): Promise<Decision | undefined> {
  try {
    const transcriptPath = isOther ? '' : (await $.session.info()).transcriptPath
    const t = await $.clock.now()
    const since = f.ref ? idleSessions.get(f.ref) : undefined // this Feature's sub-session only; an archived one is gone, not idle
    const idle = since === undefined ? 0 : Math.floor((t - since) / 60_000)
    const argv = ['python3', joinPath(await checkout($), 'hooks', 'sdlc-judge.py'), '--check', '--cwd', f.cwd, '--session', isOther ? 'dashboard' : transcriptPath.split('/').pop()?.replace(/\.jsonl$/, '') || 'watch', '--facts', JSON.stringify({ subsession_idle_min: idle })]
    if (transcriptPath) argv.push('--transcript', transcriptPath)
    if (f.branch) argv.push('--branch', f.branch)
    const r = await $.process.run(argv)
    if (r.exitCode !== 0) return undefined
    const d = JSON.parse(r.stdout) as Decision & { error?: string }

    return d.error ? undefined : d
  } catch {
    return undefined
  }
}

const patchFeature = (f: Feature, p: Partial<Feature>) => (l: Feature[]) => l.map(x => (x.id === f.id ? { ...x, ...p } : x))

// One look at a Feature. A row that fires while the session is idle (no turn, no running job) is a nudge, at most CAP per row;
// the owner is told instead after that. `force` is the console's Nudge now: busy or not, past the cap. `isLook` only reads.
function review($: Eng, id: string, force = false, isLook = false) {
  // One look at a time: the tick and a press of Nudge now must not both count the same nudge.
  const run = reviewing.then(() => reviewOnce($, id, force, isLook))
  reviewing = run.catch(() => undefined)

  return run
}

async function reviewOnce($: Eng, id: string, force: boolean, isLook: boolean) {
  const owner = await me($)
  const f0 = (await read($, features)).find(x => x.id === id)
  if (!f0 || !f0.isOn || f0.owner !== owner) return
  const d = await judge($, f0)
  const f = (await read($, features)).find(x => x.id === id) // as it is after the (slow) judge: gone if switched off meanwhile
  if (!f || !f.isOn || f.owner !== owner) return
  const checkedAt = await $.clock.now()
  if (!d) {
    await update($, features, patchFeature(f, { checkedAt }))

    return
  }
  const stage = d.stage ?? f.stage
  if (d.done) {
    await update($, features, patchFeature(f, { checkedAt, stage, isOn: false, health: 'done', next: undefined, row: d.row ? `${d.row}.${d.step}` : f.row }))
    $.ui.toast(`${f.name}: nothing left, watch off`)
    await stopWatchIfNone($)

    return
  }
  const row = d.row ? `${d.row}${d.step ? `.${d.step}` : ''}` : undefined
  if (d.needs_owner || !d.next) {
    await update($, features, patchFeature(f, { checkedAt, stage, row, next: d.needs_owner ? (d.owner_step ?? 'waiting for the owner') : undefined, health: d.needs_owner ? 'needs-owner' : 'moving' }))

    return
  }
  // A turn that never completed does not keep the manager busy for ever (same bound as send()).
  const isIdle = await idleNow($, owner, checkedAt)
  const key = keyOf(d)
  const nudges = key === f.key ? f.nudges : 0
  if ((!isIdle || isLook) && !force) {
    // Busy again does not clear the owner's flag while the same row is still stuck after the cap.
    const isCapped = key === f.key && f.nudges >= CAP && f.health === 'needs-owner'
    // A different row (or a new commit) starts its own count: the old cap and owner flag must not carry over.
    const reset = key === f.key ? {} : { key, nudges: 0, isOwnerTold: false }
    await update($, features, patchFeature(f, { checkedAt, stage, row, ...reset, next: isCapped ? f.next : d.next, health: isCapped ? 'needs-owner' : 'moving' }))
    // v1.0.9: a step that changed is told now (a reminder row during a turn; a manager that is idle waiting on a job is not woken), not after the manager idles. It is no nudge: the idle count is untouched.
    if (key !== f.key && !isLook && !force && isBusy) await send($, `manager-watch (next step, Feature ${f.name}, table row ${row}): ${d.next}`)

    return
  }
  if (nudges >= CAP && !force) {
    if (!f.isOwnerTold) void $.ui.notify(`manager-watch: ${f.name} is still stuck on ${row}; the manager was nudged ${CAP} times.`)
    await update($, features, patchFeature(f, { checkedAt, stage, row, key, nudges, next: `nudged ${CAP} times, still: ${d.next}`, health: 'needs-owner', isOwnerTold: true }))

    return
  }
  // Nudge now past the cap sends again but never counts above it.
  const n = Math.min(nudges + 1, CAP)
  await update($, features, patchFeature(f, { checkedAt, stage, row, key, nudges: n, next: d.next, health: 'stalled', isOwnerTold: nudges >= CAP && f.isOwnerTold }))
  await send($, `manager-watch (Feature ${f.name}, ${nudges >= CAP ? `asked by the owner after ${CAP} nudges` : `nudge ${n} of ${CAP}`}, table row ${row}): ${d.next}`)
}

const idleNow = async ($: Eng, owner: string, t: number) => !(isBusy && t - lastActive < STALE_BUSY) && !(await read($, items)).some(i => i.owner === owner && i.kind !== 'ci')

// Issue 168: a PR this session did not create (it pushed to it, or watches its branch) still needs its CI ping.
// The PR's URL; null: no open PR; undefined: could not tell (a failed call must not look like "no PR").
async function openPr($: Eng, cwd: string, branch?: string): Promise<string | null | undefined> {
  try {
    const repo = await originRepo($, cwd)
    const b = branch || (await $.process.run(['git', '-C', cwd, 'branch', '--show-current'])).stdout.trim()
    if (!repo || !b) return null
    if (!/^[\w./][\w./-]*$/.test(b)) return null // a name led by "-" would reach gh as a flag
    const r = await $.process.run(['gh', 'pr', 'view', b, '-R', repo, '--json', 'url,state'])
    if (r.exitCode !== 0) return /no pull requests found/.test(r.stderr) ? null : undefined
    const pr = JSON.parse(r.stdout) as { url?: string; state?: string }

    return pr.state === 'OPEN' && pr.url && /^https:\/\/[\w.-]+\/[\w.-]+\/[\w.-]+\/pull\/\d+$/.test(pr.url) ? pr.url : null
  } catch {
    return undefined
  }
}
async function watchPrCi($: Eng, cwd: string, branch?: string) {
  const url = await openPr($, cwd, branch)
  if (url) await add($, { id: `ci:${url}`, kind: 'ci', label: 'CI', ref: url })
}

// Fallback when no ping came: an idle manager whose Feature's PR still has CI running is woken every 20 min, 3 times per head, then the owner is told.
const CI_WAKE = 20 * 60_000
const ciWakes = new Map<string, { head: string; since: number; n: number }>()
async function ciWake($: Eng, f: Feature, owner: string) {
  const t = await $.clock.now()
  if (!f.branch || !(await idleNow($, owner, t))) return // busy: the counter stays, so the cap holds across busy spells
  const url = await openPr($, f.cwd, f.branch)
  if (url === undefined) return // could not tell: keep the counter
  if (url === null) return void ciWakes.delete(f.id)
  const v = await checkCi($, { ref: url })
  if (!v) return // gh error or no checks yet: keep the counter
  if (!v.head) return void ciWakes.delete(f.id) // CI finished (its own ping covers that)
  let w = ciWakes.get(f.id)
  if (!w || w.head !== v.head) {
    w = { head: v.head, since: t - WATCH_EVERY, n: 0 } // first seen up to one tick after CI began: counted from a tick earlier, so the wakes land at about 20/40/60 min
    ciWakes.set(f.id, w)
  }
  if (w.n >= CAP || t - w.since < CI_WAKE * (w.n + 1)) return
  w.n++
  await send($, `manager-watch (Feature ${f.name}): no CI ping yet for ${url} after ${Math.round((t - w.since) / 60_000)} min (wake ${w.n} of ${CAP}). Check it once: gh pr view ${url} --json statusCheckRollup; then take the next gate step. Do not poll.`)
  if (w.n === CAP) void $.ui.notify(`manager-watch: ${f.name}: CI on ${url} has not reported after ${w.n} wakes.`)
}

async function stopWatchIfNone($: Eng) {
  if (watchTimer && !(await read($, features)).some(f => f.isOn)) {
    watchTimer.cancel()
    watchTimer = null
  }
}

async function watchTick($: Eng) {
  if (isWatching) return
  isWatching = true
  try {
    const owner = await me($)
    for (const f of await read($, features)) if (f.isOn && f.owner === owner) { await review($, f.id); await ciWake($, f, owner) }
  } finally {
    isWatching = false
  }
}

async function startWatch($: Eng) {
  if (!watchTimer && (await read($, features)).some(f => f.isOn)) watchTimer = $.clock.every(WATCH_EVERY, () => void watchTick($))
}

type Row = { sessionId: string; title?: string; cwd?: string; state?: string; isArchived?: boolean; sideChat?: boolean; prNumber?: number; prState?: string; startedBy?: string }
const LIVE = ['working', 'needs_input']
type Mark = 'In progress' | 'Needs you' | 'Done'
const markOf = (s: Sess): Mark =>
  s.state === 'working' ? 'In progress' : s.state === 'needs_input' ? 'Needs you' : s.isDone ? 'Done' : s.needsOwner ? 'Needs you' : 'In progress'

async function claudeDir($: Eng) {
  return (await $.env.get('CLAUDE_CONFIG_DIR')) ?? `${(await $.env.get('HOME')) ?? (await $.env.get('USERPROFILE')) ?? ''}/.claude`
}

async function readSelf($: Eng): Promise<{ id: string; title: string; cwd: string; state: string } | null> {
  try {
    const r = await $.mcp.call('ccd_session_mgmt', 'get_session', { session_id: 'self' })
    const text = (r.content as { type: string; text?: string }[] | undefined)?.find(c => c.type === 'text')?.text
    if ((r as { isError?: boolean }).isError !== true && text) {
      const s = JSON.parse(text) as { sessionId?: string; title?: string; cwd?: string; state?: string }
      if (s.sessionId) {
        return {
          id: s.sessionId,
          title: s.title || s.sessionId,
          cwd: s.cwd ?? sessionCwd,
          state: s.state ?? (isBusy ? 'working' : 'idle'),
        }
      }
    }
  } catch {
    // fall through to CLI session id
  }
  try {
    const id = await $.session.id()
    if (!id) return null
    const title = sessionCwd.split('/').filter(Boolean).pop() || id

    return { id, title, cwd: sessionCwd, state: isBusy ? 'working' : 'idle' }
  } catch {
    return null
  }
}

// Development: a session whose own judge finds a stage, or one a Feature watch here is on for. Only those are judged here and listed.
const featureOf = (feats: Feature[], id: string, isSelf = false) =>
  id ? feats.find(f => (f.isOn || f.health === 'done') && (f.ref ? f.ref === id : isSelf && f.cwd === sessionCwd)) : undefined // a done Feature's watch is off, but it stays development until archived
const watches = (feats: Feature[], id: string, isSelf = false) => !!featureOf(feats, id, isSelf)

async function judgeSelf($: Eng): Promise<boolean> {
  // A session that registered its Feature judges itself, on its own transcript like the Stop hook, on that Feature's branch.
  const mine = featureOf(await read($, features), own?.id || 'self', true) // before the first poll a self watch without a session id still matches by folder
  if (!sessionCwd || !mine || judging.has('self')) return false
  const t = await $.clock.now()
  const last = own?.triedAt ?? own?.judgedAt
  if (last !== undefined && t - last < WATCH_EVERY) return false
  judging.add('self')
  const gen = regGen
  try {
    const d = await judge($, { cwd: mine.cwd, branch: mine.branch }, false)
    const t1 = await $.clock.now()
    if (regGen !== gen) return false // re-registered while judging; no await between this check and the write
    const p = d
      ? { stage: d.stage ?? undefined, row: d.row ? `${d.row}${d.step ? `.${d.step}` : ''}` : undefined, next: d.next ?? undefined, isDone: d.done, needsOwner: d.needs_owner, ownerStep: d.owner_step ?? undefined }
      : {}
    // A failed judge keeps the old result and its old time: only a real decision is fresh.
    own = { ...(own ?? { id: '', title: '' }), ...p, triedAt: t1, ...(d ? { judgedAt: t1 } : {}) }

    return true
  } finally {
    judging.delete('self')
  }
}

async function writeStatus($: Eng, sessionsSeen: Sess[]) {
  if (isWriting) return
  isWriting = true
  try {
    const me = await readSelf($)
    if (!me?.id) return
    own = { ...(own ?? {}), id: me.id, title: me.title, cwd: me.cwd, state: me.state }
    const meAsSess: Sess = {
      id: me.id,
      title: me.title,
      cwd: me.cwd,
      state: me.state,
      stage: own.stage,
      row: own.row,
      next: own.next,
      isDone: own.isDone,
      needsOwner: own.needsOwner,
      ownerStep: own.ownerStep,
      judgedAt: own.judgedAt,
    }
    const t = await $.clock.now()
    const feats = await read($, features)
    const entry = (seen: Sess) => {
      // Development: a registered Feature (feature_watch) only.
      const isWatched = watches(feats, seen.id, seen.id === me.id)
      const s: Sess = isWatched ? seen : { ...seen, stage: undefined, next: undefined, isDone: undefined, needsOwner: undefined, ownerStep: undefined, judgedAt: undefined }
      const mark = markOf(s)

      return {
        id: s.id,
        title: s.title,
        folder: s.cwd,
        state: s.state,
        stage: s.stage ?? null,
        mark,
        next: mark === 'Needs you' ? (s.ownerStep ?? s.next ?? null) : (s.next ?? null),
        ownerStep: s.ownerStep ?? null,
        judged: isWatched && s.judgedAt !== undefined, // readers push stage moves only between judged views
        stalled: featureOf(feats, seen.id, seen.id === me.id)?.health === 'stalled',
        // What the Feature is, so a Telegram line can name it (readers look the PR up from the branch): its name, branch and checkout.
        feature: isWatched ? (featureOf(feats, seen.id, seen.id === me.id)?.name ?? null) : null,
        branch: isWatched ? (featureOf(feats, seen.id, seen.id === me.id)?.branch ?? null) : null,
        featureCwd: isWatched ? (featureOf(feats, seen.id, seen.id === me.id)?.cwd ?? null) : null,
        at: s.id === me.id ? t : (s.judgedAt ?? 0), // when this view was seen: a session's own fresher view wins over another's old one
      }
    }
    // This session's own judgement (judgeSelf) wins over the list's copy of it when it is at least as fresh: a self watch without a session id is judged only there.
    const all = sessionsSeen.some(s => s.id === me.id)
      ? sessionsSeen.map(s => (s.id === me.id && (own?.judgedAt ?? -1) >= (s.judgedAt ?? -1) ? { ...s, ...meAsSess } : s))
      : [...sessionsSeen, meAsSess]
    const body = JSON.stringify({ version: 1, writer: me.id, writtenAt: t, sessions: all.map(entry) })
    const dir = `${await claudeDir($)}/${STATUS_DIR}`
    const file = `${dir}/${me.id}.json`
    // shortcut: not atomic, engine 2.1.332 has no fs.rename; the service skips a half-written file until the next poll. Upgrade to write .tmp + rename once installed engines have it
    await $.fs.write(file, body) // creates the directories
  } catch {
    // a failed write must never break the poll or the band
  } finally {
    isWriting = false
  }
}

// Development sessions another session watches: their judged rows in the listed sessions' status files (named by session id; a mod cannot list a folder).
type Judged = { at: number; stage?: string; next?: string; ownerStep?: string; mark?: string }
async function readJudged($: Eng, ids: string[]): Promise<Map<string, Judged>> {
  const best = new Map<string, Judged>()
  const dir = `${await claudeDir($)}/${STATUS_DIR}`
  const t = await $.clock.now()
  const str = (v: unknown) => (typeof v === 'string' ? v : undefined)
  for (const id of ids) {
    try {
      // Untrusted: at most 256 KiB and LIST_LIMIT rows, like the service. shortcut: reads the whole file before the size check (fs.read's length option is newer than engine 2.1.332); the folder is private (0700), upgrade to { length } once installed engines have it
      const text = await $.fs.read(`${dir}/${id}.json`)
      if (text.length > 262_144) continue
      const doc = JSON.parse(text)
      if (typeof doc?.writtenAt !== 'number' || t - doc.writtenAt > STATUS_MAX_AGE || !Array.isArray(doc.sessions)) continue
      for (const r of doc.sessions.slice(0, LIST_LIMIT)) {
        if (r?.judged !== true || typeof r.id !== 'string' || typeof r.at !== 'number' || (best.get(r.id)?.at ?? -1) >= r.at) continue
        best.set(r.id, { at: r.at, stage: str(r.stage), next: str(r.next), ownerStep: str(r.ownerStep), mark: str(r.mark) })
      }
    } catch {
      // no file yet, or half-written: the next poll reads it
    }
  }
  return best
}

async function judgeSession($: Eng, id: string): Promise<boolean> {
  const s = (await read($, sessions)).find(x => x.id === id)
  const f = featureOf(await read($, features), id)
  if (!s?.cwd || !f || judging.has(id)) return false
  judging.add(id)
  const gen = regGen
  try {
    const d = await judge($, { cwd: f.cwd || s.cwd, branch: f.branch }, true) // the Feature's worktree, not where the session sits
    const t = await $.clock.now()
    const p = d ? { stage: d.stage ?? undefined, row: d.row ? `${d.row}${d.step ? `.${d.step}` : ''}` : undefined, next: d.next ?? undefined, isDone: d.done, needsOwner: d.needs_owner, ownerStep: d.owner_step ?? undefined } : {}
    // A failed judge keeps the old result and its old time: only a real decision is fresh.
    // re-registered while judging: drop the result, checked inside the update so nothing can slip in between
    await update($, sessions, l => (regGen !== gen ? l : l.map(x => (x.id === id ? { ...x, ...p, triedAt: t, ...(d ? { judgedAt: t } : {}) } : x))))

    return true
  } finally {
    judging.delete(id)
  }
}

async function inboxDir($: Eng): Promise<string> {
  const { safe, home, expandHome } = await homeEnv($)
  const xdg = await safe(() => $.env.get('XDG_STATE_HOME'))
  return joinPath(xdg ? expandHome(xdg) : `${home}/.local/state`, 'dev-skills', 'inbox')
}

const formatInboxMessage = (m: { id: string; text: string }) => `[inbox ${m.id}] ${m.text.replace(/\r\n|\r|\n/g, '\n> ')}`

// Listener inbox (issue 197): deliver unacked messages once via $.prompt.submit, ack only when [inbox <id>] appears in a user row.
async function pollInbox($: Eng) {
  if (isInboxPolling) return
  isInboxPolling = true
  try {
    const sid = await me($)
    if (!sid || !INBOX_ID_RE.test(sid)) return
    const dir = await inboxDir($)
    const inboxPath = `${dir}/${sid}.json`
    const ackPath = `${dir}/${sid}.ack.json`
    let raw: string
    try {
      raw = await $.fs.read(inboxPath)
    } catch {
      return
    }
    let doc: unknown
    try {
      doc = JSON.parse(raw)
    } catch {
      return
    }
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return
    const rec = doc as Rec
    if (rec.version !== 1 || rec.session_id !== sid || !Array.isArray(rec.messages)) return
    const msgs: { id: string; text: string }[] = []
    for (const m of rec.messages) {
      if (!m || typeof m !== 'object' || Array.isArray(m)) return
      const mr = m as Rec
      if (typeof mr.id !== 'string' || !INBOX_ID_RE.test(mr.id) || typeof mr.text !== 'string') return
      msgs.push({ id: mr.id, text: mr.text })
    }
    if (msgs.length === 0) return

    const acked = new Set<string>()
    try {
      const ackDoc = JSON.parse(await $.fs.read(ackPath)) as Rec
      if (ackDoc && ackDoc.version === 1 && ackDoc.session_id === sid && Array.isArray(ackDoc.delivered)) {
        for (const id of ackDoc.delivered) {
          if (typeof id === 'string' && INBOX_ID_RE.test(id)) acked.add(id)
        }
      }
    } catch {
      // missing or unreadable ack: treat as empty
    }

    const unacked = msgs.filter(m => !acked.has(m.id))
    if (unacked.length === 0) return

    let userTexts: string[] = []
    try {
      const rows = await $.session.messages()
      if (Array.isArray(rows)) {
        userTexts = rows
          .filter((m): m is { role: string; text: string } => !!m && typeof m === 'object' && m.role === 'user' && typeof m.text === 'string')
          .map(m => m.text)
      }
    } catch {
      return
    }

    let ackChanged = false
    for (const m of unacked) {
      if (userTexts.some(t => t.includes(`[inbox ${m.id}]`))) {
        acked.add(m.id)
        inboxQueued.delete(m.id)
        ackChanged = true
      }
    }
    if (ackChanged) {
      const seen = new Set<string>()
      const delivered = msgs.map(m => m.id).filter(id => acked.has(id) && !seen.has(id) && !!seen.add(id))
      try {
        await $.fs.write(ackPath, JSON.stringify({ version: 1, session_id: sid, delivered }))
      } catch {
        // best effort: next tick retries
      }
    }

    const toSend = msgs.filter(m => !acked.has(m.id) && !inboxQueued.has(m.id))
    if (toSend.length > 0) {
      for (const m of toSend) inboxQueued.add(m.id)
      const text = toSend.map(formatInboxMessage).join('\n\n')
      void $.prompt.submit({ text }).then(
        res => {
          if (res && typeof res === 'object' && 'drop' in res && res.drop !== undefined) {
            for (const m of toSend) inboxQueued.delete(m.id)
          }
        },
        () => {
          for (const m of toSend) inboxQueued.delete(m.id)
        },
      )
    }
  } catch {
    // inbox errors must never break the session timer
  } finally {
    isInboxPolling = false
  }
}

// Outside the poll, so a slow judge never delays the next look at the list.
async function judgeDue($: Eng, withSelf = true): Promise<boolean> {
  const t = await $.clock.now()
  let ran = false
  for (const s of await read($, sessions)) {
    const last = s.triedAt ?? s.judgedAt
    if (last === undefined || t - last >= WATCH_EVERY) ran = (await judgeSession($, s.id)) || ran
  }
  if (withSelf) ran = (await judgeSelf($)) || ran

  return ran
}

async function isOwnMerge($: Eng, x: Row) {
  if (!ownMerged.size || !x.prNumber || !x.cwd) return false
  const repo = await originRepo($, x.cwd)

  return !!repo && ownMerged.has(`${repo}#${x.prNumber}`)
}

// The app's session list, every TICK: the dashboard's lines, and a note to this session when one it started merges its PR.
async function pollSessions($: Eng) {
  if (isPolling) return
  isPolling = true
  let polledOk = false
  try {
    const r = await $.mcp.call('ccd_session_mgmt', 'list_sessions', { limit: LIST_LIMIT })
    const text = (r.content as { type: string; text?: string }[] | undefined)?.find(c => c.type === 'text')?.text
    // A failed call is not an empty list: read as one, every live session would look archived.
    if (!(r as { isError?: boolean }).isError && text) {
      const rows = JSON.parse(text) as Row[]
      if (Array.isArray(rows)) {
        const isFirst = lastSeen.size === 0
        const prev = await read($, sessions)
        const feats = await read($, features)
        const all: Sess[] = []
        const notes: string[] = []
        for (const x of rows) {
          if (x.sideChat) continue
          const isLive = !x.isArchived && LIVE.includes(x.state ?? '')
          const seen = lastSeen.get(x.sessionId)
          const title = x.title ?? x.sessionId
          // Only this session's own children: an unrelated session in the same folder must not post a turn here.
          if (!isFirst && seen && own?.id && x.startedBy === own.id) {
            if (seen.prState !== 'MERGED' && x.prState === 'MERGED' && !(await isOwnMerge($, x))) notes.push(`PR ${x.prNumber} of "${title}" is merged (this session recorded no merge command of its own for it, so its actor is unknown)`)
          }
          lastSeen.set(x.sessionId, { isLive, prState: x.prState, title, cwd: x.cwd ?? '' })
          if (x.isArchived) continue
          const old = watches(feats, x.sessionId) ? prev.find(o => o.id === x.sessionId) : undefined
          all.push({ id: x.sessionId, title, cwd: x.cwd ?? '', state: x.state ?? '', stage: old?.stage, row: old?.row, next: old?.next, isDone: old?.isDone, needsOwner: old?.needsOwner, ownerStep: old?.ownerStep, judgedAt: old?.judgedAt, triedAt: old?.triedAt })
        }
        // Archived or deleted since the last poll: the list no longer has it.
        for (const id of lastSeen.keys()) {
          if (rows.some(x => !x.sideChat && x.sessionId === id)) continue
          lastSeen.delete(id)
        }
        // Only development is listed: watched here, or judged in any session's status file.
        const judged = await readJudged($, all.map(x => x.id))
        for (const x of all) {
          const isWatched = watches(feats, x.id, x.id === own?.id)
          const r = judged.get(x.id)
          if (r && !isWatched) Object.assign(x, { stage: r.stage, next: r.next, ownerStep: r.ownerStep, isDone: r.mark === 'Done', needsOwner: r.mark === 'Needs you', judgedAt: r.at })
          x.isDev = isWatched || !!r
        }
        await update($, sessions, () => all)
        await update($, opened, v => v.filter(id => !id.startsWith('session:') || all.some(x => `session:${x.id}` === id)))
        if (notes.length) await send($, `manager-watch: ${notes.join('; ')}. Read its result and take the step it unblocks.${NO_START}`)
        polledOk = true
      }
    }
  } catch {
    // no session list (an older app, or no desktop): the dashboard shows Features only
  } finally {
    isPolling = false
  }
  try {
    // Write first: slow judges must never age the file past the reader's 120 s.
    await writeStatus($, polledOk ? await read($, sessions) : [])
    let ran = false
    if (isSelfWarm) ran = polledOk ? await judgeDue($) : await judgeSelf($)
    else {
      isSelfWarm = true
      if (polledOk) ran = await judgeDue($, false)
    }
    if (ran) await writeStatus($, polledOk ? await read($, sessions) : []) // only a fresh judgement is worth a second write
  } catch {
    // judge() already turns a failed judge into null; this only catches a session ending mid-poll (its engine gone), which must not leave an unhandled rejection. The next poll retries
  }
}

async function archiveSession($: Eng, id: string, name: string) {
  try {
    const r = await $.mcp.call('ccd_session_mgmt', 'archive_session', { session_id: id, reason: 'archived from the AI-DLC band' })
    const text = (r.content as { type: string; text?: string }[] | undefined)?.find(c => c.type === 'text')?.text
    if ((r as { isError?: boolean }).isError === true) throw new Error(text ?? 'refused')
  } catch (e) {
    $.ui.toast(`${name}: could not archive (${String((e as Error).message).slice(0, 80)})`)

    return // the line stays
  }
  // A poll already in flight when Archive succeeds can re-add the line once; the next poll fixes it.
  lastSeen.delete(id)
  await update($, sessions, l => l.filter(x => x.id !== id))
  await update($, features, l => l.filter(f => f.ref !== id)) // a watched Feature of that session leaves too
  await update($, opened, v => v.filter(k => !k.endsWith(id)))
  void writeStatus($, await read($, sessions))
}

type FeatureArgs = { action?: string; name?: string; cwd?: string; session?: string; branch?: string }

async function featureTool($: Eng, a: FeatureArgs) {
  const cwd = a.cwd || sessionCwd
  const name = (a.name || cwd.split('/').filter(Boolean).pop() || 'feature').trim()
  const id = `feature:${name}`
  let text: string
  if (a.action === 'on') {
    regGen++
    const f: Feature = { id, name, owner: await me($), cwd, branch: a.branch || undefined, ref: a.session, isOn: true, health: 'moving', checkedAt: await $.clock.now(), nudges: 0, key: '', isOwnerTold: false }
    // One Feature per session at a time: a new name for the same session (a new ticket's branch) replaces its older entry
    await update($, features, l => {
      const kept = f.ref ? l.filter(x => x.id === id || x.ref !== f.ref) : l
      return kept.some(x => x.id === id) ? kept.map(x => (x.id === id ? { ...f, stage: x.stage } : x)) : [...kept, f]
    })
    // the session's cached judgment was for its old branch: judge it again at the next poll (judgedAt stays, so it stays listed)
    const due = (await $.clock.now()) - WATCH_EVERY
    if (f.ref) await update($, sessions, l => l.map(x => (x.id === f.ref ? { ...x, triedAt: due } : x)))
    if (own && (!f.ref || own.id === f.ref)) own = { ...own, triedAt: due } // no session id: a self registration, matched by folder
    regGen++
    await startWatch($)
    await watchPrCi($, cwd, f.branch)
    await review($, id, false, true) // a look, never a nudge: a tool call cannot start a turn
    text = `Feature watch on for ${name} (${cwd}${f.branch ? `, branch ${f.branch}` : ''}). About every 10 min, while you are idle with no job running and no question open to the owner, the judge's next step is sent to you (3 nudges per row, then the owner is told). It switches itself off when nothing is left; switch it off with action "off" when the Feature is done.`
  } else if (a.action === 'off') {
    // The manager's off means done or renamed: the Feature leaves the band. The owner's Watch off button keeps it.
    const owner = await me($)
    const all = await read($, features)
    const list = (xs: Feature[]) => xs.map(x => x.name).join(', ') || 'none'
    let target: Feature | undefined
    if (a.name?.trim()) {
      target = all.find(x => x.id === id && (!x.owner || x.owner === owner))
      if (!target) return { result: `feature_watch off: nothing removed. No watch named ${name} for this session (watches: ${list(all.filter(x => x.owner === owner))}).` }
    } else {
      const mine = all.filter(x => x.owner === owner)
      const selfId = a.session ? undefined : (own?.id || (await readSelf($))?.id)
      const hits = mine.filter(x =>
        (!a.session || x.ref === a.session) &&
        (!a.cwd || x.cwd === a.cwd) &&
        (!a.branch || x.branch === a.branch) &&
        (a.session || !x.ref || x.ref === selfId),
      )
      if (hits.length !== 1) return { result: `feature_watch off: nothing removed. ${hits.length === 0 ? `No matching watch (watches: ${list(mine)})` : `Multiple watches match (${list(hits)}); pass name, session, cwd or branch`}.` }
      target = hits[0]
    }
    await update($, features, l => l.filter(x => x.id !== target.id))
    await update($, opened, v => v.filter(x => x !== target.id))
    ciWakes.delete(target.id)
    const url = await openPr($, target.cwd, target.branch)
    if (url && !(await read($, features)).some(x => x.cwd === target.cwd && x.branch === target.branch)) {
      await drop($, i => i.id === `ci:${url}` && i.owner === owner)
    }
    await stopWatchIfNone($)
    text = `Feature watch off for ${target.name}; removed from the band.`
  } else {
    text = 'feature_watch: action must be "on" or "off".'
  }

  return { result: text } // tool.call accepts a string, an array or undefined as result
}

// The owner's mockup: tinted pills and chips. Raw tints with alpha, so they sit on a light or a dark theme.
const TINT = { blue: '#378ADD33', amber: '#EF9F2733', green: '#1D9E7533', grey: '#88878026', tile: '#8887801A' } as const
// Chips as in the mockup: Spec, then one per judge stage, PR and CI as one; Owner only for stage `owner`.
const CHIPS: [string, string[]][] = [['Spec', []], ['Build', ['implement']], ['Gate', ['gate']], ['Review', ['review']], ['PR+CI', ['pr', 'ci']], ['QA', ['qa']], ['Merge', ['merge']], ['Smoke', ['smoke']], ['Owner', ['owner']]]
const chipsFor = (stage?: string) => (stage === 'owner' ? CHIPS : CHIPS.slice(0, 8))

const count = (l: Feature[], h: Health) => l.filter(f => f.isOn && f.health === h).length

function line(l: Feature[]) {
  const needs = count(l, 'needs-owner')
  const stalled = count(l, 'stalled')
  const moving = count(l, 'moving')

  return { needs, stalled, moving, text: [needs && `${needs} needs you`, stalled && `${stalled} stalled`, moving && `${moving} in progress`].filter(Boolean) }
}

// The console's actions: nothing else.
async function openSession($: Eng, f: Feature) {
  try {
    await $.mcp.call('ccd_window', 'open_session_in', { session_id: f.ref, target: 'split' })
  } catch {
    $.ui.toast(`${f.name}: could not open the session`)
  }
}

async function setWatch($: Eng, id: string, isOn: boolean) {
  await update($, features, l => l.map(x => (x.id === id ? { ...x, isOn, health: (isOn ? 'moving' : 'off') as Health, nudges: 0, key: '' } : x)))
  if (isOn) {
    await startWatch($)
    await review($, id, false, true)
  } else {
    await stopWatchIfNone($)
  }
}

function tone(i: Item, t: number) {
  if (i.kind === 'session') return t - i.lastGrowthAt >= SESSION_QUIET ? 'warning' : 'suggestion'
  if (t - i.startedAt >= STUCK) return 'error'
  if (i.outPath && t - i.lastGrowthAt >= STALL) return 'warning'

  return 'suggestion'
}

function flag(i: Item, t: number) {
  const x = tone(i, t)

  return x === 'error' ? ' stuck?' : x === 'warning' ? ' quiet' : ''
}

const retry = (i: Item, t: number) =>
  i.tries ? ` (try ${i.tries}, ${mins(t - i.startedAt + (i.priorMs ?? 0))} total)` : ''

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    isBusy = false
    failed.clear() // a failure from an earlier session is not this session's try 1
    sessionCwd = e.cwd
    idleSessions.clear()
    checkoutOnce = undefined
    own = null
    isSelfWarm = false
    inboxQueued.clear()
    await $.tool.register({
      name: 'feature_watch',
      description:
        'Register your Feature once: switch the Feature watch on when you start a Feature (with its branch) and off when it is done (without name, off removes this session\'s watch only when it is the single match on any given session, cwd or branch). Only a session with a registered Feature is AI-DLC development: the band, the page and Telegram list it and its stage is judged on that branch and its PR. While on, about every 10 minutes, if you are idle with no background job and no question open to the owner, the AI-DLC judge sends you the exact next step (3 nudges per table row, then the owner is told); it switches itself off when nothing is left.',
      inputSchema: {
        type: 'object',
        properties: {
          action: { type: 'string', enum: ['on', 'off'] },
          name: { type: 'string', description: 'Feature name shown in the band: the title of the session that builds it, as the sidebar shows it (get_session); default the folder name on "on". On "off", omit to match this session\'s watch by any given session, cwd or branch (removed only if exactly one matches)' },
          cwd: { type: 'string', description: 'Absolute path of the checkout or worktree the Feature is built in; default this session\'s folder' },
          session: { type: 'string', description: 'local_... id of the session that builds it, this one included (the band opens it)' },
          branch: { type: 'string', description: 'The Feature\'s git branch (its PR\'s head); the judge reads this branch and its PR even when the checkout has another branch checked out. Default: the branch checked out' },
        },
        required: ['action'],
      },
      isDeferred: false,
    })
    await startWatch($)
    lastSeen.clear()
    ownMerged.clear()
    if (!sessTimer) sessTimer = $.clock.every(TICK, () => { void pollSessions($); void pollInbox($) })
    void pollSessions($)
    void pollInbox($)
    // A blocking call cannot outlive the process that made it.
    await drop($, i => !!i.isBlocking)
    if (!timer && (await read($, items)).length) timer = $.clock.every(TICK, () => void tick($))

    return next(e)
  })

  on('turn.start', async ($, e, next) => {
    isBusy = true
    lastActive = await $.clock.now()
    isReminded = false

    return next(e)
  })
  on('turn.complete', ($, e, next) => {
    isBusy = false

    return next(e)
  })
  on('classic.Stop', ($, e, next) => {
    isBusy = false

    return next(e)
  })
  on('classic.StopFailure', ($, e, next) => {
    isBusy = false

    return next(e)
  })

  on('prompt.submit', async ($, e, next) => {
    // The app reports an ended sub-session in its own message: look at them now,
    // each by its own state, rather than wait for the timer.
    if (e.text.includes('side-sessions-event') && timer) void tick($)

    return next(e)
  })

  on('tool.call', async ($, e, next) => {
    const tool: string = e.tool
    const a = e as unknown as Args
    if (tool === 'AskUserQuestion' && !isReminded) {
      isReminded = true

      return { deny: await ask($) }
    }
    lastActive = await $.clock.now()
    if (idleSessions.size && tool !== 'mcp__ccd_session__start_session') {
      const call = JSON.stringify(e)
      for (const id of [...idleSessions.keys()]) if (call.includes(id)) idleSessions.delete(id)
    }
    if (tool === FEATURE_TOOL) return featureTool($, e as unknown as FeatureArgs)
    const kind = delegateKind(tool)
    if (kind) {
      const t0 = await $.clock.now()
      const prev = failed.get(kind)
      const carry = prev && t0 - prev.endedAt < RETRY_WINDOW
        ? { tries: prev.tries + 1, priorMs: prev.totalMs, why: prev.why }
        : {}
      await add($, { id: e.tool_use_id, kind, label: kind, isBlocking: true, ...carry })
      try {
        const ran = await next(e)
        if (ran.deny !== undefined) {
          // refused before it ran: not a try, and no reason to forget the earlier failure
        } else if (ran.isError) {
          const t1 = await $.clock.now()
          failed.set(kind, { endedAt: t1, tries: carry.tries ?? 1, totalMs: (carry.priorMs ?? 0) + t1 - t0, why: why(ran.text) })
        } else if (failed.get(kind)?.endedAt === prev?.endedAt) failed.delete(kind) // a call that started before a newer failure does not clear it

        return ran
      } finally {
        await drop($, i => i.id === e.tool_use_id)
      }
    }
    const ran = await next(e)
    if (ran.deny !== undefined) return ran
    const res = (ran.result ?? {}) as Rec
    const seen = JSON.stringify(ran)

    if (tool === 'Bash' && a.run_in_background && /\b(codex\s+exec|agy|ai-delegator\s+delegate\s+(codex|claude|agy))\b/.test(a.command ?? '')) {
      const taskId = res.backgroundTaskId as string | undefined
      const scratch = (await $.session.info()).scratchpadDir
      const outPath =
        (res.backgroundOutputPath as string | undefined) ??
        (taskId && scratch ? `${scratch.replace(/\/scratchpad\/?$/, '')}/tasks/${taskId}.output` : undefined)
      if (taskId && outPath) {
        const cli = /\bai-delegator\s+delegate\s+(codex|claude|agy)\b/.exec(a.command ?? '')?.[1] // the provider the CLI names, not words in the task
        const k: Kind = cli ? (cli === 'agy' ? 'gemini' : (cli as Kind)) : /\bagy\b/.test(a.command ?? '') ? 'gemini' : 'codex'
        await add($, { id: taskId, kind: k, label: k, outPath })
      }
    } else if (tool === 'Agent' && (e as unknown as Args).run_in_background) {
      const id = res.agentId as string | undefined
      if (id) await add($, { id, kind: 'agent', label: 'agent', ref: id })
    } else if (tool === 'mcp__ccd_session__start_session') {
      const id = /local_[0-9a-f-]+/.exec(seen)?.[0]
      if (id) await add($, { id, kind: 'session', label: 'session', ref: id })
    }
    if (tool === 'Bash' && !a.run_in_background && !res.backgroundTaskId && !(ran as { isError?: boolean }).isError && !res.interrupted) {
      const key = mergedPr(a.command ?? '')
      if (key) ownMerged.add(key)
    }
    if (tool === 'Bash' && !a.run_in_background && !res.backgroundTaskId && !(ran as { isError?: boolean }).isError && !res.interrupted && /(^|[;&|]\s*)git\s+push\b/.test(a.command ?? '')) await watchPrCi($, sessionCwd)
    const pr =
      tool === 'mcp__ccd_pr__bind_pr' || (tool === 'Bash' && /gh\s+pr\s+create/.test(a.command ?? ''))
        ? PR_URL.exec(seen)?.[0]
        : undefined
    if (pr) await add($, { id: `ci:${pr}`, kind: 'ci', label: 'CI', ref: pr })

    return ran
  })

  // Our row first: above the ponytail band, never beside it.
  on('ui.render', { component: 'AbovePromptList' }, ($, e, next) => {
    const rows = e.props.rows

    return next({
      ...e,
      props: { ...e.props, rows: [...rows.filter(r => r.plugin === 'manager-watch'), ...rows.filter(r => r.plugin !== 'manager-watch')] },
    })
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const list = await read($, items)
    const feats = await read($, features)
    // Always on, like the ponytail row: with nothing running it says so.
    if (e.props.hasSurvey) return next(e)
    // Sessions a watched Feature already shows are not listed twice.
    const sess = (await read($, sessions)).filter(x => x.isDev && !feats.some(f => f.ref === x.id) && !featureOf(feats, x.id, x.id === own?.id))
    const byMark = (m: Mark) => sess.filter(x => markOf(x) === m)
    const sessNeeds = byMark('Needs you')
    const sessMoving = byMark('In progress')
    const sessDone = byMark('Done')
    // Other mods' rows are theirs: this plugin's row is asked of it alone.
    const t = Math.max(await read($, now), ...list.map(i => i.startedAt))
    const isOpen = await read($, isDetails)
    const toggle = () => update($, isDetails, v => !v)
    const { Box, Text, Button } = $.ui.resolve(e)
    // bodyColumns counts terminal cells; a graphical surface draws wider, so only the terminal gets a width.
    const width = e.surface === 'terminal' ? e.props.bodyColumns : undefined
    const worst = list.map(i => tone(i, t))
    const top = worst.includes('error') ? 'error' : worst.includes('warning') ? 'warning' : 'suggestion'
    const c = line(feats)
    const watched = feats.filter(f => f.isOn)
    // Colour only when the owner is needed (warning) or a Feature is stalled (error); a quiet band stays plain.
    const nNeeds = c.needs + sessNeeds.length
    const nMoving = c.moving + sessMoving.length
    const dot = c.stalled ? 'error' : nNeeds ? 'warning' : list.length ? top : undefined
    const needs = feats.filter(f => f.isOn && f.health === 'needs-owner')
    const quiet = nNeeds + c.stalled + nMoving === 0 ? (watched.length ? ' · watching' : list.length || sess.length ? '' : ' · nothing running') : ''
    const asFeature = (x: Sess, mark: Mark): Feature => ({
      id: `session:${x.id}`,
      name: x.title,
      cwd: x.cwd,
      ref: x.id,
      isOn: true,
      health: mark === 'Done' ? 'done' : mark === 'Needs you' ? 'needs-owner' : 'moving',
      stage: x.stage,
      row: x.row,
      next: x.next ?? x.ownerStep,
      checkedAt: x.judgedAt === undefined ? 0 : 1,
      nudges: 0,
      key: '',
      isOwnerTold: false,
    })

    const shown = await read($, opened)
    const flip = (id: string) => update($, opened, v => (v.includes(id) ? v.filter(x => x !== id) : [...v, id]))
    // One line per Feature: name, its stage, status, session, watch. Opening the line shows its step and the stage chips.
    // `live` is a session line (In progress, Needs you, or Done, from the app's list): no nudge and no watch, opening it judges it now.
    const featureLine = (f: Feature, live?: Mark, stepHint?: string) => {
      const chips = chipsFor(f.stage)
      const cur = chips.findIndex(([, st]) => st.includes(f.stage ?? ''))
      const isDone = live ? live === 'Done' : f.health === 'done'
      const at = isDone ? chips.length : cur
      const isStalled = !live && f.health === 'stalled'
      const isNeeds = live ? live === 'Needs you' : f.health === 'needs-owner'
      const tint = isStalled || isNeeds ? { bg: TINT.amber, fg: 'warning' } : isDone ? { bg: TINT.green, fg: 'success' } : { bg: TINT.blue, fg: 'suggestion' }
      const folder = f.cwd.split('/').filter(Boolean).pop() ?? ''
      const step = f.next ?? (live ? (f.checkedAt ? 'nothing left for the judge' : 'not judged yet') : isNeeds ? 'waiting for the owner' : f.isOn ? 'on track, nothing to do' : 'watch off')
      const ownerStep = live ? (stepHint ?? 'waiting for your answer') : (f.next ?? 'waiting for the owner')
      const pill = live ?? (isStalled ? `Nudged ${Math.min(f.nudges, CAP)} of ${CAP}` : isNeeds ? 'Needs you' : f.health === 'moving' ? 'In progress' : f.health === 'done' ? 'Done' : 'Off')
      const isLineOpen = shown.includes(f.id)

      return (
        <Box key={f.id} flexDirection="column" gap={1} borderStyle="round" borderColor={isNeeds ? 'warning' : isDone ? 'success' : undefined} borderDimColor={!isNeeds && !isDone} paddingX={1}>
          <Box flexDirection="row" gap={1} alignItems="center">
            <Box flexGrow={1} flexShrink={1}>
              <Button key={`line:${f.id}`} plain onPress={async () => { await flip(f.id); if (live && f.ref && !isLineOpen) await judgeSession($, f.ref) }}>
                <Text dimColor>{isLineOpen ? '▾' : '▸'}</Text>{' '}
                <Text key={`name:${f.id}`} bold wrap="truncate-end">{f.name}</Text>
              </Button>
            </Box>
            {isNeeds && <Text key={`step:${f.id}`} dimColor wrap="truncate-end">{ownerStep}</Text>}
            {cur >= 0 && cur < chips.length && (
              <Box paddingX={1} backgroundColor={TINT.grey}>
                <Text>{chips[cur]?.[0]}</Text>
              </Box>
            )}
            {/* The status pill; on a watched Feature that does not wait for the owner, pressing it nudges now. */}
            <Box paddingX={1} backgroundColor={f.isOn ? tint.bg : TINT.grey}>
              {f.isOn && !isNeeds && !live ? <Button key={`nudge:${f.id}`} plain label={pill} onPress={() => review($, f.id, true)} /> : <Text color={f.isOn ? tint.fg : undefined} dimColor={!f.isOn}>{pill}</Text>}
            </Box>
            {isDone && f.ref && <Button key={`archive:${f.id}`} plain label="Archive" onPress={() => archiveSession($, f.ref!, f.name)} />}
            {f.ref ? <Button key={`open:${f.id}`} plain label="Open session" onPress={() => openSession($, f)} /> : <Text key={`here:${f.id}`} dimColor>this session</Text>}
            {!isDone && f.ref && <Button key={`archive:${f.id}`} plain label="Archive" onPress={() => archiveSession($, f.ref!, f.name)} />}
            {!live && <Box paddingX={1} backgroundColor={TINT.grey}>
              <Button key={`watch:${f.id}`} plain label={f.isOn ? 'watch on' : 'watch off'} onPress={() => setWatch($, f.id, !f.isOn)} />
            </Box>}
          </Box>
          {isLineOpen && (
            <Box flexDirection="column" gap={1} paddingLeft={2}>
              <Text dimColor wrap="wrap">
                {folder && folder !== f.name ? `${folder} · ` : ''}{step}{f.row ? ` [${f.row}]` : ''}
              </Text>
              {/* The stage chips: done green, the current one tinted, the rest grey. */}
              <Box flexDirection="row" gap={1}>
                {chips.map(([chip], n) => (
                  <Box key={chip} flexGrow={1} justifyContent="center" backgroundColor={at > n ? 'diffAddedDimmed' : n === at && f.isOn ? tint.bg : TINT.grey}>
                    <Text dimColor={at < n || at === -1 || (n === at && !f.isOn)} color={at > n ? 'success' : n === at && f.isOn ? tint.fg : undefined} wrap="truncate-end">
                      {chip}
                    </Text>
                  </Box>
                ))}
              </Box>
            </Box>
          )}
        </Box>
      )
    }

    return (
      <Box flexDirection="column" width={width}>
        <Box flexDirection="row" alignItems="center" gap={2}>
          <Button key="toggle" plain onPress={toggle}>
            <Text color={dot}>●</Text>{' '}
            <Text dimColor={!nNeeds && !c.stalled}>
              AI-DLC
              {nNeeds > 0 && <Text color="warning"> · {nNeeds} needs you</Text>}
              {c.stalled > 0 && <Text color="error"> · {c.stalled} stalled</Text>}
              {nMoving > 0 && <Text dimColor> · {nMoving} in progress</Text>}
              {quiet}
            </Text>
          </Button>
          {list.map(i => (
            <Text key={i.id} color={tone(i, t)}>
              {i.kind === 'ci' ? 'CI' : `${i.label} ${mins(t - i.startedAt)}${retry(i, t)}`}
              {flag(i, t)}
            </Text>
          ))}
          <Box flexGrow={1} />
          <Button key="details" plain label={isOpen ? 'Hide' : 'Details'} onPress={toggle} />
        </Box>
        {isOpen && (
          <Box flexDirection="column" paddingTop={1}>
            <Box flexDirection="row" gap={1}>
              {([['Needs you', nNeeds], ['Stalled', c.stalled], ['In progress', nMoving]] as const).map(([k, v]) => (
                <Box key={`tile:${k}`} flexDirection="column" flexGrow={1} backgroundColor={TINT.tile} paddingX={1}>
                  <Text dimColor>{k}</Text>
                  <Text bold>{v}</Text>
                </Box>
              ))}
            </Box>
            {list.length > 0 && (
              <Text dimColor wrap="truncate-end">
                {list.map(i => `${i.kind === 'ci' ? 'CI' : i.label} ${mins(t - i.startedAt)} ${flag(i, t).trim() || 'running'}${i.why ? `: try ${(i.tries ?? 2) - 1}: ${i.why}` : i.lastLine ? `: ${i.lastLine}` : ''}`).join(' · ')}
              </Text>
            )}
            <Box flexDirection="column" gap={1} paddingTop={1}>
              {needs.map(f => featureLine(f))}
              {sessNeeds.map(x => featureLine(asFeature(x, 'Needs you'), 'Needs you', x.ownerStep ?? (x.state === 'needs_input' ? 'waiting for your answer' : 'waiting for the owner')))}
              {feats.filter(f => !needs.includes(f)).map(f => featureLine(f))}
              {sessMoving.map(x => featureLine(asFeature(x, 'In progress'), 'In progress'))}
              {sessDone.map(x => featureLine(asFeature(x, 'Done'), 'Done'))}
            </Box>
          </Box>
        )}
      </Box>
    )
  })
}
