import {flushPromises, mount} from '@vue/test-utils'
import {describe, expect, it} from 'vitest'
import {createMemoryHistory, createRouter} from 'vue-router'
import {fakeApi} from './fake'
import {routes} from '@/router'
import Requests from '@/views/Requests.vue'

// The cspace error dialog (MON-74). Synthetic CSIDs, hosts and IDs only.
const BLOB = '0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b'
const MEDIA = '1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d'
const PATH = `/pahma/imageserver/blobs/${BLOB}/derivatives/Medium/content`
const DETAILS = {
  request_id: 'Root=1-67a1b2c3-0123456789abcdef01234567', referrer: 'https://portal.example.edu', client: 'Safari',
  route: 'apache', build: '2026-12-09.1', task: '0a1b2c3d4e5f', cspace_step: 'file', cspace_status: '500',
  cspace_seconds: '0.412', cspace_type: 'text/html', cspace_length: '2312',
  cspace_first_line: 'HTTP Status 500 - Internal Server Error', cspace_print: '7c41e09a', media: MEDIA,
  failed_at: '2026-10-12T16:55:10Z'
}
const failed = {at: '2026-10-12T16:55:10.000+00:00', outcome: 'unserved', reason: 'cspace_error', path: PATH,
  kind: 'image', cache: '', signed: false, details: DETAILS}
const fromMemory = {...failed, at: '2026-10-12T16:57:41.000+00:00', details: {...DETAILS, remembered: 'true',
  referrer: undefined, client: 'Googlebot', route: 'direct'}}
const thumbnail = {at: '2026-10-12T16:20:00.000+00:00', outcome: 'served', reason: '', kind: 'image', cache: 'miss',
  signed: false, path: `/pahma/imageserver/blobs/${BLOB}/derivatives/Thumbnail/content`}
const REPORT = {
  range: '24h', start: '2026-10-11T18:00:00+00:00', end: '2026-10-12T18:00:00+00:00', max_lines: 10000,
  truncated: false, days: [], top_paths: [], sizes: ['Thumbnail', 'Small', 'Medium', 'FullHD', 'OriginalJpeg', 'original'],
  served_by_size: [], served_by_cache: {hit: 0, miss: 1}, lines: [fromMemory, failed, thumbnail],
  read_at: '2026-10-12T18:00:00+00:00', try_again_in: null
}
const CHECK = `/museums/pahma/requests/cspace-check?${new URLSearchParams({path: PATH})}`

async function open() {
  const router = createRouter({history: createMemoryHistory('/admin/'), routes})
  await router.push('/pahma/requests')
  const wrapper = mount(Requests as never, {global: {plugins: [router]}, attachTo: document.body})
  await flushPromises()
  return wrapper
}

const dialog = () => document.querySelector('#cspace-error-dialog')
const text = (selector: string) => document.querySelector(selector)?.textContent?.replace(/\s+/g, ' ') || ''

