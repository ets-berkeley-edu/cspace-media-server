import {flushPromises, mount} from '@vue/test-utils'
import {describe, expect, it, vi} from 'vitest'
import {createMemoryHistory, createRouter} from 'vue-router'
import {fakeApi} from './fake'
import {routes} from '@/router'
import LookUp from '@/views/LookUp.vue'
import Recalls from '@/views/Recalls.vue'

// Synthetic CSIDs only.
const MEDIA = '1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c50'
const BLOB = '0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a50'
const KEPT = {media_csid: MEDIA, blob_csids: [BLOB], by: 'admin', at: '2026-10-14T17:00:00+00:00', reason: 'a complaint',
  kept_by: 'pahma-2026-10-15-1', kept_on: '2026-10-15', identification_number: '2026.1.7'}
const PAGE = {
  days: 30, max_in_box: 12, max_in_file: 1000, active: [KEPT],
  ended: [{media_csid: 'other-media', at: '2026-10-15T10:40:00Z', by: 'refresh pahma-2026-10-15-1',
    action: 'recall_ended', details: {why: 'no longer listed as public'}}]
}
const SUMMARY = {
  records: [{media_csid: MEDIA, blob_csids: [BLOB], kind: 'image', served_today: true, recalled: false,
    source: 'serena', entered: [BLOB], identification_number: '2026.1.7', number_matches: 1, number_read: true, given_number: null}],
  not_found: [{csid: 'typo', why: 'number_not_found', message: 'Not found: no Media record has this identification number.'}],
  shared: []
}

async function at(path: string, component: unknown) {
  const router = createRouter({history: createMemoryHistory('/admin/'), routes})
  await router.push(path)
  const wrapper = mount(component as never, {global: {plugins: [router]}, attachTo: document.body})
  await flushPromises()
  return wrapper
}

/**
 * The confirm button is never disabled (October 14, 2026): pressed without a reason, it sends nothing, says why under
 * the Reason field and moves focus there.
 */
async function noReasonYet(button: HTMLButtonElement, reason: string) {
  expect(button.disabled).toBe(false)
  const before = (globalThis.fetch as unknown as {mock?: {calls: unknown[]}}).mock?.calls.length
  button.click()
  await flushPromises()
  expect(document.body.textContent).toContain('Give a reason first.')
  expect(document.activeElement?.id).toBe(reason.slice(1))
  expect((globalThis.fetch as unknown as {mock?: {calls: unknown[]}}).mock?.calls.length).toBe(before)
}

function type(selector: string, value: string) {
  const field = document.querySelector(selector) as HTMLInputElement | HTMLTextAreaElement
  field.value = value
  field.dispatchEvent(new Event('input'))
}

