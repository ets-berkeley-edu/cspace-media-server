/**
 * UTC or local time (MON-117, mockup version 77): the top bar's UTC | Local, on every page. Local shows each time in
 * the time zone of the admin's computer, and each time still names its zone (2026-10-13 10:00:00 PDT). It starts as
 * UTC and is remembered in this browser. Whole days don't change (the counts are of UTC days; refresh dates and the
 * deadline are Pacific), nor do an alert's own text, which is also emailed, and Export CSV, which Serena writes in UTC.
 */
import {reactive} from 'vue'

const KEY = 'serena.timeZone'

function stored(): boolean {
  try {
    return window.localStorage.getItem(KEY) === 'local'
  } catch {
    return false
  }
}

/** Read by every formatted time, so each one follows the switch at once. */
export const times = reactive({local: stored()})

export function setLocal(local: boolean): void {
  times.local = local
  try {
    window.localStorage.setItem(KEY, local ? 'local' : 'utc')
  } catch {
    // not remembered; the switch still works for as long as the page is open
  }
}

const LOCAL = new Intl.DateTimeFormat('en-US', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
  hourCycle: 'h23', timeZoneName: 'short'
})

/** A time's date, clock time and zone: in UTC, or in the computer's own zone as it was on that date (PDT or PST). */
export function timeParts(iso: string): [string, string, string] {
  if (!times.local) {
    const text = iso.replace('T', ' ').replace(/(\.\d+)?(Z|\+00:00)$/, '').slice(0, 19)
    return [text.slice(0, 10), text.slice(11), 'UTC']
  }
  const p = Object.fromEntries(LOCAL.formatToParts(new Date(iso)).map(x => [x.type, x.value]))
  return [`${p.year}-${p.month}-${p.day}`, `${p.hour}:${p.minute}:${p.second}`, p.timeZoneName || '']
}

/** The computer's zone now, for the switch's hover text: "PST". */
export function localZone(now: Date = new Date()): string {
  return LOCAL.formatToParts(now).find(x => x.type === 'timeZoneName')?.value || ''
}

/** For the tests: back to UTC, as on a first visit. */
export function forgetTimeZone(): void {
  times.local = false
}
