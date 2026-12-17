import {flushPromises, mount} from '@vue/test-utils'
import {afterEach, describe, expect, it, vi} from 'vitest'
import {createMemoryHistory, createRouter} from 'vue-router'
import {fakeApi} from './fake'
import App from '@/App.vue'
import {api} from '@/api'
import {routes} from '@/router'
import {session} from '@/session'
import {APP_HEADER, newVersion} from '@/version'

const MINE = '/admin/assets/index-CaPi3CJr.js'
const NEWER = '/admin/assets/index-Dk29sQzA.js'

/** This page's own script, as Serena's index.html loads it. */
function pageRuns(src: string) {
  const script = document.createElement('script')
  script.type = 'module'
  script.setAttribute('src', src)
  document.head.append(script)
}

async function app(path: string, headers: Record<string, string>) {
  const calls = fakeApi({
    'GET /museums': {body: [{key: 'pahma', name: 'PAHMA'}]},
    'GET /museums/pahma/alerts': {body: {alerts: []}},
    'GET /museums/pahma/refreshes': {body: {refreshes: [], days: 30}}
  }, headers)
  session.loaded = true
  const router = createRouter({history: createMemoryHistory('/admin/'), routes})
  await router.push(path)
  const wrapper = mount(App, {global: {plugins: [router]}, attachTo: document.body})
  await flushPromises()
  return {wrapper, calls}
}

// The page open since before a deploy (D334, December 16, 2026).
describe('a new version of the app', () => {
  afterEach(() => document.head.querySelectorAll('script').forEach(s => s.remove()))

  it('says nothing while Serena serves this page\'s version', async () => {
    pageRuns(MINE)
    session.signedIn = [{museum: 'pahma', name: 'PAHMA', user: 'admin'}]
    const {wrapper} = await app('/pahma/refreshes', {[APP_HEADER]: MINE})
    expect(wrapper.find('#new-version').exists()).toBe(false)
    wrapper.unmount()
  })

  it('offers to reload once a deploy serves another, and reloads only when asked', async () => {
    const reload = vi.fn()
    vi.stubGlobal('location', {...window.location, reload})
    pageRuns(MINE)
    session.signedIn = [{museum: 'pahma', name: 'PAHMA', user: 'admin'}]
    const headers = {[APP_HEADER]: MINE}
    const {wrapper, calls} = await app('/pahma/refreshes', headers)
    headers[APP_HEADER] = NEWER
    const before = calls.length
    document.dispatchEvent(new Event('visibilitychange')) // the alert banner's own check, as each minute's
    await flushPromises()
    expect(calls.slice(before).map(c => c.path)).toEqual(['/museums/pahma/alerts']) // no request of its own
    expect(wrapper.find('#new-version').text()).toContain('Serena admin has changed since this page was loaded.')
    expect(reload).not.toHaveBeenCalled()
    await wrapper.find('#new-version-reload').trigger('click')
    expect(reload).toHaveBeenCalledOnce()
    wrapper.unmount()
  })

  it('shows on the sign-in page too: signing in doesn\'t reload the page', async () => {
    pageRuns(MINE)
    const {wrapper} = await app('/sign-in', {[APP_HEADER]: NEWER})
    expect(wrapper.find('#new-version').exists()).toBe(true)
    wrapper.unmount()
  })

  it('learns it from a refused request too', async () => {
    pageRuns(MINE)
    fakeApi({'GET /me': {status: 401, body: {detail: 'Not signed in'}}}, {[APP_HEADER]: NEWER}) // as Serena answers it
    await expect(api.me()).rejects.toThrow()
    expect(newVersion.value).toBe(true)
  })

  it('takes the latest answer, and ignores one without the header', async () => {
    pageRuns(MINE)
    const headers: Record<string, string> = {[APP_HEADER]: NEWER}
    fakeApi({'GET /me': {body: {}}}, headers)
    await api.me()
    expect(newVersion.value).toBe(true)
    delete headers[APP_HEADER] // the load balancer's own answer
    await api.me()
    expect(newVersion.value).toBe(true)
    headers[APP_HEADER] = MINE // an older web task answered first, or a rollback
    await api.me()
    expect(newVersion.value).toBe(false)
  })

  it('says nothing on Vite\'s dev server, where the page has no built script', async () => {
    pageRuns('/src/main.ts')
    fakeApi({'GET /me': {body: {}}}, {[APP_HEADER]: NEWER})
    await api.me()
    expect(newVersion.value).toBe(false)
  })
})