describe('the Recalls page', () => {
  it('lists recalls, and releases only one a refresh kept', async () => {
    const calls = fakeApi({
      'GET /museums/pahma/recalls': {body: PAGE},
      [`POST /museums/pahma/recalls/${MEDIA}/release`]: {body: {released: MEDIA}}
    })
    const wrapper = await at('/pahma/recalls', Recalls)
    expect(wrapper.find('#page-title').text()).toBe('PAHMA Recalls')
    expect(wrapper.find('#active-recalls').text()).toContain('Still public in CollectionSpace')
    expect(wrapper.find('#ended-recalls').text()).toContain('Ended by refresh pahma-2026-10-15-1')
    expect(wrapper.find('#ended-recalls a.refresh-link').attributes('href')).toBe('/admin/pahma/refreshes/pahma-2026-10-15-1')
    expect(wrapper.find('#ended-recalls').text()).toContain('Serena') // a refresh's own entries are by Serena
    expect(wrapper.find('#active-recalls a.refresh-link').text()).toBe('pahma-2026-10-15-1') // kept by (D157)
    await wrapper.find('#active-recalls .release').trigger('click')
    await flushPromises()
    const confirm = () => document.querySelector('#release-confirm') as HTMLButtonElement
    await noReasonYet(confirm(), '#release-reason')
    type('#release-reason', 'CollectionSpace is right')
    await flushPromises()
    confirm().click()
    await vi.waitFor(() => expect(calls.some(c => c.path.endsWith('/release'))).toBe(true))
    expect(calls.find(c => c.path.endsWith('/release'))?.body).toEqual({reason: 'CollectionSpace is right'})
    wrapper.unmount()
  })

  it('cancels a recall no refresh has decided yet, and shows a cancelled one under Ended (D148)', async () => {
    const waiting = {...KEPT, kept_by: null, kept_on: null}
    const page = {...PAGE, active: [waiting], ended: [...PAGE.ended, {media_csid: 'third-media', at: '2026-10-15T11:00:00Z',
      by: 'admin', action: 'recall_cancel', details: {reason: 'wrong CSID'}}]}
    const calls = fakeApi({
      'GET /museums/pahma/recalls': {body: page},
      [`POST /museums/pahma/recalls/${MEDIA}/cancel`]: {body: {cancelled: MEDIA}}
    })
    const wrapper = await at('/pahma/recalls', Recalls)
    expect(wrapper.find('#active-recalls').text()).toContain('Waiting for a later refresh')
    expect(wrapper.find('#active-recalls .release').exists()).toBe(false)
    expect(wrapper.find('#ended-recalls').text()).toContain('Cancelled')
    await wrapper.find('#active-recalls .cancel-recall').trigger('click')
    await flushPromises()
    const confirm = () => document.querySelector('#cancel-confirm') as HTMLButtonElement
    await noReasonYet(confirm(), '#cancel-reason')
    type('#cancel-reason', 'wrong CSID')
    await flushPromises()
    confirm().click()
    await vi.waitFor(() => expect(calls.some(c => c.path.endsWith('/cancel'))).toBe(true))
    expect(calls.find(c => c.path.endsWith('/cancel'))?.body).toEqual({reason: 'wrong CSID'})
    wrapper.unmount()
  })

  it('previews the recall before it recalls anything', async () => {
    const calls = fakeApi({
      'GET /museums/pahma/recalls': {body: {...PAGE, active: []}},
      'POST /museums/pahma/recalls/summary': {body: SUMMARY},
      'POST /museums/pahma/recalls': {body: {...SUMMARY, recalled: [MEDIA], recalled_meanwhile: []}}
    })
    const wrapper = await at('/pahma/recalls', Recalls)
    await wrapper.find('#recall').trigger('click')
    await flushPromises()
    type('#recall-csids', Array.from({length: 13}, (_, n) => `csid-${n}`).join('\n'))
    await flushPromises();
    (document.querySelector('#recall-summarize') as HTMLButtonElement).click()
    await vi.waitFor(() => expect(document.body.textContent).toContain('More than 12 Media records: use a text file instead.'))
    expect(calls.filter(c => c.method === 'POST')).toHaveLength(0)
    // A pasted URL is cut down to its CSID at once (October 14, 2026); its PDF link suffix never stays in the box.
    type('#recall-csids', `https://example.edu/pahma/imageserver/blobs/${BLOB}/derivatives/Medium/content?x=1\ntypo`)
    document.querySelector('#recall-csids')?.dispatchEvent(new Event('paste', {bubbles: true}))
    await new Promise(resolve => setTimeout(resolve))
    await flushPromises()
    expect((document.querySelector('#recall-csids') as HTMLTextAreaElement).value).toBe(`${BLOB}\ntypo`);
    (document.querySelector('#recall-summarize') as HTMLButtonElement).click()
    await vi.waitFor(() => expect(document.querySelector('#recall-summary')).not.toBeNull())
    expect(document.querySelector('#recall-summary')?.textContent).toContain('1a2b3c4d…3b4c50') // shortened (D154)
    expect(document.querySelector(`#recall-summary a[title^="Media look up: ${MEDIA}"]`)).not.toBeNull() // whole on hover
    expect(document.querySelector('#recall-summary [aria-label="Copy Media CSID"]')).not.toBeNull()
    expect(document.querySelector('#recall-not-found')?.textContent).toContain('Not found: no Media record has this identification number.')
    // "You gave": the path the CSID came from, shortened, with ⧉ (October 14, 2026).
    expect(document.querySelector('#recall-summary')?.textContent).toContain('/pahma/imageserver/blobs/0…Medium/content')
    const thumbnail = document.querySelector('#recall-summary img') as HTMLImageElement
    expect(thumbnail.getAttribute('src')).toBe(`/admin/v1/museums/pahma/media/${MEDIA}/preview?size=thumbnail`)
    const confirm = () => document.querySelector('#recall-confirm') as HTMLButtonElement
    expect(confirm().textContent).toContain('Recall 1 Media record')
    await noReasonYet(confirm(), '#recall-reason')
    type('#recall-reason', 'A complaint from a community')
    await flushPromises()
    confirm().click()
    await vi.waitFor(() => expect(calls.some(c => c.method === 'POST' && c.path === '/museums/pahma/recalls')).toBe(true))
    expect(calls.find(c => c.path === '/museums/pahma/recalls' && c.method === 'POST')?.body).toEqual(
      {text: `${BLOB}\ntypo`, reason: 'A complaint from a community', numbers: [], to_recall: [MEDIA]})
    // The page says what the recall did (MON-118).
    await vi.waitFor(() => expect(wrapper.find('#recall-note').text()).toContain('Recalled 1 Media record. 1 entry you gave wasn\'t recalled.'))
    wrapper.unmount()
  })

  it('says staff still see a recalled image, only at a museum whose portal shows them (MON-129)', async () => {
    for (const staff of [true, false]) {
      fakeApi({
        'GET /museums/pahma/recalls': {body: {...PAGE, staff_images: staff}},
        'POST /museums/pahma/recalls/summary': {body: SUMMARY}
      })
      const wrapper = await at('/pahma/recalls', Recalls)
      expect(wrapper.text()).toContain('to the public at once')
      expect(wrapper.find('#recalls-staff').exists()).toBe(staff)
      await wrapper.find('#recall').trigger('click')
      await flushPromises()
      type('#recall-csids', BLOB)
      await flushPromises();
      (document.querySelector('#recall-summarize') as HTMLButtonElement).click()
      await vi.waitFor(() => expect(document.querySelector('#recall-summary')).not.toBeNull())
      const note = document.querySelector('#recall-staff')?.textContent?.replace(/\s+/g, ' ')
      if (staff) {
        expect(note).toContain('This hides it from the public only.')
      } else {
        expect(note).toBeUndefined()
      }
      wrapper.unmount()
      document.body.innerHTML = ''
    }
  })

  it('shades the buttons at the right edge while columns pass beneath, also when a column widens (MON-117)', async () => {
    const changed: ((entries: unknown[]) => void)[] = []
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: (entries: unknown[]) => void) { changed.push(callback) }
      observe() {}
      unobserve() {}
      disconnect() {}
    })
    fakeApi({'GET /museums/pahma/recalls': {body: PAGE}})
    const wrapper = await at('/pahma/recalls', Recalls)
    const table = wrapper.find('#active-recalls')
    const wrap = table.find('.v-table__wrapper').element
    const width = (name: string, value: number) => Object.defineProperty(wrap, name, {value, configurable: true})
    expect(table.classes()).not.toContain('scrolled-under')
    width('clientWidth', 500)
    width('scrollWidth', 600)
    changed.forEach(callback => callback([])) // no scrolling, no new window size: the table itself got wider
    expect(table.classes()).toContain('scrolled-under')
    wrap.scrollLeft = 100
    await table.find('.v-table__wrapper').trigger('scroll')
    expect(table.classes()).not.toContain('scrolled-under')
    wrapper.unmount()
  })
})

