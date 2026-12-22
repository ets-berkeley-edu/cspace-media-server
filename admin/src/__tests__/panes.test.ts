import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import {createMemoryHistory, createRouter} from 'vue-router'
import {fakeApi} from './fake'
import {allOpen, collapseOnOpen, forgetPanes, isOpen, setOpen} from '@/panes'
import {routes} from '@/router'
import Requests from '@/views/Requests.vue'

// Past requests' collapsible panes (MON-113, mockup version 76). Synthetic paths and sites only.
const BLOB = '/pahma/imageserver/blobs/0f1e2d3c-1111-2222-3333-44445555aaaa/derivatives/Medium/content'
const line = (at: string, outcome: string, reason = '') => ({
  at, outcome, reason, path: BLOB, kind: 'image', cache: outcome === 'served' ? 'hit' : '', signed: false, origin: null
})
const REPORT = {
  range: '24h', start: '2026-10-11T18:00:00+00:00', end: '2026-10-12T18:00:00+00:00', max_lines: 10000, truncated: false,
  signed_links: false,
  days: [
    {day: '2026-10-12', served: 1200, unserved: {cspace_error: 3}, unserved_total: 3},
    {day: '2026-10-11', served: 34, unserved: {not_listed: 1}, unserved_total: 1}
  ],
  top_paths: [{path: BLOB, requests: 12}], sizes: ['Thumbnail', 'Medium', 'original'],
  served_by_size: [{size: 'Medium', requests: 1234}], served_by_cache: {hit: 1000, miss: 234},
  sites: [
    {kind: 'site', key: 'https://portal.example.edu', requests: 600, served: 600, unserved: {}, unserved_total: 0},
    {kind: 'other', sites: 2, requests: 100, served: 100, unserved: {}, unserved_total: 0},
    {kind: 'none', requests: 500, served: 496, unserved: {cspace_error: 4}, unserved_total: 4},
    {kind: 'not_recorded', requests: 38, served: 38, unserved: {}, unserved_total: 0}
  ],
  clients: [
    {kind: 'client', key: 'Chrome', type: 'browser', requests: 800, served: 800, unserved: {}, unserved_total: 0, no_referrer: 1},
    {kind: 'client', key: 'Googlebot', type: 'crawler', requests: 400, served: 396, unserved: {cspace_error: 4}, unserved_total: 4, no_referrer: 400},
    {kind: 'not_recorded', requests: 38, served: 38, unserved: {}, unserved_total: 0, no_referrer: 0}
  ],
  lines: [line('2026-10-12T17:00:00+00:00', 'served'), line('2026-10-12T17:03:00+00:00', 'unserved', 'cspace_error')],
  read_at: '2026-10-12T18:00:00+00:00', try_again_in: null
}
const COUNTS = {
  by: 'day', today: '2026-10-12', since: '2026-10-01', totals: {hits: 5, misses: 1, unserved: 0}, rows: [], live_unavailable: null
}
const ORIGINS = {
  by: 'week', today: '2026-10-12', since: '2026-10-01', first_recorded: '2026-10-01', totals: {sites: {}, clients: {}},
  rows: [], live_unavailable: null
}
const PANE_IDS = ['requests-served', 'requests-unserved', 'requests-days', 'requests-top', 'requests-sites',
                  'requests-clients', 'requests-lines']
// These start collapsed each time the page opens, and aren't remembered (MON-117, mockup version 77).
const COLLAPSED = ['requests-served', 'requests-unserved', 'requests-days']

async function open() {
  fakeApi({
    'GET /museums/pahma/requests?range=24h': {body: REPORT},
    'GET /museums/pahma/requests/counts?by=day': {body: COUNTS},
    'GET /museums/pahma/requests/origins?by=week': {body: ORIGINS}
  })
  const router = createRouter({history: createMemoryHistory('/admin/'), routes})
  await router.push('/pahma/requests')
  const wrapper = mount(Requests as never, {global: {plugins: [router]}, attachTo: document.body})
  await flushPromises()
  return wrapper
}

const expanded = (wrapper: Awaited<ReturnType<typeof open>>, id: string) => wrapper.find(`#${id}-toggle`).attributes('aria-expanded')

afterEach(() => window.localStorage.clear())

