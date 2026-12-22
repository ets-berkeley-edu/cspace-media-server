import {flushPromises, mount} from '@vue/test-utils'
import {describe, expect, it, vi} from 'vitest'
import {createMemoryHistory, createRouter} from 'vue-router'
import {fakeApi} from './fake'
import {routes} from '@/router'
import AuditLog from '@/views/AuditLog.vue'
import Refreshes from '@/views/Refreshes.vue'
import Settings from '@/views/Settings.vue'

const SETTINGS = {
  settings: [
    {name: 'delta_threshold_percent', group: 'check', label: 'Delta threshold (%)', value: 5, default: 5, changed: false,
      kind: 'number', min: 0.1, max: 100},
    {name: 'audit_retention_days', group: 'audit', label: 'How long the audit log is kept (days)', value: 90, default: 90,
      changed: false}
  ],
  audit_retention_choices: [{days: 90, entries_removed: 0}, {days: 183, entries_removed: 0}],
  placeholder: {blob_csid: '59a733dd-d641-4e1a-8552', upload_max_mb: 20, upload_max_side: 8000}
}
const RECORD = '3c4d5e6f-7081-4a92-8b3c-4d5e6f708192' // synthetic
const PLACEHOLDER_SETTING = {name: 'placeholder_image', group: 'placeholder', label: 'Placeholder image', value: null,
  default: null, changed: false, kind: 'placeholder'}
const PLACEHOLDER_URL = '/museums/pahma/settings/placeholder_image'

async function at(path: string, component: unknown) {
  const router = createRouter({history: createMemoryHistory('/admin/'), routes})
  await router.push(path)
  const wrapper = mount(component as never, {global: {plugins: [router]}, attachTo: document.body})
  await flushPromises()
  return wrapper
}

