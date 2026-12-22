/**
 * Runs before every test file: Vuetify for every mounted component, and a fresh session state. The tests stand in
 * for Serena's API by stubbing fetch.
 */
import {config} from '@vue/test-utils'
import {afterEach, beforeEach, vi} from 'vitest'
import vuetify from '@/plugins/vuetify'
import {session, waiting} from '@/session'
import {newVersion} from '@/version'
import {forgetPanes} from '@/panes'
import {forgetTimeZone} from '@/timeZone'
import {forgetTimeWidths} from '@/timeColumns'

config.global.plugins = [vuetify]

beforeEach(() => {
  session.environment = ''
  session.build = ''
  session.signedIn = []
  session.loaded = false
  waiting.museum = ''
  waiting.alerts = []
  newVersion.value = false
  forgetPanes() // Past requests' panes: each test reads storage afresh (MON-113)
  forgetTimeZone() // times in UTC, as on a first visit (MON-117)
  forgetTimeWidths()
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})