describe('Media look up', () => {
  const CS = {state: 'exists', media_csid: MEDIA, blob_csid: BLOB, identification_number: '9-12345',
    updated_at: '2026-10-16T06:20:00.000Z',
    changed_since_refresh: true, fields: [{label: 'Approved for web', value: 'No'}],
    next: 'The Media record changed in CollectionSpace after the last refresh.'}
  const ITEM = {blob_csid: BLOB, media_csid: MEDIA, kind: 'image', access: 'public',
    steps: [{check: 'In the ETL list', outcome: 'Listed.', ok: true},
      {check: 'Recall', outcome: 'Recalled by admin at 2026-10-15T06:02:15+00:00: Testing.', ok: false}],
    sizes: [{size: 'Thumbnail', served: false, reason: 'recalled', verdict: 'not served', stored: null},
      {size: 'Medium', served: false, reason: 'recalled', verdict: 'not served',
        stored: {fetched_at: '2026-10-15T05:48:00Z', last_served: '2026-10-15T05:59:30Z', size: 98304, content_type: 'image/jpeg'}}],
    cspace: CS}
  const RESULT = {input: MEDIA, refused: null,
    refresh: {refresh_id: 'pahma-2026-10-15-1', refresh_date: '2026-10-15', started_at: '2026-10-15T10:01:00+00:00'},
    items: [ITEM]}

  it('shows the verdict, the sizes, and the file in Serena beside CollectionSpace (layout C)', async () => {
    const calls = fakeApi({[`GET /museums/pahma/lookup?q=${MEDIA}`]: {body: RESULT}})
    const wrapper = await at('/pahma/lookup', LookUp)
    expect(wrapper.find('#page-title').text()).toBe('PAHMA Media look up')
    await wrapper.find('#lookup-input').setValue(MEDIA)
    await wrapper.find('form').trigger('submit')
    await vi.waitFor(() => expect(calls.map(c => c.path)).toEqual([`/museums/pahma/lookup?q=${MEDIA}`]))
    await flushPromises()
    expect(wrapper.find('#lookup-verdict').text()).toContain('Not served: recalled')
    expect(wrapper.find('#lookup-heading').text()).toContain('Media 9-12345') // D153
    expect(wrapper.find('#lookup-heading').text()).toContain(`Media CSID ${MEDIA}`)
    // Shown whole: one click selects it, and no ⧉ (October 14, 2026, replacing D165).
    expect(wrapper.find('#lookup-heading .copy-button').exists()).toBe(false)
    expect(wrapper.findAll('#lookup-heading .sel-all').map(s => s.text())).toEqual(['9-12345', MEDIA])
    // The sizes fold away under a line that says what they'd say; closed, since they don't differ (October 14, 2026).
    expect(wrapper.find('#lookup-sizes-box summary').text()).toBe('Sizes (2): none served (recalled) · cached: Medium')
    expect(wrapper.find('#lookup-sizes-box').attributes('open')).toBeUndefined()
    await wrapper.find('#lookup-sizes .size-link').trigger('click') // a size opens its file, without "Media look up"
    await flushPromises()
    expect(document.querySelector('#file-dialog img')?.getAttribute('src')).toBe(`/admin/v1/museums/pahma/blobs/${BLOB}/preview?size=Thumbnail`)
    expect(document.querySelector('#file-dialog-lookup')).toBeNull()
    ;(document.querySelector('#file-dialog-dismiss') as HTMLElement).click()
    await flushPromises()
    expect(wrapper.find('#lookup-sync').text()).toBe('⚠ (1 difference: As of)') // D162
    expect(wrapper.find('#lookup-next').text()).toContain('Open Recalls')
    expect(wrapper.find('#lookup-sizes').text()).toContain('image/jpeg, 96 KB')
    expect(wrapper.find('#lookup-sizes').text()).toContain('2026-10-15 05:59:30 UTC') // last served
    expect(wrapper.find('#serena-preview').attributes('src')).toBe(`/admin/v1/museums/pahma/blobs/${BLOB}/preview?size=Medium`)
    expect(wrapper.find('#cspace-preview').attributes('src')).toBe(`/admin/v1/museums/pahma/media/${MEDIA}/preview?size=full&source=cspace`)
    expect(wrapper.find('#cspace-details').text()).toContain('Approved for web')
    const compare = wrapper.find('#lookup-compare')
    expect(compare.findAll('tr.differs').map(r => r.find('th').text().replace(/\s+/g, ' '))).toEqual(['As of differs'])
    expect(wrapper.find('#lookup-next-refresh').text()).toContain('changed in CollectionSpace after the last refresh')
    wrapper.unmount()
  })

  it('says a remembered fetch failure holds a size back, and until when (MON-64)', async () => {
    const failure = {failed_at: '2026-12-07T19:12:57Z', until: '2026-12-07T19:22:57Z'}
    const failed = {size: 'original', served: false, reason: 'cspace_error', verdict: 'not served: the last fetch failed',
      stored: null, fetch_failure: failure}
    const listed = {...ITEM, kind: 'audio', steps: ITEM.steps.slice(0, 1), cspace: {...CS, changed_since_refresh: false}}
    fakeApi({[`GET /museums/pahma/lookup?q=${BLOB}`]: {body: {...RESULT, input: BLOB, items: [{...listed, sizes: [failed]}]}}})
    const wrapper = await at(`/pahma/lookup?q=${BLOB}`, LookUp)
    expect(wrapper.find('#lookup-verdict').text()).toContain('Not served: cspace error')
    expect(wrapper.find('#lookup-verdict').text()).toContain('Serena\'s last fetch of the original size failed at 2026-12-07 19:12:57 UTC')
    expect(wrapper.find('#lookup-next').text()).toBe('Serena asks CollectionSpace again for a request after 2026-12-07 19:22:57 UTC. Past requests shows the failed request.')
    expect(wrapper.find('#lookup-sizes').text()).toContain('cspace error, until 2026-12-07 19:22:57 UTC')
    expect(wrapper.text()).not.toContain('Serena has no copy yet')
    wrapper.unmount()

    // One size failed, the others served: served, with the size that isn't.
    fakeApi({[`GET /museums/pahma/lookup?q=${BLOB}`]: {body: {...RESULT, input: BLOB, items: [{...listed, kind: 'image',
      sizes: [{size: 'Thumbnail', served: true, reason: null, verdict: 'served: would be fetched on the next request', stored: null},
        {...failed, size: 'Medium', reason: 'wrong_content_type'}]}]}}})
    const mixed = await at(`/pahma/lookup?q=${BLOB}`, LookUp)
    expect(mixed.find('#lookup-verdict').text()).toContain('Served, but a fetch failed')
    expect(mixed.find('#lookup-verdict').text()).toContain('Serena\'s last fetch of Medium failed (wrong content type)')
    expect(mixed.find('#lookup-next').text()).toBe('Serena asks CollectionSpace again for a request after 2026-12-07 19:22:57 UTC.')
    mixed.unmount()
  })

  it('looks up its ?q=, and says when CollectionSpace can\'t be reached', async () => {
    fakeApi({[`GET /museums/pahma/lookup?q=${BLOB}`]: {body: {...RESULT, input: BLOB,
      items: [{...ITEM, steps: ITEM.steps.slice(0, 1), sizes: [{...ITEM.sizes[0], served: true, reason: null}],
        cspace: {state: 'unavailable'}}]}}})
    const wrapper = await at(`/pahma/lookup?q=${BLOB}`, LookUp)
    expect(wrapper.find('#lookup-verdict').text()).toContain('Served')
    expect(wrapper.find('#lookup-cspace-down').exists()).toBe(true)
    expect(wrapper.find('#lookup-compare').exists()).toBe(false)
    expect(wrapper.find('#lookup-heading').text()).toBe(`Media ${MEDIA}`) // no identification number to show (D153)
    wrapper.unmount()
  })

  it('says once that an unknown CSID is nowhere, with no sizes, and that an identification number isn\'t a CSID', async () => {
    const asked = 'ffffffff-ffff-4fff-8fff' // in CollectionSpace's form, but no record has it (MON-116: SERENA-TEST-045 isn't a CSID)
    const either = 'CollectionSpace has no Blob or Media record with this CSID either.'
    fakeApi({[`GET /museums/pahma/lookup?q=${asked}`]: {body: {...RESULT, input: asked, items: [{
      blob_csid: asked, media_csid: null, kind: null, access: null,
      steps: [{check: 'In the ETL list', outcome: 'Not in the ETL list of the last ETL list update.', ok: false}],
      sizes: ['original', 'Thumbnail'].map(size => ({size, served: false, reason: 'not_listed', verdict: 'not served', stored: null})),
      cspace: {state: 'gone', next: either}}]}}})
    const wrapper = await at(`/pahma/lookup?q=${asked}`, LookUp)
    expect(wrapper.find('#lookup-verdict').text()).toContain('Not served: not in the ETL list')
    expect(wrapper.find('#lookup-next').text()).toContain('not an identification number')
    expect(wrapper.find('#lookup-next-refresh').text()).toBe(either)
    expect(wrapper.text().split(either)).toHaveLength(2) // once
    expect(wrapper.text()).not.toContain('What the next refresh will do')
    expect(wrapper.text()).not.toContain('These are the Media record\'s fields only')
    expect(wrapper.find('#lookup-sizes-box').exists()).toBe(false)
    expect(wrapper.find('.stamps').exists()).toBe(false)
    expect(wrapper.find('#lookup-heading').exists()).toBe(false)
    wrapper.unmount()
  })

  it('doesn\'t repeat what the next refresh will do under the verdict', async () => {
    const next = 'CollectionSpace has it, but the ETL\'s rules left it out of the ETL list.'
    fakeApi({[`GET /museums/pahma/lookup?q=${BLOB}`]: {body: {...RESULT, input: BLOB, items: [{...ITEM,
      media_csid: null, kind: null, access: null, steps: ITEM.steps.slice(0, 1),
      sizes: ITEM.sizes.map(s => ({...s, reason: 'not_listed'})),
      cspace: {...CS, changed_since_refresh: false, next}}]}}})
    const wrapper = await at(`/pahma/lookup?q=${BLOB}`, LookUp)
    expect(wrapper.find('#lookup-next-refresh').text()).toBe(`What the next refresh will do: ${next}`)
    expect(wrapper.text().split(next)).toHaveLength(2)
    expect(wrapper.find('#lookup-next').text()).toBe('Check the record in CollectionSpace: a change there shows here after the next refresh.')
    expect(wrapper.find('#lookup-sizes-box').exists()).toBe(true) // a cached copy: the sizes are kept
    expect(wrapper.text()).toContain('These are the Media record\'s fields only')
    wrapper.unmount()
  })
})

