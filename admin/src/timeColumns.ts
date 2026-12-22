/**
 * The time columns' widths (MON-117, mockup version 77). Requests, Alerts, the Audit log, both Recalls tables and Past
 * refreshes each have a time column, first, whose width the admin sets by dragging the double arrow at the right of its
 * name, or with ← and → (Home and End for the narrowest and widest). At its narrowest it holds a whole date; at its
 * widest, the longest time there could be in the zone shown, summer or winter. Each table's starts at its narrowest and
 * keeps the width it's given for the browser session, through a reload, until the admin signs out or times out. A time
 * cut short ends in "…" and is shown whole on hover.
 */
import {reactive} from 'vue'
import {times} from '@/timeZone'

const KEY = 'serena.timeWidth.'
type Width = number | 'narrowest' | 'widest'

// What each table's column was left as ("narrowest" and "widest" stay so in the other zone), and its measured limits.
const widths = reactive<Record<string, Width>>({})
const limits = reactive<Record<string, {min: number, max: number, fromCell?: boolean}>>({})

function stored(table: string): Width {
  try {
    const value = window.sessionStorage.getItem(KEY + table)
    return value === 'widest' ? 'widest' : value && /^\d+$/.test(value) ? Number(value) : 'narrowest'
  } catch {
    return 'narrowest'
  }
}

function widthOf(table: string): Width {
  return table in widths ? widths[table] : stored(table)
}

/** The column's narrowest and widest, once measured; `fromCell`, measured in a row's font rather than the header's. */
export function timeLimits(table: string): {min: number, max: number, fromCell?: boolean} | null {
  return limits[table] || null
}

/** The column's width in pixels, or null until its handle has measured its limits. */
export function timeWidth(table: string): number | null {
  const lim = limits[table]
  if (!lim) {
    return null
  }
  const w = widthOf(table)
  return w === 'narrowest' ? lim.min : w === 'widest' ? lim.max : Math.min(lim.max, Math.max(lim.min, w))
}

export function setTimeWidth(table: string, px: number): void {
  const lim = limits[table]
  if (!lim) {
    return
  }
  const v = Math.min(lim.max, Math.max(lim.min, Math.round(px)))
  const w: Width = v >= lim.max ? 'widest' : v <= lim.min ? 'narrowest' : v
  widths[table] = w
  try {
    window.sessionStorage.setItem(KEY + table, String(w))
  } catch {
    // kept for as long as the page is open
  }
}

const ZONES = ['2026-01-15T12:00:00Z', '2026-07-15T12:00:00Z']
const ZONE_FORMAT = new Intl.DateTimeFormat('en-US', {timeZoneName: 'short'})

/**
 * Measures a table's limits for the zone now shown, with a hidden cell beside the given element: the same font, and the
 * same tabular digits (all one width, so zeros stand for any time). Where nothing is laid out (the tests), about 0.6 em
 * a character.
 */
export function measureTimeLimits(table: string, element: Element, fromCell = false): void {
  const probe = document.createElement('span')
  probe.className = 'time-fit'
  probe.style.cssText = 'position:absolute;visibility:hidden;width:auto;overflow:visible'
  ;(element.parentElement || document.body).appendChild(probe)
  const em = parseFloat(window.getComputedStyle(element).fontSize) || 14
  const wide = (text: string) => {
    probe.textContent = text
    return probe.getBoundingClientRect().width || text.length * em * 0.6
  }
  const zones = times.local
    ? ZONES.map(t => ZONE_FORMAT.formatToParts(new Date(t)).find(x => x.type === 'timeZoneName')?.value || '')
    : ['UTC']
  limits[table] = {
    min: Math.ceil(wide('0000-00-00…')) + 1,
    max: Math.ceil(Math.max(...zones.map(z => wide(`0000-00-00 00:00:00 ${z}`)))) + 1,
    fromCell
  }
  probe.remove()
}

/** For the tests, and when the admin signs out or times out: every column back to its narrowest. */
export function forgetTimeWidths(): void {
  for (const table of Object.keys(widths)) {
    delete widths[table]
  }
  try {
    Object.keys(window.sessionStorage).filter(k => k.startsWith(KEY)).forEach(k => window.sessionStorage.removeItem(k))
  } catch {
    // nothing kept
  }
}
