import {flushPromises, mount} from '@vue/test-utils'
import {describe, expect, it, vi} from 'vitest'
import {createMemoryHistory, createRouter} from 'vue-router'
import {fakeApi} from './fake'
import type {RecallSummary, SharedRecord} from '@/api'
import {confirmBody, nextSort, rowsOf, sorted, undecidedOf} from '@/recallList'
import {routes} from '@/router'
import AuditLog from '@/views/AuditLog.vue'
import Recalls from '@/views/Recalls.vue'
import {csidsOfText, detailLines, entriesOf} from '@/words'

// Synthetic CSIDs and numbers only.
const MEDIA = '1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c50'
const BLOB = '0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a50'
const SHARED = [0, 1, 2, 3, 4].map(n => `2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6${n}`)
const PAGE = {days: 30, max_in_box: 12, max_in_file: 1000, active: [], ended: []}

const record = (n: number, more: Partial<SharedRecord> = {}): SharedRecord => ({
  media_csid: SHARED[n], blob_csids: [`3c4d5e6f-7a8b-4c9d-8e1f-2a3b4c5d6e7${n}`], title: `Title ${n}`, updated_at: null,
  kind: 'image', served_today: n === 0, recalled: false, in_list: false, ...more})
const ONE = {media_csid: MEDIA, blob_csids: [BLOB], kind: 'image', served_today: true, recalled: false,
  source: 'serena' as const, entered: ['1-55479'], identification_number: '1-55479', number_matches: 1, number_read: true,
  given_number: '1-55479'}
const SUMMARY: RecallSummary = {
  records: [ONE],
  not_found: [{csid: '1-99999', why: 'number_not_found', message: 'Not found: no Media record has this identification number.'}],
  shared: [{number: '3-23071', matches: 5, records: [record(0), record(1), record(2, {recalled: true}), record(3), record(4)]}]
}

describe('the recall form\'s list (MON-118)', () => {
  it('reads a line as one number unless it holds a CSID or a path', () => {
    expect(entriesOf('4-8454, 4-9029\n  MH 380/2 \r\n\n1-5\t1-6')).toEqual(['4-8454, 4-9029', 'MH 380/2', '1-5', '1-6'])
    expect(entriesOf(`${MEDIA}, 1-5 ${BLOB}`)).toEqual([MEDIA, '1-5', BLOB])
    expect(csidsOfText(`4-8454, 4-9029\n/pahma/imageserver/blobs/${BLOB}/content ${MEDIA}`, 'pahma', {}))
      .toBe(`4-8454, 4-9029\n${BLOB}\n${MEDIA}`)
  })

  it('sorts numbers as people read them, then back to the list\'s order', () => {
    const rows = rowsOf({...SUMMARY, records: ['1-10', '1-9', '1-9'].map((number, n) => ({...ONE, media_csid: SHARED[n],
      identification_number: number}))}, new Set())
    const by = (sort: ReturnType<typeof nextSort>) => sorted(rows, sort).map(r => SHARED.indexOf(r.media_csid))
    const up = nextSort({key: null, desc: false}, 'number')
    expect(by(up)).toEqual([1, 2, 0])
    const down = nextSort(up, 'number')
    expect(by(down)).toEqual([0, 1, 2])
    expect(by(nextSort(down, 'number'))).toEqual([0, 1, 2])
    expect(nextSort(down, 'number').key).toBeNull()
  })

  it('sends what each number showed and what was chosen', () => {
    const picks = new Set([SHARED[1], SHARED[2]]) // the second is already recalled, so it can't be chosen
    expect(confirmBody('x', 'why', SUMMARY, picks)).toEqual({text: 'x', reason: 'why',
      numbers: [{number: '1-55479', shown: [MEDIA], chosen: [MEDIA]}, {number: '3-23071', shown: SHARED, chosen: [SHARED[1]]}],
      to_recall: [MEDIA, SHARED[1]]})
    const recalled = {...SUMMARY, records: [{...ONE, recalled: true}]}
    expect(confirmBody('x', 'why', recalled, picks).numbers[0]).toEqual({number: '1-55479', shown: [MEDIA], chosen: []})
    expect(undecidedOf(SUMMARY, picks)).toEqual([])
    expect(undecidedOf(SUMMARY, new Set())).toEqual(['3-23071'])
  })

  it('shows what wasn\'t recalled in the audit log', () => {
    expect(detailLines({entries: ['1-9: not found', '2-1: no file'], with_the_recall_of: '2 Media records'})).toEqual([
      {label: 'Not recalled', value: '', list: ['1-9: not found', '2-1: no file']}, {label: 'With the recall of', value: '2 Media records'}])
  })

  it('words a recall\'s details for people in the audit log', () => {
    const recalled = {blob_csids: [BLOB], chosen: 2, found_in: 'collectionspace', given_as: 'identification number',
      identification_number: '9-31207', reason: 'A complaint', records_with_number: 9}
    expect(detailLines(recalled)).toEqual([
      {label: 'Blob CSID', value: BLOB}, {label: 'Found in', value: 'CollectionSpace (not served that day)'},
      {label: 'Identification number', value: '9-31207 (given by the admin; 9 records have it, 2 chosen)'},
      {label: 'Reason', value: 'A complaint'}])
    const number = (more: object) => detailLines({...recalled, ...more}).find(l => l.label === 'Identification number')?.value
    expect(number({records_with_number: 1, chosen: 1})).toBe('9-31207 (given by the admin; 1 record has it)')
    expect(number({not_checked_again: true})).toBe(
      '9-31207 (given by the admin; 9 records have it, 2 chosen; not checked again when confirming)')
    // Given by its CSID, and with a replaced image's old Blob.
    expect(detailLines({blob_csids: [BLOB, MEDIA], found_in: 'serena', identification_number: '9-31207'})).toEqual([
      {label: 'Blob CSIDs', value: `${BLOB}, ${MEDIA}`}, {label: 'Found in', value: 'Serena'},
      {label: 'Identification number', value: '9-31207'}])
  })
})