describe('the file dialogs', () => {
  it('opens a recall\'s CSIDs, with Media look up', async () => {
    fakeApi({'GET /museums/pahma/recalls': {body: PAGE}, [`GET /museums/pahma/lookup?q=${MEDIA}`]: {body: {
      input: MEDIA, refused: null, refresh: null, items: []}}})
    const wrapper = await at('/pahma/recalls', Recalls)
    expect(wrapper.find('#active-recalls').text()).toContain('2026.1.7') // its identification number (October 14)
    await wrapper.find('#active-recalls .row-expand').trigger('click') // ▸ shows its CSIDs
    await flushPromises()
    expect(wrapper.find('#active-recalls .row-expand').attributes('aria-expanded')).toBe('true')
    // Whole, as plain text selected with one click, each followed by "View file"; no ⧉ (October 14, 2026).
    expect(wrapper.findAll('#active-recalls .row-detail .sel-all').map(l => l.text())).toEqual([MEDIA, BLOB])
    expect(wrapper.findAll('#active-recalls .row-detail .copy-button')).toHaveLength(0)
    const links = wrapper.findAll('#active-recalls .view-file')
    expect(links.map(l => l.text())).toEqual(['View file', 'View file'])
    await links[1].trigger('click')
    await flushPromises()
    const dialog = document.querySelector('#file-dialog')
    expect(dialog?.textContent).toContain(BLOB)
    expect(dialog?.querySelector('img')?.getAttribute('src')).toBe(`/admin/v1/museums/pahma/blobs/${BLOB}/preview?size=full`)
    ;(document.querySelector('#file-dialog-dismiss') as HTMLElement).click()
    await flushPromises()
    expect(document.querySelector('#file-dialog')).toBeNull()
    wrapper.unmount()
  })
})