describe('the cspace error dialog', () => {
  it('opens from the Reason column and says what CollectionSpace answered and where the request came from', async () => {
    fakeApi({'GET /museums/pahma/requests?range=24h': {body: REPORT}})
    const wrapper = await open()
    const links = wrapper.findAll('#requests-table .cspace-error-link')
    expect(links.map(l => l.text())).toEqual(['cspace error', 'cspace error'])
    await links[1].trigger('click') // the older line: the request that asked CollectionSpace
    await flushPromises()
    expect(dialog()).not.toBeNull()
    const answer = text('#cspace-error-answer')
    expect(answer).toContain(`GET /cspace-services/media/${MEDIA}/blob/derivatives/Medium/content`)
    expect(answer).toContain('500 Internal Server Error, after 0.412 s')
    expect(answer).toContain('text/html, 2,312 bytes')
    expect(answer).toContain('7c41e09a · seen once in the last 24 hours')
    expect(answer).toContain('2026-10-12 17:05:10 UTC') // remembered for 10 minutes
    expect(answer).toContain('(1 in this list)')
    const request = text('#cspace-error-request')
    expect(request).toContain('https://portal.example.edu')
    expect(request).toContain('A museum\'s Apache host')
    expect(request).toContain('web task 0a1b2c3d4e5f, build 2026-12-09.1')
    const around = text('#cspace-error-around')
    expect(around).toContain('Thumbnail: served 16:20:00 (fetched from CollectionSpace)')
    expect(around).toContain('This Media record: 2 in the last 24 hours (1 asked, 1 from memory)')
    ;(document.querySelector('#cspace-error-dismiss') as HTMLElement).click()
    await flushPromises()
    wrapper.unmount()
  })

  it('a remembered failure opens the request that failed', async () => {
    fakeApi({'GET /museums/pahma/requests?range=24h': {body: REPORT}})
    const wrapper = await open()
    await wrapper.findAll('#requests-table .cspace-error-link')[0].trigger('click')
    await flushPromises()
    expect(text('#cspace-error-intro')).toContain('Serena didn\'t ask CollectionSpace this time')
    expect(text('#cspace-error-request')).toContain('No referring site')
    ;(document.querySelector('#cspace-error-first') as HTMLElement).click()
    await flushPromises()
    expect(text('#cspace-error-intro')).toContain('Serena asked CollectionSpace for this file')
    ;(document.querySelector('#cspace-error-dismiss') as HTMLElement).click()
    await flushPromises()
    wrapper.unmount()
  })

  it('an error logged before the details says so, and guesses nothing', async () => {
    // In AWS such a line's details hold only the web task, from its log stream.
    const older = {...failed, at: '2026-10-12T15:00:00.000+00:00', details: {task: '9f8e7d6c5b4a'}}
    fakeApi({'GET /museums/pahma/requests?range=24h': {body: {...REPORT, lines: [...REPORT.lines, older]}}})
    const wrapper = await open()
    const links = wrapper.findAll('#requests-table .cspace-error-link')
    expect(links).toHaveLength(3)
    await links[2].trigger('click')
    await flushPromises()
    expect(text('#cspace-error-dialog .v-card-title')).toContain('logged before the details')
    expect(text('#cspace-error-intro')).toContain('logged before Serena began recording what CollectionSpace answered')
    expect(document.querySelector('#cspace-error-answer')).toBeNull()
    const request = text('#cspace-error-request')
    expect(request).toContain('web task 9f8e7d6c5b4a')
    for (const guess of ['Linked from', 'Client', 'Came in through', 'Serena\'s own address']) {
      expect(request).not.toContain(guess)
    }
    expect(document.querySelector('#cspace-error-check')).not.toBeNull()
    ;(document.querySelector('#cspace-error-dismiss') as HTMLElement).click()
    await flushPromises()
    wrapper.unmount()
  })

  it('checks with CollectionSpace now, and says what it found', async () => {
    const sizes = REPORT.sizes.map(size => ({size, status: size === 'Medium' ? 500 : 200, type: 'image/jpeg', length: 10}))
    const calls = fakeApi({
      'GET /museums/pahma/requests?range=24h': {body: REPORT},
      [`GET ${CHECK}`]: {body: {blob_csid: BLOB, media_csid: MEDIA, kind: 'image',
        media: {status: 200, state: 'exists', updated_at: '2026-10-01T12:00:00Z'}, blob: {status: 200}, sizes,
        failing: ['Medium'], verdict: 'some_fail', checked_at: '2026-10-12T18:01:00+00:00'}}
    })
    const wrapper = await open()
    await wrapper.findAll('#requests-table .cspace-error-link')[1].trigger('click')
    await flushPromises()
    ;(document.querySelector('#cspace-error-check') as HTMLElement).click()
    await flushPromises()
    expect(calls.map(c => c.path)).toContain(CHECK)
    const live = text('#cspace-error-live')
    expect(live).toContain('Only Medium still fails, and the other sizes answer')
    expect(live).toContain('exists, not deleted; changed 2026-10-01 12:00:00 UTC')
    expect(live).toContain('Medium 500')
    ;(document.querySelector('#cspace-error-dismiss') as HTMLElement).click()
    await flushPromises()
    wrapper.unmount()
  })

  it('says when CollectionSpace can\'t be reached', async () => {
    fakeApi({
      'GET /museums/pahma/requests?range=24h': {body: REPORT},
      [`GET ${CHECK}`]: {status: 503, body: {detail: 'CollectionSpace can\'t be reached right now, so nothing was checked. Try again in a minute.'}}
    })
    const wrapper = await open()
    await wrapper.findAll('#requests-table .cspace-error-link')[1].trigger('click')
    await flushPromises()
    ;(document.querySelector('#cspace-error-check') as HTMLElement).click()
    await flushPromises()
    expect(text('#cspace-error-live')).toContain('can\'t be reached right now')
    ;(document.querySelector('#cspace-error-dismiss') as HTMLElement).click()
    await flushPromises()
    wrapper.unmount()
  })
})
