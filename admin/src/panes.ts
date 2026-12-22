/**
 * Past requests' collapsible panes (MON-113, mockup version 76). A pane's open or collapsed state is remembered in this
 * browser, one storage key per pane, like a filter; storage may be unavailable (private mode), and then a pane still
 * opens and collapses, for as long as the page is open. MON-117 (mockup version 77): Served, Unserved, From the cache or
 * CollectionSpace and By day aren't remembered: they start collapsed each time the page opens (collapseOnOpen), and a
 * new range or Refresh leaves them as they are. Referring sites and clients starts collapsed until it's opened; every
 * other pane starts open.
 */
import {reactive} from 'vue'

export const PANES = {
  served: {key: null, start: false},
  unserved: {key: null, start: false},
  days: {key: null, start: false},
  top: {key: 'serena.pane.top', start: true},
  sites: {key: 'serena.pane.sites', start: true},
  clients: {key: 'serena.pane.clients', start: true},
  cacheCounts: {key: null, start: false},
  originCounts: {key: 'serena.originCountsOpen', start: false}, // MON-73's key
  lines: {key: 'serena.pane.lines', start: true}
} as const

export type Pane = keyof typeof PANES
const ALL = Object.keys(PANES) as Pane[]

// Only the panes changed since the page loaded; the rest are read from storage when asked.
const changed = reactive<Partial<Record<Pane, boolean>>>({})

function stored(pane: Pane): boolean {
  const key = PANES[pane].key
  if (key === null) {
    return PANES[pane].start
  }
  try {
    const value = window.localStorage.getItem(key)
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
  const key = PANES[pane].key
  if (key === null) {
    return // not remembered (MON-117)
  }
  try {
    window.localStorage.setItem(key, String(open))
  } catch {
    // not remembered; the pane still opens and collapses
  }
}

/** Every pane open: the page's button then offers "Collapse all", otherwise "Expand all". */
export const allOpen = (): boolean => ALL.every(isOpen)

export function setAll(open: boolean): void {
  ALL.forEach(pane => setOpen(pane, open))
}

/** The page has just opened (MON-117): the panes that aren't remembered collapse, whatever they were left as. */
export function collapseOnOpen(): void {
  ALL.filter(pane => PANES[pane].key === null).forEach(pane => { changed[pane] = false })
}

/** For the tests: forget what was changed, so each test reads storage afresh. */
export function forgetPanes(): void {
  ALL.forEach(pane => delete changed[pane])
}
