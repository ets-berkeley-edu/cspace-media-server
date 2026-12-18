<template>
  <!-- Referring sites and clients (MON-73, mockup version 72): where requests came from, from the worker's daily counts,
       not the page's range. Collapsed (to start), the totals since Serena recorded it; opened, Sites or Clients by day,
       week, month or year. Sites are text, never links: the sender sets them. -->
  <v-card id="origin-counts" variant="outlined" class="mb-4">
    <div class="d-flex align-center flex-wrap ga-2 px-4 pt-3">
      <button
        id="origin-counts-toggle"
        type="button"
        class="disclose text-subtitle-1"
        :aria-expanded="open"
        aria-controls="origin-counts-body"
        @click="toggle"
      >
        <v-icon :icon="open ? mdiChevronDown : mdiChevronRight" size="small" />
        Referring sites and clients
      </button>
      <v-spacer />
      <template v-if="open">
        <v-btn-toggle
          id="origin-counts-view"
          v-model="view"
          mandatory
          density="compact"
          variant="outlined"
          divided
        >
          <v-btn value="sites">Sites</v-btn>
          <v-btn value="clients">Clients</v-btn>
        </v-btn-toggle>
        <v-btn-toggle
          id="origin-counts-by"
          v-model="by"
          mandatory
          density="compact"
          variant="outlined"
          divided
        >
          <v-btn v-for="p in PERIODS" :key="p.value" :value="p.value">{{ p.title }}</v-btn>
        </v-btn-toggle>
      </template>
    </div>
    <v-card-text>
      <LoadError :message="error" />
      <template v-if="origins">
        <div id="origin-counts-totals" class="d-flex flex-wrap align-center ga-4">
          <template v-if="origins.since && origins.totals.requests">
            <span><strong>Since {{ longDay(origins.since) }}:</strong> {{ n(origins.totals.requests) }} requests</span>
            <span v-if="origins.totals.top_site">
              most from <span :title="origins.totals.top_site.key">{{ siteText(origins.totals.top_site.key) }}</span>
              ({{ share(origins.totals.top_site.requests, origins.totals.requests) }})
            </span>
            <span>no referring site {{ share(origins.totals.no_referrer, origins.totals.requests) }}</span>
            <span>{{ TYPES.slice(0, 3).map(t => `${t.title.toLowerCase()} ${share(origins!.totals.types[t.value], origins!.totals.requests)}`).join(' · ') }}</span>
          </template>
          <span v-else>No origins recorded yet.</span>
          <span v-if="origins.totals.not_recorded" class="text-medium-emphasis">
            not recorded: {{ n(origins.totals.not_recorded) }} {{ origins.totals.not_recorded === 1 ? 'request' : 'requests' }},
            logged before Serena recorded where requests come from
          </span>
        </div>
        <p v-if="origins.live_unavailable" id="origin-counts-live" class="text-medium-emphasis mt-2 mb-0">
          Today's sites and clients couldn't be read from the log: {{ origins.live_unavailable }}
        </p>
        <div v-if="open" id="origin-counts-body">
          <p class="text-medium-emphasis mt-3 mb-2">
            Not the range above: with each day's counts (UTC, an hour after the day ends), Serena keeps the day's 20
            referring sites with the most requests, the rest as Other sites, and its requests by client; today's are read
            from the log now. A site outside a day's 20 counts under Other sites that day, so its week, month or year can
            read a little low. Percentages are of the row's requests.
            <template v-if="anyNotRecorded">Not recorded: requests logged before Serena recorded where requests come from.</template>
          </p>
          <v-table id="origin-counts-table" density="compact">
            <thead>
              <tr>
                <th>{{ PERIODS.find(p => p.value === origins!.by)?.column }}</th>
                <th>Requests</th>
                <template v-if="view === 'sites'">
                  <th v-for="site in siteColumns" :key="site" :title="site">{{ siteText(site) }}</th>
                  <th>Other sites</th><th>No referring site</th>
                </template>
                <th v-for="t in TYPES" v-else :key="t.value">{{ t.title }}</th>
                <th v-if="anyNotRecorded">Not recorded</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in origins.rows" :key="r.period">
                <td class="text-no-wrap">
                  {{ periodName(r, origins.by) }}
                  <span v-if="r.live" class="text-medium-emphasis">({{ origins.by === 'day' ? 'today, so far' : 'so far' }})</span>
                  <span v-else-if="r.partial" class="text-medium-emphasis">(from {{ shortDay(origins.counted_since!) }})</span>
                </td>
                <td>{{ n(r.requests) }}</td>
                <template v-if="view === 'sites'">
                  <td v-for="site in siteColumns" :key="site" class="text-no-wrap">
                    {{ n(r.sites[site] || 0) }} <span v-if="r.sites[site]" class="text-medium-emphasis">{{ share(r.sites[site], r.requests) }}</span>
                  </td>
                  <td class="text-no-wrap">{{ n(otherSites(r)) }} <span v-if="otherSites(r)" class="text-medium-emphasis">{{ share(otherSites(r), r.requests) }}</span></td>
                  <td class="text-no-wrap">{{ n(r.no_referrer) }} <span v-if="r.no_referrer" class="text-medium-emphasis">{{ share(r.no_referrer, r.requests) }}</span></td>
                </template>
                <td
                  v-for="t in TYPES"
                  v-else
                  :key="t.value"
                  class="text-no-wrap"
                >
                  {{ n(r.types[t.value]) }} <span v-if="r.types[t.value]" class="text-medium-emphasis">{{ share(r.types[t.value], r.requests) }}</span>
                </td>
                <td v-if="anyNotRecorded" class="text-no-wrap">
                  {{ n(r.not_recorded) }} <span v-if="r.not_recorded" class="text-medium-emphasis">{{ share(r.not_recorded, r.requests) }}</span>
                </td>
              </tr>
              <tr v-if="!origins.rows.length"><td colspan="9">No counts yet.</td></tr>
            </tbody>
          </v-table>
          <p v-if="view === 'clients' && origins.rows.length" id="origin-counts-families" class="text-medium-emphasis mt-2 mb-0">
            <strong>{{ rowsWords }}:</strong>
            {{ families || 'none' }}
          </p>
        </div>
      </template>
    </v-card-text>
  </v-card>
