import { update } from 'claude-code'
import type { Register } from 'claude-code'

import { HEALTH_MAX_BYTES, INSIGHTS_MAX_BYTES, changed, monitorDir, parseInsights, parseSnapshot } from './data'
import type { FileStamp, Insights, Snapshot } from './data'
import { aboveRow, pane } from './view'
import type { Tab } from './view'

const PANE = 'mnemosyne-health'
const REFRESH_MS = 60_000

const snapshotRef = { plugin: 'mnemosyne-health', key: 'snapshot' } as const
const insightsRef = { plugin: 'mnemosyne-health', key: 'insights' } as const
const tabRef = { plugin: 'mnemosyne-health', key: 'tab' } as const
const showNeverRef = { plugin: 'mnemosyne-health', key: 'showNever' } as const

type Stamps = { health: FileStamp | null; insights: FileStamp | null }
type Loaded<T> = { stamp: FileStamp | null; value: T | null; isStale: boolean }

// A file that is missing, too large, unreadable or invalid is treated as absent.
async function load<T>(
  $: any,
  path: string,
  max: number,
  parse: (text: string) => T | null,
  prev: FileStamp | null,
  isForced: boolean,
): Promise<Loaded<T>> {
  try {
    const stat = await $.fs.stat(path)
    const stamp: FileStamp = { size: stat.size, mtimeMs: stat.mtimeMs }
    if (!isForced && !changed(prev, stamp)) return { stamp, value: null, isStale: false }
    if (stat.kind !== 'file' || stat.size > max) return { stamp, value: null, isStale: true }

    // The read is capped so a file that grew after the stat is not read whole.
    const text: string = await $.fs.read(path, { length: max + 1 })
    if (new TextEncoder().encode(text).length > max) return { stamp, value: null, isStale: true }

    return { stamp, value: parse(text), isStale: true }
  } catch {
    return { stamp: null, value: null, isStale: isForced || prev !== null }
  }
}

async function refresh($: any, stamps: Stamps, isForced: boolean): Promise<void> {
  try {
    const dir = monitorDir({
      HOME: await $.env.get('HOME'),
      XDG_STATE_HOME: await $.env.get('XDG_STATE_HOME'),
      KB_EVENTS_LOG: await $.env.get('KB_EVENTS_LOG'),
    })
    if (!dir) return

    const health = await load($, `${dir}/health.json`, HEALTH_MAX_BYTES, parseSnapshot, stamps.health, isForced)
    const insights = await load($, `${dir}/insights.json`, INSIGHTS_MAX_BYTES, parseInsights, stamps.insights, isForced)
    stamps.health = health.stamp
    stamps.insights = insights.stamp
    if (health.isStale) await $.state.set(snapshotRef, health.value)
    if (insights.isStale) await $.state.set(insightsRef, insights.value)
  } catch {
    // a refresh never breaks the session
  }
}

export const register: Register = on => {
  let isTicking = false
  const stamps: Stamps = { health: null, insights: null }

  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'mnemosyne', description: 'Open the mnemosyne health pane' }).catch(() => undefined)
    if (!isTicking) {
      isTicking = true
      $.clock.every(REFRESH_MS, () => refresh($, stamps, false))
    }
    await refresh($, stamps, true)

    return next(e)
  })

  on('command.run', { command: 'mnemosyne' }, async $ => {
    if (!isTicking) {
      isTicking = true
      $.clock.every(REFRESH_MS, () => refresh($, stamps, false))
    }
    await refresh($, stamps, true)
    await $.ui.open({ id: PANE, title: 'Mnemosyne' })

    return { text: 'Mnemosyne pane opened.', isTextDisplayOnly: true }
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) return next(e)

    try {
      const { value } = await $.state.get(snapshotRef)
      const ui = $.ui.resolve(e)
      const row = aboveRow(ui, (value ?? null) as Snapshot | null, e.props.bodyColumns, () => {
        void $.ui.open({ id: PANE, title: 'Mnemosyne' })
      })

      return row ?? next(e)
    } catch {
      return next(e)
    }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const ui = $.ui.resolve(e)
    const snapshot = ((await $.state.get(snapshotRef)).value ?? null) as Snapshot | null
    const insights = ((await $.state.get(insightsRef)).value ?? null) as Insights | null
    const tab: Tab = (await $.state.get(tabRef)).value ?? 'health'
    const showNever = (await $.state.get(showNeverRef)).value ?? false
    const nowMs = await $.clock.now()

    return pane(ui, snapshot, insights, tab, next => void update($, tabRef, () => next), nowMs, {
      showNever,
      onToggleNever: () => void update($, showNeverRef, shown => !shown),
    })
  })
}