describe('the Audit log\'s entries not recalled (MON-118)', () => {
  it('puts each on its own line, and those after the tenth under a click', async () => {
    const entries = Array.from({length: 12}, (_, n) => `1-${n}: not found`)
    fakeApi({'GET /museums/pahma/audit': {body: {days: 30, entries: [{at: '2026-12-22T17:25:38Z', admin: 'admin', museum: 'pahma',
      action: 'recall_not_recalled', target: '12 entries', details: {entries, reason: 'A complaint'}}]}}})
    const router = createRouter({history: createMemoryHistory('/admin/'), routes})
    await router.push('/pahma/audit')
    const wrapper = mount(AuditLog as never, {global: {plugins: [router]}})
    await vi.waitFor(() => expect(wrapper.find('.audit-details').exists()).toBe(true))
    expect(wrapper.findAll('.audit-details div.listed').map(d => d.text())).toEqual(entries.slice(0, 10))
    expect(wrapper.find('.audit-details summary').text()).toBe('2 more')
    expect(wrapper.findAll('.audit-details details div').map(d => d.text())).toEqual(entries.slice(10))
    wrapper.unmount()
  })
})

describe('the recall preview with a shared number (MON-118)', () => {
  const $ = <T extends HTMLElement = HTMLElement>(selector: string) => document.querySelector(selector) as T
  const rows = () => [...document.querySelectorAll<HTMLElement>('#recall-summary tbody tr[data-row]')].map(r => r.dataset.row)
  const visible = () => [...document.querySelectorAll<HTMLElement>('.choice-row input')]
    .filter(i => (i.closest('.choice-row') as HTMLElement).style.display !== 'none').length

  async function preview(answers: Record<string, {status?: number, body: unknown}> = {}) {
    const calls = fakeApi({
      'GET /museums/pahma/recalls': {body: PAGE},
      'POST /museums/pahma/recalls/summary': {body: SUMMARY},
      ...answers
    })
    const router = createRouter({history: createMemoryHistory('/admin/'), routes})
    await router.push('/pahma/recalls')
    const wrapper = mount(Recalls as never, {global: {plugins: [router]}, attachTo: document.body})
    await flushPromises()
    await wrapper.find('#recall').trigger('click')
    await flushPromises()
    type('#recall-csids', '3-23071\n1-55479\n1-99999')
    await flushPromises()
    $('#recall-summarize').click()
    await vi.waitFor(() => expect($('#recall-summary')).not.toBeNull())
    await flushPromises()
    return {wrapper, calls}
  }

  function type(selector: string, value: string) {
    const field = $<HTMLTextAreaElement>(selector)
    field.value = value
    field.dispatchEvent(new Event('input'))
  }

  it('lets the admin choose all, some or none, and keeps the box as it was left', async () => {
    const {wrapper} = await preview()
    expect(rows()).toEqual([MEDIA])
    expect($('#recall-undecided').textContent).toBe('Nothing chosen for 1 number: 3-23071')
    expect($('#recall-not-found').textContent).toContain('1 entry won\'t be recalled')
    expect($('#recall-wont-be').textContent).toContain('they\'ll be in the audit log')
    expect($('.choice legend').textContent).toContain('5 Media records have the identification number 3-23071')
    expect(visible()).toBe(3) // collapsed to its first three
    expect($('.choice').textContent).toContain('Show 2 more')
    expect($('.choice').textContent).toContain('already recalled')
    $('.choose-all').click()
    await flushPromises()
    expect(rows()).toEqual([MEDIA, SHARED[0], SHARED[1], SHARED[3], SHARED[4]]) // not the one already recalled
    expect($('.choice').textContent).toContain('4 of 4 chosen')
    expect($('.choice').textContent).toContain('2 of them chosen')
    expect($('#recall-undecided').textContent).toBe('')
    expect($('#recall-confirm').textContent).toContain('Recall 5 Media records')
    $('.disclose').click()
    await flushPromises()
    expect(visible()).toBe(5)
    expect($('.disclose').getAttribute('aria-expanded')).toBe('true')
    $('.choose-none').click()
    await flushPromises()
    expect(rows()).toEqual([MEDIA])
    $(`[aria-label="Recall ${SHARED[3]}"]`).click()
    await flushPromises()
    expect(rows()).toEqual([MEDIA, SHARED[3]])
    // Changing the list keeps what was typed, the choices and the open box.
    $('#recall-change').click()
    await flushPromises()
    expect($<HTMLTextAreaElement>('#recall-csids').value).toBe('3-23071\n1-55479\n1-99999')
    $('#recall-summarize').click()
    await vi.waitFor(() => expect(rows()).toEqual([MEDIA, SHARED[3]]))
    expect(visible()).toBe(5)
    wrapper.unmount()
  })

  it('links every CSID to Media look up in a new tab, and sorts by a heading', async () => {
    const {wrapper} = await preview()
    const link = $<HTMLAnchorElement>('.choice a')
    expect([link.getAttribute('href'), link.target, link.textContent]).toEqual([`/admin/pahma/lookup?q=${SHARED[0]}`, '_blank', SHARED[0]])
    $('.choose-all').click()
    await flushPromises()
    const heading = [...document.querySelectorAll<HTMLElement>('#recall-summary .sort')].find(b => b.textContent?.includes('Media CSID'))
    heading?.click()
    await flushPromises()
    heading?.click()
    await flushPromises()
    expect(heading?.closest('th')?.getAttribute('aria-sort')).toBe('descending')
    expect(rows()[0]).toBe(SHARED[4])
    wrapper.unmount()
  })

  it('can\'t confirm until a record is chosen when the numbers given are all shared', async () => {
    const {wrapper} = await preview({'POST /museums/pahma/recalls/summary': {body: {...SUMMARY, records: [], not_found: []}}})
    expect($<HTMLButtonElement>('#recall-confirm').disabled).toBe(true)
    expect($('#recall-confirm').textContent).toContain('Recall 0 Media records')
    expect($('#recall-summary').textContent).toContain('Nothing to recall yet: choose records above.')
    $(`[aria-label="Recall ${SHARED[1]}"]`).click()
    await flushPromises()
    expect($<HTMLButtonElement>('#recall-confirm').disabled).toBe(false)
    wrapper.unmount()
  })

  it('shows the new preview when CollectionSpace changed, keeping the reason and the choices still listed', async () => {
    const detail = 'CollectionSpace changed since your preview: 3-23071 now has 4 Media records. Check your choices, then recall again.'
    const now = {...SUMMARY, shared: [{number: '3-23071', matches: 4, records: [record(0), record(1), record(2), record(3)]}]}
    const {wrapper, calls} = await preview({'POST /museums/pahma/recalls': {status: 409, body: {detail, summary: now}}})
    for (const n of [1, 4]) {
      $('.disclose').click()
      await flushPromises()
      $(`[aria-label="Recall ${SHARED[n]}"]`).click()
      await flushPromises()
    }
    type('#recall-reason', 'A complaint')
    await flushPromises()
    $('#recall-confirm').click()
    await vi.waitFor(() => expect($('#recall-problem')?.textContent).toContain(detail))
    expect(calls.find(c => c.method === 'POST' && c.path === '/museums/pahma/recalls')?.body).toMatchObject(
      {reason: 'A complaint', to_recall: [MEDIA, SHARED[1], SHARED[4]]})
    expect(rows()).toEqual([MEDIA, SHARED[1]])
    expect($<HTMLTextAreaElement>('#recall-reason').value).toBe('A complaint')
    wrapper.unmount()
  })

  it('names the records recalled meanwhile', async () => {
    const {wrapper} = await preview({'POST /museums/pahma/recalls': {body: {...SUMMARY, recalled: [MEDIA],
      recalled_meanwhile: [{media_csid: SHARED[0], by: 'admin2'}]}}})
    $(`[aria-label="Recall ${SHARED[0]}"]`).click()
    await flushPromises()
    type('#recall-reason', 'A complaint')
    await flushPromises()
    $('#recall-confirm').click()
    await vi.waitFor(() => expect(wrapper.find('#recall-note').exists()).toBe(true))
    expect(wrapper.find('#recall-note').text()).toBe('Recalled 1 Media record. 1 more you chose was recalled meanwhile by '
      + 'admin2, so skipped (2b3c4d5e…4c5d60). 1 entry you gave wasn\'t recalled. Audit log')
    expect(wrapper.find('#recall-note a').attributes('href')).toBe('/admin/pahma/audit')
    wrapper.unmount()
  })
})
