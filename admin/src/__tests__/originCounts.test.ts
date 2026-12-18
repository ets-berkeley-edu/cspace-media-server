import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it} from 'vitest'
import {createMemoryHistory, createRouter} from 'vue-router'
import {fakeApi} from './fake'
import {routes} from '@/router'
import OriginCounts from '@/components/OriginCounts.vue'

// Synthetic sites and counts only (MON-73).
const types = (browser: number, crawler: number, script: number, other = 0, none = 0) => ({browser, crawler, script, other, none})
const row = (period: string, first: string, last: string, extra = {}) => ({
  period, first_day: first, last_day: last, requests: 0, sites: {}, other_sites: 0, no_referrer: 0, clients: {},
  types: types(0, 0, 0), not_recorded: 0, live: false, partial: false, ...extra
})
const WEEKS = {
  by: 'week', today: '2026-10-26', since: '2026-10-20', counted_since: '2026-10-18',
  totals: {requests: 200, no_referrer: 40, types: types(150, 30, 20), not_recorded: 5,
    top_site: {key: 'https://portal.example.edu', requests: 100}},
  rows: [
    row('2026-W44', '2026-10-26', '2026-11-01', {requests: 10, sites: {'https://portal.example.edu': 6}, no_referrer: 4,
      clients: {Chrome: 6, Googlebot: 4}, types: types(6, 4, 0), live: true}),
    row('2026-W43', '2026-10-19', '2026-10-25', {requests: 190, no_referrer: 36, other_sites: 3, sites: {
      'https://portal.example.edu': 94, 'https://a.example.org': 20, 'https://b.example.org': 15,
      'https://c.example.org': 10, 'https://d.example.org': 7, 'https://e.example.org': 5},
    clients: {Chrome: 120, Safari: 24, Googlebot: 26, 'a script (curl)': 20}, types: types(144, 26, 20)}),
    row('2026-W42', '2026-10-12', '2026-10-18', {requests: 5, not_recorded: 5, partial: true})
  ],
  live_unavailable: null, read_at: '2026-10-26T05:00:00+00:00', try_again_in: null
}

async function open(path = '/pahma/requests') {
  const router = createRouter({history: createMemoryHistory('/admin/'), routes})
  await router.push(path)
  const wrapper = mount(OriginCounts, {props: {museum: 'pahma'}, global: {plugins: [router]}, attachTo: document.body})
  return {wrapper, router}
}

afterEach(() => window.localStorage.clear())