describe('where the placeholder image comes from (D166 to D172; MON-81, December 16, 2026, D329 to D333)', () => {
  const page = {...SETTINGS, settings: [...SETTINGS.settings, PLACEHOLDER_SETTING]}
  const having = (value: object, more: object = {}) =>
    ({...page, settings: [...SETTINGS.settings, {...PLACEHOLDER_SETTING, value, changed: true}], ...more})
  const UPLOADED = {source: 'upload', file_name: 'restricted.png', content_type: 'image/png', bytes: 2048, width: 2400,
    height: 1200, sha256: 'ab12', uploaded_at: '2026-12-16T20:00:00Z'}

  function type(selector: string, text: string) {
    const field = document.querySelector(selector) as HTMLInputElement
    field.value = text
    field.dispatchEvent(new Event('input'))
  }
  async function press(selector: string) {
    (document.querySelector(selector) as HTMLElement).click()
    await flushPromises()
  }
  async function pick(file: File) {
    const input = document.querySelector('#placeholder-file') as HTMLInputElement
    Object.defineProperty(input, 'files', {value: [file], configurable: true})
    input.dispatchEvent(new Event('change'))
    await flushPromises()
  }
  async function opened(answers: Record<string, {status?: number, body: unknown}>) {
    const calls = fakeApi({'GET /museums/pahma/settings': {body: page}, ...answers})
    const wrapper = await at('/pahma/settings', Settings)
    await wrapper.find('#setting-placeholder_image .change').trigger('click')
    await flushPromises()
    return {calls, wrapper}
  }

  it('is the generic picture until one is chosen, says why a record won\'t do, and warns about another Blob', async () => {
    const answers: Record<string, {status?: number, body: unknown}> = {
      'GET /museums/pahma/settings': {body: page},
      [`PUT ${PLACEHOLDER_URL}`]: {status: 422, body: {detail: 'CollectionSpace has no Media record with this CSID.'}}
    }
    const calls = fakeApi(answers)
    const wrapper = await at('/pahma/settings', Settings)
    expect(wrapper.find('#setting-placeholder_image').text()).toContain('none: the generic picture')
    expect(wrapper.find('#placeholder-help').text()).toContain('generic "Image restricted" picture')
    await wrapper.find('#setting-placeholder_image .change').trigger('click')
    await flushPromises()
    await press('#save-setting')
    expect(document.body.textContent).toContain('Give a Media CSID first.')
    type('#setting-value', ` ${RECORD} `)
    await flushPromises()
    await press('#save-setting')
    expect(document.body.textContent).toContain('Give a reason first.')
    type('#reason', 'PAHMA\'s own picture')
    await flushPromises()
    await press('#save-setting')
    await vi.waitFor(() => expect(document.body.textContent).toContain('CollectionSpace has no Media record with this CSID.'))
    expect(document.querySelector('#save-setting')).not.toBeNull() // the dialog stays open
    answers[`PUT ${PLACEHOLDER_URL}`] = {body: having({source: 'media', csid: RECORD, identification_number: 'P-1'},
      {warning: 'This Media record\'s Blob (x) isn\'t the one the ETL lists for the placeholder image (y).'})}
    await press('#save-setting')
    await vi.waitFor(() => expect(wrapper.find('#settings-warning').exists()).toBe(true))
    const sent = {source: 'media', csid: RECORD, reason: 'PAHMA\'s own picture'}
    expect(calls.filter(c => c.method === 'PUT').map(c => c.body)).toEqual([sent, sent])
    const row = wrapper.find('#setting-placeholder_image')
    expect(row.text()).toContain('Media record')
    expect(row.text()).toContain('Media P-1')
    expect(wrapper.find('#placeholder-thumbnail').attributes('src'))
      .toBe(`/admin/v1/museums/pahma/settings/placeholder_image/preview?v=${RECORD}-1`)
    wrapper.unmount()
  })

  it('comes from a Blob, and says which sizes Serena made', async () => {
    const note = 'CollectionSpace has no Small or FullHD of this image, so Serena made them from the original.'
    const blob = '59a733dd-d641-4e1a-8552'
    const {calls, wrapper} = await opened({[`PUT ${PLACEHOLDER_URL}`]: {body: having({source: 'blob', csid: blob}, {note})}})
    type('#setting-value', RECORD)
    await press('#placeholder-blob')
    expect((document.querySelector('#setting-value') as HTMLInputElement).value).toBe('') // a Media CSID isn't a Blob's
    expect(document.body.textContent).toContain(`The ETL lists ${blob}`)
    type('#setting-value', blob)
    type('#reason', 'the picture the portal shows')
    await flushPromises()
    await press('#save-setting')
    await vi.waitFor(() => expect(wrapper.find('#settings-note').text()).toBe(note))
    expect(calls.find(c => c.method === 'PUT')?.body).toEqual(
      {source: 'blob', csid: blob, reason: 'the picture the portal shows'})
    expect(wrapper.find('#placeholder-source').text()).toContain(`Blob${blob}`)
    wrapper.unmount()
  })

  it('is an uploaded image, previewed before it\'s sent', async () => {
    const {calls, wrapper} = await opened({[`PUT ${PLACEHOLDER_URL}/upload`]:
      {status: 422, body: {detail: 'This image can\'t be read: the file may be damaged.'}}})
    await press('#placeholder-upload')
    await press('#save-setting')
    expect(document.body.textContent).toContain('Choose an image first.')
    await pick(new File(['<svg/>'], 'picture.svg', {type: 'image/svg+xml'}))
    expect(document.body.textContent).toContain('Choose a JPEG or a PNG image.')
    expect(document.querySelector('#placeholder-preview')).toBeNull()
    const file = new File(['not really a PNG'], 'données.png', {type: 'image/png'})
    await pick(file)
    await vi.waitFor(() => expect(document.querySelector('#placeholder-preview img')?.getAttribute('src'))
      .toMatch(/^data:image\/png;base64,/))
    type('#reason', 'a clearer picture')
    await flushPromises()
    await press('#save-setting')
    await vi.waitFor(() => expect(document.body.textContent).toContain('the file may be damaged'))
    // The same file sent again, now accepted.
    vi.unstubAllGlobals()
    const again = fakeApi({[`PUT ${PLACEHOLDER_URL}/upload`]: {body: having(UPLOADED)}})
    await press('#save-setting')
    await vi.waitFor(() => expect(wrapper.find('#placeholder-source').exists()).toBe(true))
    for (const put of [calls, again].map(made => made.find(c => c.method === 'PUT'))) {
      expect(put?.body).toBe(file)
      expect(put?.headers).toMatchObject({'X-Serena-Admin': '1', 'X-File-Name': 'donn%C3%A9es.png',
        'X-Reason': 'a%20clearer%20picture'})
    }
    expect(wrapper.find('#placeholder-source').text().replace(/\s+/g, ' ')).toContain(
      'restricted.pngPNG, 2,400 × 1,200 pixels, 2 KB2026-12-16 20:00:00 UTC')
    wrapper.unmount()
  })

  it('refuses a file over the limit without sending it, and goes back to the generic picture', async () => {
    const calls = fakeApi({'GET /museums/pahma/settings': {body: having(UPLOADED)},
      [`POST ${PLACEHOLDER_URL}/reset`]: {body: page}})
    const wrapper = await at('/pahma/settings', Settings)
    await wrapper.find('#setting-placeholder_image .change').trigger('click')
    await flushPromises()
    expect((document.querySelector('#placeholder-upload') as HTMLInputElement).checked).toBe(true) // what's used now
    const large = new File(['x'], 'large.jpg', {type: 'image/jpeg'})
    Object.defineProperty(large, 'size', {value: 21 * 1024 * 1024})
    await pick(large)
    expect(document.body.textContent).toContain('This file is over 20 MB.')
    await wrapper.find('#setting-placeholder_image .reset').trigger('click')
    await flushPromises()
    expect(document.body.textContent).toContain('now the uploaded image restricted.png')
    const reasons = document.querySelectorAll('#reason')
    const reason = reasons[reasons.length - 1] as HTMLTextAreaElement
    reason.value = 'back'
    reason.dispatchEvent(new Event('input'))
    await flushPromises()
    const buttons = document.querySelectorAll('#save-setting');
    (buttons[buttons.length - 1] as HTMLElement).click()
    await vi.waitFor(() => expect(wrapper.find('#setting-placeholder_image').text()).toContain('none: the generic picture'))
    expect(calls.map(c => c.method)).toEqual(['GET', 'POST'])
    wrapper.unmount()
  })
})

