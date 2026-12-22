import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it} from 'vitest'
import {createMemoryHistory, createRouter} from 'vue-router'
import {fakeApi} from './fake'
import {routes} from '@/router'
import {session} from '@/session'
import {setLocal, timeParts, times} from '@/timeZone'
import {forgetTimeWidths, measureTimeLimits, setTimeWidth, timeWidth} from '@/timeColumns'
import {clockText, stateSince, when, whenParts} from '@/words'
import App from '@/App.vue'
import AuditLog from '@/views/AuditLog.vue'

// UTC | Local and the time columns (MON-117, mockup version 77). Local times are checked against Intl, so the tests
// pass in any time zone.
const AT = '2026-10-13T17:04:05+00:00'

afterEach(() => window.localStorage.clear())

describe('UTC or local time', () => {
  it('starts as UTC, every time naming its zone', () => {
    expect(times.local).toBe(false)
    expect(when(AT)).toBe('2026-10-13 17:04:05 UTC')
    expect(whenParts(AT)).toEqual(['2026-10-13', '17:04:05 UTC'])
    expect(clockText(AT)).toBe('17:04 UTC')
  })

  it('shows local time in the computer\'s own zone, and remembers the choice in this browser', () => {
    setLocal(true)
    expect(window.localStorage.getItem('serena.timeZone')).toBe('local')
    const zone = new Intl.DateTimeFormat('en-US', {timeZoneName: 'short'}).formatToParts(new Date(AT))
      .find(p => p.type === 'timeZoneName')?.value
    const [date, clock, named] = timeParts(AT)
    expect(named).toBe(zone)
    expect(when(AT)).toBe(`${date} ${clock} ${zone}`)
    expect(stateSince({state: 'checking', updated_at: AT}, new Date(AT)).text).toBe(`Checking since ${clock.slice(0, 5)} ${zone} (just now): usually a few minutes.`)
    setLocal(false)
    expect(window.localStorage.getItem('serena.timeZone')).toBe('utc')
  })

  it('switches from the top bar on every page', async () => {
    session.signedIn = [{museum: 'pahma', name: 'PAHMA', user: 'admin-a'}] as never
    session.loaded = true
    fakeApi({'GET /me': {body: {environment: 'local', sessions: session.signedIn}}})
    const router = createRouter({history: createMemoryHistory('/admin/'), routes})
    await router.push('/pahma/settings')
    const wrapper = mount(App as never, {global: {plugins: [router]}, attachTo: document.body})
    await flushPromises()
    expect(wrapper.find('#time-zone-utc').classes()).toContain('v-btn--active')
    for (const id of ['#time-zone-utc', '#time-zone-local']) { // white on the dark bar, chosen or not
      expect(wrapper.find(id).classes().some(c => c === 'text-white' || c === 'bg-white')).toBe(true)
    }
    await wrapper.find('#time-zone-local').trigger('click')
    expect(times.local).toBe(true)
    wrapper.unmount()
  })
})

describe('the time columns', () => {
  it('start at their narrowest, keep a width for the session, and forget it on sign-out', () => {
    const cell = document.createElement('td')
    document.body.appendChild(cell)
    measureTimeLimits('audit', cell)
    const narrowest = timeWidth('audit')!
    setTimeWidth('audit', 10_000)
    const widest = timeWidth('audit')!
    expect(widest).toBeGreaterThanOrEqual(narrowest)
    expect(window.sessionStorage.getItem('serena.timeWidth.audit')).toBe('widest')
    setTimeWidth('audit', 0)
    expect(timeWidth('audit')).toBe(narrowest)
    setTimeWidth('audit', 10_000)
    forgetTimeWidths()
    expect(timeWidth('audit')).toBe(narrowest)
    expect(window.sessionStorage.getItem('serena.timeWidth.audit')).toBeNull()
    cell.remove()
  })

  it('come first in the Audit log, with a handle the keyboard moves', async () => {
    fakeApi({'GET /museums/pahma/audit': {body: {days: 30, entries: [{at: AT, by: 'admin-a', action: 'setting_change', target: 'x', details: {}}]}}})
    const router = createRouter({history: createMemoryHistory('/admin/'), routes})
    await router.push('/pahma/audit')
    const wrapper = mount(AuditLog as never, {global: {plugins: [router]}, attachTo: document.body})
    await flushPromises()
    const grip = wrapper.find('#audit-time-resize')
    expect(grip.attributes('role')).toBe('separator')
    expect(wrapper.find('th.time-col').text()).toBe('When')
    await grip.trigger('keydown', {key: 'End'})
    expect(window.sessionStorage.getItem('serena.timeWidth.audit')).toBe('widest')
    await grip.trigger('keydown', {key: 'Home'})
    expect(window.sessionStorage.getItem('serena.timeWidth.audit')).toBe('narrowest')
    wrapper.unmount()
  })
})