describe('Past requests\' collapsible panes', () => {
  it('start open or collapsed, each collapsing to its name and one line of totals', async () => {
    const wrapper = await open()
    for (const id of COLLAPSED) {
      expect(expanded(wrapper, id)).toBe('false')
      await wrapper.find(`#${id}-toggle`).trigger('click')
    }
    for (const id of PANE_IDS) {
      expect(expanded(wrapper, id)).toBe('true')
      expect(wrapper.find(`#${id}-summary`).exists()).toBe(false)
      await wrapper.find(`#${id}-toggle`).trigger('click')
      expect(expanded(wrapper, id)).toBe('false')
      expect(wrapper.find(`#${id}-body`).exists()).toBe(false)
    }
    const summary = (id: string) => wrapper.find(`#${id}-summary`).text().replace(/\s+/g, ' ')
    expect(summary('requests-served')).toBe('1,234 · from the cache 1,000 · from CollectionSpace 234')
    expect(summary('requests-unserved')).toBe('4 · most: cspace error 3')
    expect(summary('requests-days')).toBe('2 days · 1,234 served · 4 unserved · newest 2026-10-12')
    expect(summary('requests-top')).toContain('top: 0f1e2d3c')
    expect(summary('requests-top')).toContain('Medium · 12 requests')
    expect(summary('requests-sites')).toBe('most from portal.example.edu (48%) · 3 sites · no referring site 40% · not recorded 3%')
    expect(summary('requests-clients')).toBe('2 clients · browsers 65% · crawlers 32% · scripts 0%')
    expect(summary('requests-lines')).toBe('2 requests in this range · newest 2026-10-12 17:03:00 UTC')
    expect(wrapper.find('#requests-table').exists()).toBe(false)
    wrapper.unmount()
  })

  it('says how many requests match the filters while the table is collapsed', async () => {
    const wrapper = await open()
    ;(wrapper.vm as unknown as {outcome: string}).outcome = 'served'
    await flushPromises()
    await wrapper.find('#requests-lines-toggle').trigger('click')
    expect(wrapper.find('#requests-lines-summary').text()).toBe('1 request matches the filters · newest 2026-10-12 17:00:00 UTC')
    wrapper.unmount()
  })

  it('remembers the other panes in this browser, but not Served, Unserved and By day', async () => {
    let wrapper = await open()
    await wrapper.find('#requests-top-toggle').trigger('click')
    await wrapper.find('#requests-days-toggle').trigger('click')
    expect(window.localStorage.getItem('serena.pane.top')).toBe('false')
    expect(window.localStorage.getItem('serena.pane.days')).toBeNull()
    wrapper.unmount()
    forgetPanes() // as if the page were loaded again
    wrapper = await open()
    expect(expanded(wrapper, 'requests-top')).toBe('false')
    expect(expanded(wrapper, 'requests-days')).toBe('false') // collapsed again, as each time the page opens
    expect(expanded(wrapper, 'requests-lines')).toBe('true')
    wrapper.unmount()
  })

  it('collapses them again each time the page is shown, but a new range or Refresh leaves them', async () => {
    const wrapper = await open()
    await wrapper.find('#requests-days-toggle').trigger('click')
    await wrapper.find('#requests-refresh').trigger('click')
    await flushPromises()
    expect(expanded(wrapper, 'requests-days')).toBe('true')
    collapseOnOpen() // what the page does when it's shown again
    await flushPromises()
    expect(expanded(wrapper, 'requests-days')).toBe('false')
    wrapper.unmount()
  })

  it('opens and collapses every pane at once, the two counts cards too', async () => {
    const wrapper = await open()
    const all = wrapper.find('#requests-panes-all')
    expect(all.text()).toBe('Expand all') // the counts cards start collapsed
    await all.trigger('click')
    expect(all.text()).toBe('Collapse all')
    expect(wrapper.find('#cache-counts-toggle').attributes('aria-expanded')).toBe('true')
    expect(wrapper.find('#origin-counts-toggle').attributes('aria-expanded')).toBe('true')
    await all.trigger('click')
    expect(all.text()).toBe('Expand all')
    for (const id of PANE_IDS) {
      expect(expanded(wrapper, id)).toBe('false')
    }
    expect(wrapper.find('#cache-counts-toggle').attributes('aria-expanded')).toBe('false')
    wrapper.unmount()
  })
})

describe('the panes\' store', () => {
  it('still opens and collapses without storage', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('no storage')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('no storage')
    })
    expect(isOpen('top')).toBe(true)
    expect(isOpen('cacheCounts')).toBe(false)
    setOpen('top', false)
    expect(isOpen('top')).toBe(false)
    expect(allOpen()).toBe(false)
  })
})