</template>

<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import {mdiChevronDown, mdiChevronRight} from '@mdi/js'
import type {ClientType, CountsPeriod, OriginPeriod, RequestOrigins} from '@/api'
import {api, problem} from '@/api'
import LoadError from '@/components/LoadError.vue'
import {useQueryValue} from '@/tableState'
import {CLIENT_TYPE_WORDS, longDay, periodName, shortDay, siteText} from '@/words'

const props = defineProps<{museum: string}>()

const PERIODS: {value: CountsPeriod, title: string, column: string, plural: string}[] = [
  {value: 'day', title: 'Day', column: 'Day (UTC)', plural: 'days'},
  {value: 'week', title: 'Week', column: 'Week (UTC)', plural: 'weeks'},
  {value: 'month', title: 'Month', column: 'Month (UTC)', plural: 'months'},
  {value: 'year', title: 'Year', column: 'Year (UTC)', plural: 'years'}
]
const TYPES: {value: ClientType, title: string}[] = (['browser', 'crawler', 'script', 'other', 'none'] as ClientType[])
  .map(value => ({value, title: CLIENT_TYPE_WORDS[value]}))
// The Sites table's columns: the sites with the most requests over the rows shown; the rest count as Other sites.
const SITE_COLUMNS = 5
const OPEN_KEY = 'serena.originCountsOpen' // remembered in this browser, as the counts card's

const by = useQueryValue<CountsPeriod>('origins', 'week', ['day', 'week', 'month', 'year'])
const view = useQueryValue<'sites' | 'clients'>('origins_view', 'sites', ['sites', 'clients'])
const open = ref(readOpen())
const origins = ref<RequestOrigins | null>(null)
const error = ref('')

function readOpen(): boolean {
  try {
    return window.localStorage.getItem(OPEN_KEY) === 'true'
  } catch {
    return false
  }
}

function toggle() {
  open.value = !open.value
  try {
    window.localStorage.setItem(OPEN_KEY, String(open.value))
  } catch {
    // not remembered; the card still opens
  }
}

const n = (value: number) => value.toLocaleString('en-US')
function share(part: number, whole: number): string {
  if (!whole) {
    return '–'
  }
  const percent = Math.round(100 * part / whole)
  return percent === 0 && part ? '<1%' : `${percent}%`
}

const siteColumns = computed(() => {
  const totals: Record<string, number> = {}
  for (const row of origins.value?.rows || []) {
    for (const [site, count] of Object.entries(row.sites)) {
      totals[site] = (totals[site] || 0) + count
    }
  }
  return Object.entries(totals).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, SITE_COLUMNS)
    .map(([site]) => site)
})
// "In these 13 weeks", or for one row "In this month" or "On this day".
const rowsWords = computed(() => {
  const count = origins.value?.rows.length || 0
  const period = PERIODS.find(p => p.value === origins.value?.by)
  if (count !== 1) {
    return `In these ${count} ${period?.plural}`
  }
  return period?.value === 'day' ? 'On this day' : `In this ${period?.title.toLowerCase()}`
})
const anyNotRecorded = computed(() => (origins.value?.rows || []).some(row => row.not_recorded))

/** A row's requests from sites not given a column: Other sites, and the named sites past the columns. */
function otherSites(row: OriginPeriod): number {
  return row.requests - siteColumns.value.reduce((sum, site) => sum + (row.sites[site] || 0), 0) - row.no_referrer
    - row.not_recorded
}

/** The rows' requests by client family, most first, and those with no User-Agent. */
const families = computed(() => {
  const totals: Record<string, number> = {}
  for (const row of origins.value?.rows || []) {
    for (const [family, count] of Object.entries(row.clients)) {
      totals[family] = (totals[family] || 0) + count
    }
    if (row.types.none) {
      totals['No User-Agent'] = (totals['No User-Agent'] || 0) + row.types.none
    }
  }
  return Object.entries(totals).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([family, count]) => `${family} ${n(count)}`).join(' · ')
})

async function load(fresh = false) {
  error.value = ''
  try {
    origins.value = await api.requestOrigins(props.museum, by.value, fresh)
  } catch (e) {
    origins.value = null
    error.value = problem(e)
  }
}

watch([() => props.museum, by], () => load(), {immediate: true})

// Past requests' Refresh and its coming back after a minute read today's with the rest, as the counts card's.
defineExpose({load})
</script>

<style scoped>
.disclose {
  align-items: center;
  background: none;
  border: 0;
  color: inherit;
  cursor: pointer;
  display: inline-flex;
  gap: 4px;
  padding: 0;
}
</style>