describe('referring sites and clients over time', () => {
  it('starts collapsed, with the totals since Serena recorded them', async () => {
    fakeApi({'GET /museums/pahma/requests/origins?by=week': {body: WEEKS}})
    const {wrapper} = await open()
    await flushPromises()
    expect(wrapper.find('#origin-counts-toggle').attributes('aria-expanded')).toBe('false')
    expect(wrapper.findAll('#origin-counts-totals > span').map(s => s.text().replace(/\s+/g, ' '))).toEqual([
      'Since Oct 20, 2026: 200 requests', 'most from portal.example.edu (50%)', 'no referring site 20%',
      'browser 75% · crawler 15% · script 10%',
      'not recorded: 5 requests, logged before Serena recorded where requests come from'])
    expect(wrapper.find('#origin-counts-totals [title="https://portal.example.edu"]').exists()).toBe(true)
    expect(wrapper.find('#origin-counts a').exists()).toBe(false) // never a link: the sender sets it
    expect(wrapper.find('#origin-counts-body').exists()).toBe(false)
    wrapper.unmount()
  })

  it('opens to the sites by week: the five with the most requests, then the rest', async () => {
    fakeApi({'GET /museums/pahma/requests/origins?by=week': {body: WEEKS}})
    const {wrapper} = await open()
    await flushPromises()
    await wrapper.find('#origin-counts-toggle').trigger('click')
    expect(window.localStorage.getItem('serena.originCountsOpen')).toBe('true')
    expect(wrapper.findAll('#origin-counts-table th').map(h => h.text())).toEqual([
      'Week (UTC)', 'Requests', 'portal.example.edu', 'a.example.org', 'b.example.org', 'c.example.org', 'd.example.org',
      'Other sites', 'No referring site', 'Not recorded'])
    const rows = wrapper.findAll('#origin-counts-table tbody tr').map(r => r.findAll('td').map(c => c.text().replace(/\s+/g, ' ')))
    expect(rows[0]).toEqual(['2026-W44 (Oct 26 – Nov 1) (so far)', '10', '6 60%', '0', '0', '0', '0', '0', '4 40%', '0'])
    // Other sites: e.example.org's 5 and the 3 outside the week's days' top 20.
    expect(rows[1]).toEqual(['2026-W43 (Oct 19 – Oct 25)', '190', '94 49%', '20 11%', '15 8%', '10 5%', '7 4%', '8 4%',
      '36 19%', '0'])
    expect(rows[2][0]).toBe('2026-W42 (Oct 12 – Oct 18) (from Oct 18)')
    expect(rows[2].at(-1)).toBe('5 100%')
    wrapper.unmount()
  })

  it('shows the clients by type, and the families under the table, in the address', async () => {
    const calls = fakeApi({
      'GET /museums/pahma/requests/origins?by=week': {body: WEEKS},
      'GET /museums/pahma/requests/origins?by=month': {body: {...WEEKS, by: 'month', rows: [
        row('2026-10', '2026-10-01', '2026-10-31', {requests: 200, clients: {Chrome: 200}, types: types(200, 0, 0), live: true})]}}
    })
    window.localStorage.setItem('serena.originCountsOpen', 'true')
    const {wrapper, router} = await open('/pahma/requests?origins_view=clients')
    await flushPromises()
    expect(wrapper.findAll('#origin-counts-table th').map(h => h.text())).toEqual([
      'Week (UTC)', 'Requests', 'Browser', 'Crawler', 'Script', 'Other', 'None sent', 'Not recorded'])
    const second = wrapper.findAll('#origin-counts-table tbody tr')[1].findAll('td').map(c => c.text().replace(/\s+/g, ' '))
    expect(second).toEqual(['2026-W43 (Oct 19 – Oct 25)', '190', '144 76%', '26 14%', '20 11%', '0', '0', '0'])
    expect(wrapper.find('#origin-counts-families').text()).toBe(
      'In these 3 weeks: Chrome 126 · Googlebot 30 · Safari 24 · a script (curl) 20')
    await wrapper.findAll('#origin-counts-by button').find(b => b.text() === 'Month')?.trigger('click')
    await flushPromises()
    expect(calls.map(c => c.path)).toEqual(['/museums/pahma/requests/origins?by=week',
      '/museums/pahma/requests/origins?by=month'])
    expect(router.currentRoute.value.query).toEqual({origins_view: 'clients', origins: 'month'})
    expect(wrapper.findAll('#origin-counts-table th').map(h => h.text())).not.toContain('Not recorded')
    expect(wrapper.find('#origin-counts-families').text()).toBe('In this month: Chrome 200')
    wrapper.unmount()
  })

  it('says when none are recorded yet, and when today\'s could not be read', async () => {
    fakeApi({'GET /museums/pahma/requests/origins?by=week': {body: {...WEEKS, since: null, rows: [],
      totals: {requests: 0, no_referrer: 0, types: types(0, 0, 0), not_recorded: 0, top_site: null},
      live_unavailable: 'Try again in a minute.'}}})
    const {wrapper} = await open()
    await flushPromises()
    expect(wrapper.find('#origin-counts-totals').text()).toBe('No origins recorded yet.')
    expect(wrapper.find('#origin-counts-live').text()).toBe('Today\'s sites and clients couldn\'t be read from the log: Try again in a minute.')
    wrapper.unmount()
  })
})