describe('the Settings page', () => {
  it('changes a setting only with a reason, and shows the default value', async () => {
    const changed = {...SETTINGS, settings: [{...SETTINGS.settings[0], value: 12.5, changed: true}, SETTINGS.settings[1]]}
    const calls = fakeApi({
      'GET /museums/pahma/settings': {body: SETTINGS},
      'PUT /museums/pahma/settings/delta_threshold_percent': {body: changed}
    })
    const wrapper = await at('/pahma/settings', Settings)
    expect(wrapper.find('#page-title').text()).toBe('PAHMA Settings')
    expect(wrapper.find('#setting-delta_threshold_percent').text()).toContain('default value')
    await wrapper.find('#setting-delta_threshold_percent .change').trigger('click')
    await flushPromises()
    const save = () => document.querySelector('#save-setting') as HTMLButtonElement
    const field = document.querySelector('#setting-value') as HTMLInputElement
    field.value = '12.5'
    field.dispatchEvent(new Event('input'))
    await flushPromises()
    // Never disabled (October 14, 2026): without a reason it sends nothing and says why, with focus on the field.
    expect(save().disabled).toBe(false)
    save().click()
    await flushPromises()
    expect(document.body.textContent).toContain('Give a reason first.')
    expect(document.activeElement?.id).toBe('reason')
    expect(calls.filter(c => c.method === 'PUT')).toHaveLength(0)
    const reason = document.querySelector('#reason') as HTMLTextAreaElement
    reason.value = 'PAHMA republishes its images this week'
    reason.dispatchEvent(new Event('input'))
    await flushPromises()
    save().click()
    await vi.waitFor(() => expect(wrapper.find('#setting-delta_threshold_percent').text()).toContain('changed; default value 5'))
    const put = calls.find(c => c.method === 'PUT')
    expect(put?.body).toEqual({value: '12.5', reason: 'PAHMA republishes its images this week'})
    expect(put?.headers['X-Serena-Admin']).toBe('1')
    expect(wrapper.find('#setting-delta_threshold_percent .reset').text()).toBe('Use default')
    wrapper.unmount()
  })
})

