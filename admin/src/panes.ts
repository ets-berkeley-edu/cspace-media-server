/**
 * Past requests' collapsible panes (MON-113, mockup version 76). Each pane's open or collapsed state is remembered in
 * this browser, one storage key per pane, like a filter; storage may be unavailable (private mode), and then a pane
 * still opens and collapses, for as long as the page is open. The two cards that read the worker's daily counts keep
 * their own keys and start collapsed; every other pane starts open.
 */
import {reactive} from 'vue'

export const PANES = {
  served: {key: 'serena.pane.served', start: true},
  unserved: {key: 'serena.pane.unserved', start: true},
  days: {key: 'serena.pane.days', start: true},
  top: {key: 'serena.pane.top', start: true},
  sites: {key: 'serena.pane.sites', start: true},
  clients: {key: 'serena.pane.clients', start: true},
  cacheCounts: {key: 'serena.cacheCountsOpen', start: false}, // issue #96's key
  originCounts: {key: 'serena.originCountsOpen', start: false}, // MON-73's key
  lines: {key: 'serena.pane.lines', start: true}
} as const

export type Pane = keyof typeof PANES
const ALL = Object.keys(PANES) as Pane[]

// Only the panes changed since the page loaded; the rest are read from storage when asked.
const changed = reactive<Partial<Record<Pane, boolean>>>({})

function stored(pane: Pane): boolean {
  try {
    const value = window.localStorage.getItem(PANES[pane].key)
    return value === null ? PANES[pane].start : value === 'true'
  } catch {
    return PANES[pane].start
  }
}

export function isOpen(pane: Pane): boolean {
  return pane in changed ? changed[pane]! : stored(pane)
}

export function setOpen(pane: Pane, open: boolean): void {
  changed[pane] = open
  try {
    window.localStorage.setItem(PANES[pane].key, String(open))
  } catch {
    // not remembered; the pane still opens and collapses
  }
}

/** Every pane open: the page's button then offers "Collapse all", otherwise "Expand all". */
export const allOpen = (): boolean => ALL.every(isOpen)

export function setAll(open: boolean): void {
  ALL.forEach(pane => setOpen(pane, open))
}

/** For the tests: forget what was changed, so each test reads storage afresh. */
export function forgetPanes(): void {
  ALL.forEach(pane => delete changed[pane])
}
