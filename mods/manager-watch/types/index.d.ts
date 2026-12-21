export type Kind = 'codex' | 'gemini' | 'claude' | 'agent' | 'session' | 'ci'

export type Item = {
  id: string
  kind: Kind
  label: string
  /** Session id that added this item: only that session's timers check or nudge it. */
  owner?: string
  startedAt: number
  /** Output file whose growth is watched; none for agents, sessions, CI. */
  outPath?: string
  size: number
  lastGrowthAt: number
  lastLine: string
  /** A tool call the manager is blocked on: shown, never nudged about. */
  isBlocking?: boolean
  /** Agent id or PR url. */
  ref?: string
  nudges: number
  stallNudgedAt: number
  isStuckNudged: boolean
  isOwnerTold: boolean
  polledAt: number
  head?: string // CI: the PR head commit last seen; a new one restarts the clock
  /** A retry of a failed delegate call: which try, the earlier tries' time, the last failure. */
  tries?: number
  priorMs?: number
  why?: string
  /** Checks in a row that could not tell. */
  misses: number
}

export type Health = 'moving' | 'stalled' | 'needs-owner' | 'done' | 'off'

/** A Feature the manager asked to have watched (tool `feature_watch`). */
export type Feature = {
  id: string
  name: string
  /** Session id that registered this Feature: only that session's watchdog nudges it. */
  owner?: string
  /** The checkout the Feature is built in; the judge reads its git and PR state. */
  cwd: string
  /** The Feature's branch: the judge reads its PR, whatever the checkout has checked out. */
  branch?: string
  /** The sub-session (local_...) that builds it: what Open session shows. */
  ref?: string
  isOn: boolean
  /** The judge's last row, `R32.dirty`, and the stage it stands in. */
  row?: string
  stage?: string
  next?: string
  health: Health
  checkedAt: number
  /** Nudges sent for `key`, the row they were about. */
  nudges: number
  key: string
  isOwnerTold: boolean
}

/** A session the app lists as working or waiting for the owner: the always-on dashboard's lines. */
export type Sess = {
  id: string
  title: string
  cwd: string
  state: string
  /** The judge's last look at its folder. */
  stage?: string
  row?: string
  next?: string
  isDone?: boolean
  needsOwner?: boolean
  ownerStep?: string
  /** When the judge last looked; absent until its first look. */
  judgedAt?: number
  /** When the judge last ran, decision or not: what makes the next run due. */
  triedAt?: number
  /** Development: a Feature watch is on for it, here or in any session's status file. Only these are listed. */
  isDev?: boolean
}

declare module 'claude-code' {
  interface PluginState {
    'manager-watch': { items: Shaped<Item[]>; features: Shaped<Feature[]>; now: number; isDetails: boolean; opened: string[]; sessions: Sess[] }
  }
}