describe('checking a value on Save (October 20, 2026, D219 to D221)', () => {
  const POLL = {name: 'etl_poll_interval_seconds', group: 'etl', label: 'ETL poll interval (seconds)', value: 15,
    default: 15, changed: false, kind: 'whole', min: 5, max: 300}
  const DEADLINE = {name: 'watchdog_deadline', group: 'watchdog', label: 'Deadline for today\'s refresh (HH:MM, Pacific)',
    value: '08:00', default: '08:00', changed: false, kind: 'time', min: null, max: null}
  const SIZE = {name: 'size_limit_mb.pdf', group: 'size_limits', label: 'Largest PDF file fetched (MB)', value: 200,
    default: 200, changed: false, kind: 'whole', min: 1, max: 2048}

  async function dialogFor(wrapper: ReturnType<typeof mount>, name: string, value: string) {
    await wrapper.find(`#setting-${name.replace('.', '-')} .change`).trigger('click')
    await flushPromises()
    const field = document.querySelector('#setting-value') as HTMLInputElement
    field.value = value
    field.dispatchEvent(new Event('input'))
    const reason = document.querySelector('#reason') as HTMLTextAreaElement
    reason.value = 'A test'
    reason.dispatchEvent(new Event('input'))
    await flushPromises()
    ;(document.querySelector('#save-setting') as HTMLButtonElement).click()
    await flushPromises()
  }
  const closeDialog = async () => {
    (document.querySelector('.v-dialog .v-card-actions .v-btn--variant-outlined') as HTMLButtonElement).click()
    await flushPromises()
  }

  it('says what a value must be, under the field, sends nothing and keeps the dialog open', async () => {
    const page = {...SETTINGS, settings: [DEADLINE, POLL, ...SETTINGS.settings, SIZE]}
    const calls = fakeApi({'GET /museums/pahma/settings': {body: page}})
    const wrapper = await at('/pahma/settings', Settings)
    const cases: [string, string, string][] = [
      ['delta_threshold_percent', '5d', 'Give a number from 0.1 to 100.'],
      ['delta_threshold_percent', '0.05', 'Give a number from 0.1 to 100.'],
      ['etl_poll_interval_seconds', '12.5', 'Give a whole number from 5 to 300.'],
      ['etl_poll_interval_seconds', '301', 'Give a whole number from 5 to 300.'],
      ['size_limit_mb.pdf', '4096', 'Give a whole number from 1 to 2,048.'],
      ['watchdog_deadline', '8am', 'Give a time as HH:MM, from 00:00 to 23:59.']
    ]
    for (const [name, value, problem] of cases) {
      await dialogFor(wrapper, name, value)
      expect(document.querySelector('.v-dialog')?.textContent, `${name} ${value}`).toContain(problem)
      expect(document.activeElement?.id).toBe('setting-value')
      await closeDialog()
    }
    expect(calls.filter(c => c.method === 'PUT')).toHaveLength(0)
    expect(wrapper.find('#settings-error').exists()).toBe(false)
    // The hint is the range Serena sent.
    await wrapper.find('#setting-size_limit_mb-pdf .change').trigger('click')
    await flushPromises()
    expect(document.querySelector('.v-dialog')?.textContent).toContain('1 to 2,048')
    wrapper.unmount()
  })

  it('shows a value Serena refuses under the field too, the dialog open (D220)', async () => {
    const calls = fakeApi({
      'GET /museums/pahma/settings': {body: SETTINGS},
      'PUT /museums/pahma/settings/delta_threshold_percent': {status: 422,
        body: {detail: 'Delta threshold (%): give a number from 0.1 to 100.'}}
    })
    const wrapper = await at('/pahma/settings', Settings)
    await dialogFor(wrapper, 'delta_threshold_percent', '12.5')
    await vi.waitFor(() => expect(document.querySelector('.v-dialog')?.textContent).toContain('Give a number from 0.1 to 100.'))
    expect(document.querySelector('#save-setting')).not.toBeNull()
    expect(wrapper.find('#settings-error').exists()).toBe(false)
    expect(calls.filter(c => c.method === 'PUT')).toHaveLength(1)
    wrapper.unmount()
  })
})

describe('the tables', () => {
  it('sort and page the last 30 days', async () => {
    const refreshes = Array.from({length: 30}, (_, i) => ({
      refresh_id: `pahma-2026-10-${String(i + 1).padStart(2, '0')}-1`, refresh_date: `2026-10-${String(i + 1).padStart(2, '0')}`,
      state: 'updated', created_at: '', updated_at: `2026-10-${String(i + 1).padStart(2, '0')}T11:00:00+00:00`,
      rows: 100 - i, reasons: [], admin_refresh_date: null
    }))
    fakeApi({'GET /museums/pahma/refreshes': {body: {days: 30, refreshes}}})
    const wrapper = await at('/pahma/refreshes', Refreshes)
    const ids = () => wrapper.findAll('#refreshes-table tbody tr').map(row => row.findAll('td')[1].text()) // after Last change (MON-117)
    expect(ids()).toHaveLength(25) // a page
    expect(ids()[0]).toBe('pahma-2026-10-30-1') // newest first
    const rows = wrapper.findAll('#refreshes-table thead th').find(th => th.text().startsWith('Rows'))
    await rows?.trigger('click') // ascending: the fewest rows first, across all 30
    await flushPromises()
    expect(ids()[0]).toBe('pahma-2026-10-30-1')
    await rows?.trigger('click') // descending
    await flushPromises()
    expect(ids()[0]).toBe('pahma-2026-10-01-1')
    await rows?.trigger('click') // ascending again: never unsorted
    await flushPromises()
    expect(ids()[0]).toBe('pahma-2026-10-30-1')
    wrapper.unmount()
  })

  it('offers the audit log as CSV', async () => {
    fakeApi({'GET /museums/pahma/audit': {body: {days: 30, entries: []}}})
    const wrapper = await at('/pahma/audit', AuditLog)
    expect(wrapper.find('#export-audit').attributes('href')).toBe('/admin/v1/museums/pahma/audit/export.csv')
    expect(wrapper.text()).toContain('Nothing recorded in the last 30 days.')
    wrapper.unmount()
  })
})
