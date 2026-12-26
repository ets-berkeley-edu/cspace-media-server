<template>
  <v-container fluid>
    <div class="d-flex align-center flex-wrap ga-4 mb-4">
      <h1 id="page-title" class="text-h5">{{ museumName(museum) }} Past requests</h1>
      <v-spacer />
      <v-btn-toggle
        id="request-range"
        v-model="range"
        mandatory
        density="compact"
        variant="outlined"
        divided
      >
        <v-btn v-for="r in REQUEST_RANGES" :key="r.value" :value="r.value">{{ r.title }}</v-btn>
      </v-btn-toggle>
      <!-- When Serena read the log for the numbers shown, and Refresh to read it again now (issue #100). -->
      <span id="requests-read-at" class="text-medium-emphasis text-no-wrap" aria-live="polite">
        <template v-if="refreshing">
          <v-progress-circular
            indeterminate
            size="14"
            width="2"
            class="mr-1"
            aria-hidden="true"
          />Reading the log…
        </template>
        <template v-else-if="report">Read {{ when(report.read_at) }}</template>
      </span>
      <v-btn
        id="requests-refresh"
        variant="outlined"
        :prepend-icon="mdiRefresh"
        :aria-busy="refreshing"
        title="Read the log again now, skipping Serena's one-minute cache"
        @click="refreshNow('page')"
      >
        Refresh
      </v-btn>
    </div>
    <p
      v-if="tryAgainIn && refreshedFrom === 'page'"
      id="requests-refresh-note"
      role="status"
      class="mb-2 text-medium-emphasis"
    >
      Read again less than 10 seconds ago, so Serena gave the same numbers. Try again in {{ tryAgainIn }}
      second{{ tryAgainIn === 1 ? '' : 's' }}.
    </p>
    <div class="d-flex align-start flex-wrap ga-4 mb-4">
      <p class="lead mb-0">
        What Serena served and couldn't serve for this museum, read from its log. Times are in {{ times.local ? 'your local time, but days are UTC days' : 'UTC' }}. The counts cover every
        request in the range; the table below lists the newest requests. Click a column's name to sort by it; hover over
        it for what it holds. Click a pane's name to collapse it to one line, or to open it again.
      </p>
      <!-- MON-113: every pane at once, the two counts cards too; "Collapse all" only while every pane is open. -->
      <v-btn id="requests-panes-all" variant="outlined" @click="setAll(!allOpen())">
        {{ allOpen() ? 'Collapse all' : 'Expand all' }}
      </v-btn>
    </div>
    <LoadError :message="error" />
    <div v-if="loading" id="requests-loading" class="d-flex align-center ga-3 my-6">
      <v-progress-circular indeterminate color="primary" size="28" />
      <span>Reading Serena's log…</span>
    </div>
    <!-- MON-117 (mockup version 77): Served and Unserved; From the cache or CollectionSpace; By day; Requests, nearer
         the top; Most requested; the range's sites and clients; Referring sites and clients, at the bottom. -->
    <template v-if="report && !loading">
      <!-- MON-117: the same height while both are open, side by side (align-stretch). -->
      <div class="d-flex flex-wrap ga-4 mb-4" :class="isOpen('served') && isOpen('unserved') ? 'align-stretch' : 'align-start'">
        <CollapsiblePane
          id="requests-served"
          pane="served"
          title="Served"
          class="summary-card"
        >
          <template #summary>{{ servedSummary }}</template>
          <div class="text-h5">{{ servedTotal.toLocaleString('en-US') }}</div>
          <!-- Every served request in the range, by size, smallest to largest (Richard, October 14, 2026). -->
          <div v-if="report.served_by_size.length" id="requests-by-size" class="text-medium-emphasis">
            by size: {{ bySize }}
          </div>
          <!-- From Serena's cache or fetched from CollectionSpace (issue #96). -->
          <div v-if="servedTotal" id="requests-by-cache" class="text-medium-emphasis">
            <span class="key hit" />from the cache {{ report.served_by_cache.hit.toLocaleString('en-US') }} ·
            <span class="key miss" />from CollectionSpace {{ report.served_by_cache.miss.toLocaleString('en-US') }}
          </div>
        </CollapsiblePane>
        <CollapsiblePane
          id="requests-unserved"
          pane="unserved"
          title="Unserved"
          class="summary-card"
        >
          <template #summary>{{ unservedSummary }}</template>
          <div class="text-h5">{{ unservedTotal.toLocaleString('en-US') }}</div>
          <div class="text-medium-emphasis">{{ unservedReasons || 'none' }}</div>
        </CollapsiblePane>
      </div>
    </template>
    <!-- Kept mounted across ranges: it reads the daily counts, not the range (issue #96). -->
    <CacheCounts
      v-show="report && !loading"
      ref="cacheCounts"
      :museum="museum"
      class="mb-4"
    />
    <template v-if="report && !loading">
      <CollapsiblePane
        id="requests-days"
        pane="days"
        title="By day"
        class="mb-4"
      >
        <template #summary>{{ daysSummary }}</template>
        <v-table id="requests-by-day" density="compact">
          <thead>
            <tr><th>Day (UTC)</th><th>Served</th><th>Unserved</th><th>Unserved, by reason</th></tr>
          </thead>
          <tbody>
            <tr v-for="d in report.days" :key="d.day">
              <td class="text-no-wrap">{{ d.day }}</td>
              <td>{{ d.served }}</td>
              <td>{{ d.unserved_total }}</td>
              <td>{{ Object.entries(d.unserved).map(([r, n]) => `${reasonOf(r)} ${n}`).join(', ') }}</td>
            </tr>
            <tr v-if="!report.days.length"><td colspan="4">No requests in this range.</td></tr>
          </tbody>
        </v-table>
      </CollapsiblePane>
      <CollapsiblePane
        id="requests-lines"
        pane="lines"
        title="Requests"
        class="mb-4"
      >
        <template #summary>{{ linesSummary }}</template>
        <v-alert
          v-if="report.truncated"
          id="requests-truncated"
          type="info"
          variant="tonal"
          class="mb-4"
        >
          More than {{ report.max_lines.toLocaleString('en-US') }} requests in this range: the table lists the newest
          {{ report.max_lines.toLocaleString('en-US') }}. The counts above cover them all.
        </v-alert>
        <div class="d-flex align-center flex-wrap ga-4 mb-2">
          <!-- MON-117: the pane's own Refresh, which does what the page's does, so the counts and the table always come
               from the same read; it turns while Serena reads. -->
          <v-btn
            id="requests-lines-refresh"
            variant="outlined"
            :icon="mdiRefresh"
            size="small"
            :class="{turning: refreshing}"
            :aria-busy="refreshing"
            aria-label="Refresh the requests"
            title="Read the log again now, as the page's Refresh does"
            @click="refreshNow('lines')"
          />
          <v-select
            id="request-outcome"
            v-model="outcome"
            :items="OUTCOMES"
            label="Outcome"
            hide-details
            style="max-width: 180px"
          />
          <v-select
            id="request-reason"
            v-model="reason"
            :items="reasons"
            label="Reason"
            hide-details
            :disabled="outcome === 'served'"
            style="max-width: 260px"
          />
          <!-- MON-73: the range's referring sites and clients, most requests first, then none and not recorded. -->
          <v-select
            id="request-site"
            v-model="site"
            :items="sitesShown"
            label="Referring site"
            hide-details
            style="max-width: 300px"
          />
          <v-select
            id="request-client"
            v-model="client"
            :items="clientsShown"
            label="Client"
            hide-details
            style="max-width: 240px"
          />
          <!-- At the right, even when the filters wrap (MON-117). -->
          <v-btn
            id="export-requests"
            class="ml-auto"
            variant="outlined"
            :href="api.requestsExportUrl(museum, range, outcome, reason, site, client)"
            download
          >
            Export CSV
          </v-btn>
        </div>
        <p
          v-if="tryAgainIn && refreshedFrom === 'lines'"
          id="requests-lines-refresh-note"
          role="status"
          class="mb-2 text-medium-emphasis"
        >
          Read again less than 10 seconds ago, so Serena gave the same numbers. Try again in {{ tryAgainIn }}
          second{{ tryAgainIn === 1 ? '' : 's' }}.
        </p>
        <v-data-table
          id="requests-table"
          :headers="headers"
          :items="shown"
          :sort-by="table.sortBy"
          must-sort
          :items-per-page="table.itemsPerPage"
          :page="table.page"
          :items-per-page-options="PAGE_SIZES"
          density="compact"
          no-data-text="No requests match."
          @update:sort-by="(v: {key: string, order: 'asc' | 'desc'}[]) => table.sortBy = v"
          @update:page="(v: number) => table.page = v"
          @update:items-per-page="(v: number) => table.itemsPerPage = v"
        >
          <!-- Vue 3 keys a template v-for on the template itself; BOA's rules also carry Vue 2's rule against it. -->
          <!-- eslint-disable-next-line vue/no-v-for-template-key -->
          <template v-for="h in headers" :key="h.key" #[`header.${h.key}`]="slot">
            <ColumnHeader v-bind="slot" :help="h.help" :resize="h.time ? 'requests' : undefined" />
          </template>
          <template #[`item.at`]="{item}"><TimeCell :at="item.at" table="requests" /></template>
          <!-- A cspace error opens what CollectionSpace answered (MON-74): a link on hover or focus, like the Blob CSID. -->
          <template #[`item.reason`]="{item}">
            <FileLink
              v-if="item.reason === 'cspace_error' && item.details"
              class="cspace-error-link"
              title="What CollectionSpace answered"
              aria-label="cspace error: what CollectionSpace answered"
              @open="why = item"
            >
              {{ reasonOf(item.reason) }}
            </FileLink>
            <template v-else>{{ reasonOf(item.reason) }}</template>
          </template>
          <template #[`item.path`]="{item}"><RequestPath :path="item.path" @open="openPath(item.path, item)" /></template>
          <template #[`item.size`]="{item}"><SizeName :size="sizeOf(item.path)" :sizes="report.sizes" /></template>
          <template #[`item.kind`]="{item}">{{ item.kind ? kindWord(item.kind) : '' }}</template>
          <template #[`item.signed`]="{item}">{{ item.signed ? 'yes' : '' }}</template>
          <template #[`item.staff`]="{item}">
            <template v-if="item.staff">
              {{ staffWords(item)[0] }}
              <div class="text-medium-emphasis">{{ staffWords(item)[1] }}</div>
            </template>
          </template>
          <!-- Where the request came from (MON-73): the referring site, as text, and the client under it. -->
          <template #[`item.from`]="{item}">
            <span v-if="!item.origin" class="text-medium-emphasis">not recorded</span>
            <template v-else>
              <span v-if="item.origin.referrer" :title="item.origin.referrer">{{ siteText(item.origin.referrer) }}</span>
              <span v-else class="text-medium-emphasis">no referring site</span>
              <div class="text-medium-emphasis">{{ item.origin.client || 'no User-Agent' }}</div>
            </template>
          </template>
        </v-data-table>
      </CollapsiblePane>
      <CollapsiblePane
        id="requests-top"
        pane="top"
        title="Most requested"
        class="mb-4"
      >
        <template #summary>
          <template v-if="topPaths.length">
            top: <RequestPath :path="topPaths[0].path" @open="openPath(topPaths[0].path)" /> ·
            <SizeName :size="sizeOf(topPaths[0].path)" :sizes="report.sizes" /> ·
            {{ topPaths[0].requests.toLocaleString('en-US') }} request{{ topPaths[0].requests === 1 ? '' : 's' }}
          </template>
          <template v-else>No requests in this range.</template>
        </template>
        <v-table id="requests-top-paths" density="compact">
          <thead><tr><th>Blob CSID</th><th>Size</th><th>Requests</th></tr></thead>
          <tbody>
            <tr v-for="p in topPaths" :key="p.path">
              <td><RequestPath :path="p.path" @open="openPath(p.path)" /></td>
              <td><SizeName :size="sizeOf(p.path)" :sizes="report.sizes" /></td>
              <td>{{ p.requests }}</td>
            </tr>
            <tr v-if="!report.top_paths.length"><td colspan="3">No requests in this range.</td></tr>
          </tbody>
        </v-table>
      </CollapsiblePane>
      <RequestOrigins :sites="report.sites || []" :clients="report.clients || []" />
    </template>
    <!-- Where requests came from over time (MON-73): the worker's daily counts too. -->
    <OriginCounts v-show="report && !loading" ref="originCounts" :museum="museum" />
    <FileDialog :file="file" @close="file = null" />
    <CspaceErrorDialog
      :line="why"
      :lines="report?.lines || []"
      :range="range"
      :museum="museum"
      @close="why = null"
      @open="(l: RequestLine) => why = l"
    />
  </v-container>
</template>

<script setup lang="ts">
import {computed, onActivated, ref, watch} from 'vue'
import {useRoute} from 'vue-router'
import {mdiRefresh} from '@mdi/js'
import {museumName} from '@/session'
import type {RequestLine, RequestRange, RequestsReport} from '@/api'
import {api, problem} from '@/api'
import FileDialog from '@/components/FileDialog.vue'
import type {ShownFile} from '@/components/FileDialog.vue'
import CacheCounts from '@/components/CacheCounts.vue'
import CollapsiblePane from '@/components/CollapsiblePane.vue'
import OriginCounts from '@/components/OriginCounts.vue'
import CspaceErrorDialog from '@/components/CspaceErrorDialog.vue'
import FileLink from '@/components/FileLink.vue'
import ColumnHeader from '@/components/ColumnHeader.vue'
import LoadError from '@/components/LoadError.vue'
import RequestOrigins from '@/components/RequestOrigins.vue'
import RequestPath from '@/components/RequestPath.vue'
import SizeName from '@/components/SizeName.vue'
import TimeCell from '@/components/TimeCell.vue'
import {
  NONE, NOT_RECORDED, PAGE_SIZES, REQUEST_RANGES, blobOfPath, blobPathOf, kindWord, mediaPathOf, originValue, reasonOf,
  siteText, sizeRank, when
} from '@/words'
import {useQueryValue, useTableState} from '@/tableState'
import {allOpen, collapseOnOpen, isOpen, setAll} from '@/panes'
import {times} from '@/timeZone'

const OUTCOMES = [{value: '', title: 'All'}, {value: 'served', title: 'Served'}, {value: 'unserved', title: 'Unserved'}]

const SIZE_HELP = 'The size asked for: a derivative (Thumbnail, Medium, …) or the original file; sorts smallest to largest. (invalid): not one of this museum\'s sizes, either a mistake or a size only other museums serve.'

const HEADERS = [
  {title: 'Time', key: 'at', help: 'When the request reached Serena.', headerProps: {class: 'time-col'}, time: true},
  {title: 'Outcome', key: 'outcome', help: 'Served: Serena sent the file. Unserved: it sent the unavailable image instead, for the reason beside it.'},
  {title: 'Reason', key: 'reason', help: 'Why an unserved request wasn\'t served. Media look up says more for any one file. Click "cspace error" for what CollectionSpace answered.'},
  {title: 'Blob CSID', key: 'path', help: 'The file asked for, by its Blob CSID, shortened. Hover for the request\'s path; click it to see the file; ⧉ copies the path. A path that isn\'t a Blob path Serena serves shows the path itself, with "(not a Blob path)".'},
  {title: 'Size', key: 'size', help: SIZE_HELP},
  {title: 'Kind', key: 'kind', help: 'The file\'s kind, from the ETL list: blank only when Serena doesn\'t know the file.'},
  {title: 'Cache', key: 'cache', help: 'Hit: served from Serena\'s cached copy. Miss: fetched from CollectionSpace just then, and cached.'},
  {title: 'From', key: 'from', help: 'The referring site (its scheme and host) and the client, as the request gave them. Not recorded: logged before Serena recorded where requests come from.'},
  {title: 'Staff', key: 'staff', help: 'A request from a museum portal for its signed-in staff: the portal, and whether the image Serena sent was internal (not public, restricted or recalled) or public. No valid link: the request had no signature Serena accepts, so it got the unavailable image.'},
  {title: 'Signed link', key: 'signed', help: 'Yes: a restricted file served on a portal\'s signed link.'}
]

const route = useRoute()
const table = useTableState('', 'at') // its place in the address (October 14, 2026)
// Kept alive, one per museum (App.vue): always this museum's, whichever page the address shows now.
const ownMuseum = String(route.params.museum)
const museum = computed(() => ownMuseum)
// The range (24 hours to start, D106) and the filters are in the address too (October 14, 2026).
const range = useQueryValue<RequestRange>('range', '24h', ['1h', '24h', '7d'])
const outcome = useQueryValue<string>('outcome', '')
const reason = useQueryValue<string>('reason', '')
const site = useQueryValue<string>('site', '') // MON-73: a site, "(none)" or "(not recorded)"
const client = useQueryValue<string>('client', '')
const report = ref<RequestsReport | null>(null)
// The Signed link column only where a request can have one: a museum with signed access, Cinefiles (October 14, 2026).
// The Size column sorts by size, smallest to largest, then any other name (Richard, October 14, 2026).
// From sorts by the referring site, then the client; none, then not recorded, after every site (MON-73).
// The Staff column only when a listed request is a staff one (MON-129).
const anyStaff = computed(() => (report.value?.lines || []).some(line => line.staff))
const headers = computed(() => HEADERS.filter(h => h.key === 'signed' ? report.value?.signed_links : h.key !== 'staff' || anyStaff.value).map(h => h.key === 'size'
  ? {...h, value: (line: RequestLine) => sizeKey(line.path)}
  : h.key === 'from' ? {...h, value: (line: RequestLine) => fromKey(line)}
    : h.key === 'staff' ? {...h, value: (line: RequestLine) => staffWords(line).join(' ')} : h))
const loading = ref(false)
const error = ref('')
const file = ref<ShownFile | null>(null)
const why = ref<RequestLine | null>(null) // a cspace error's details (MON-74)

// A path opens its file in a dialog, with "Media look up" and "Dismiss" (D145).
function openPath(path: string, line?: RequestLine) {
  const found = blobOfPath(path)
  const media = mediaPathOf(path)
  if (!found && !media) {
    return
  }
  const size = found ? found.size : media!.size
  const outcome = line ? (line.outcome === 'served' ? 'served' : `unserved, ${reasonOf(line.reason)}`) : ''
  file.value = {
    title: size === 'original' ? `Original ${kindWord(line?.kind)}` : size,
    name: path,
    // A Media URL (pull request 15, D179): the Media record's listed Blob at that size.
    url: found ? api.blobPreviewUrl(museum.value, found.blob, size) : api.previewUrl(museum.value, media!.media, size),
    lookup: path,
    note: line ? `This request, ${when(line.at)}: ${outcome}.` : undefined
  }
}

/** A path's size: the name asked for, or '' for a path that isn't a Blob or Media path. */
function sizeOf(path: string): string {
  return blobPathOf(path)?.size || mediaPathOf(path)?.size || ''
}

/** The Staff column's two lines (MON-129): the portal, and what a served request was sent. None for a public request. */
function staffWords(line: RequestLine): string[] {
  if (!line.staff) {
    return []
  }
  return [line.staff.portal || 'no valid link',
          ...(line.outcome === 'served' ? [line.staff.internal ? 'internal image' : 'public image'] : [])]
}

function fromKey(line: RequestLine): string {
  const rank = (value: string) => value === NOT_RECORDED ? `2 ${value}` : value === NONE ? `1 ${value}` : `0 ${value}`
  return `${rank(originValue(line.origin, 'referrer'))} ${rank(originValue(line.origin, 'client'))}`
}

function sizeKey(path: string): string {
  const size = sizeOf(path)
  return `${String(sizeRank(size, report.value?.sizes || [])).padStart(3, '0')} ${size}`
}

// "Thumbnail 9 · Medium 4 · original 1": each size and its count kept together on a line.
const bySize = computed(() => (report.value?.served_by_size || [])
  .map(s => `${s.size || 'not recorded'}\u00a0${s.requests.toLocaleString('en-US')}`).join(' · '))
const topPaths = computed(() => report.value?.top_paths || [])
const servedTotal = computed(() => (report.value?.days || []).reduce((n, d) => n + d.served, 0))
const unservedTotal = computed(() => (report.value?.days || []).reduce((n, d) => n + d.unserved_total, 0))
// The range's unserved requests by reason, most first.
const unservedReasons = computed(() => {
  const counts: Record<string, number> = {}
  for (const day of report.value?.days || []) {
    for (const [r, n] of Object.entries(day.unserved)) {
      counts[r] = (counts[r] || 0) + n
    }
  }
  return Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([r, n]) => `${reasonOf(r)} ${n.toLocaleString('en-US')}`).join(' · ')
})

// Each pane's one line while it's collapsed (MON-113, mockup version 76).
const thousands = (value: number) => value.toLocaleString('en-US')
const servedSummary = computed(() => servedTotal.value
  ? `${thousands(servedTotal.value)} · from the cache ${thousands(report.value!.served_by_cache.hit)} · from CollectionSpace ${thousands(report.value!.served_by_cache.miss)}`
  : '0')
const unservedSummary = computed(() => {
  const most = unservedReasons.value.split(' · ')[0]
  return unservedTotal.value ? `${thousands(unservedTotal.value)} · most: ${most}` : '0'
})
const daysSummary = computed(() => {
  const days = report.value?.days || []
  return days.length
    ? `${days.length} day${days.length === 1 ? '' : 's'} · ${thousands(servedTotal.value)} served · ${thousands(unservedTotal.value)} unserved · newest ${days.reduce((at, d) => d.day > at ? d.day : at, '')}`
    : 'No requests in this range.'
})
const linesSummary = computed(() => {
  const filtered = outcome.value || reason.value || site.value || client.value
  const newest = shown.value.reduce((at, line) => line.at > at ? line.at : at, '')
  return `${thousands(shown.value.length)} request${shown.value.length === 1 ? '' : 's'} ${filtered ? (shown.value.length === 1 ? 'matches the filters' : 'match the filters') : report.value?.truncated ? 'listed, the newest' : 'in this range'}`
    + (newest ? ` · newest ${when(newest)}` : '')
})

const reasons = computed(() => {
  const found = new Set((report.value?.lines || []).filter(l => l.reason).map(l => l.reason))
  return [{value: '', title: 'Any'}, ...[...found].sort().map(r => ({value: r, title: reasonOf(r)}))]
})

// The Referring site and Client filters' choices (MON-73): the lines' values, most lines first, then none and not
// recorded.
function originChoices(field: 'referrer' | 'client', none: string) {
  const counts: Record<string, number> = {}
  for (const line of report.value?.lines || []) {
    const value = originValue(line.origin, field)
    counts[value] = (counts[value] || 0) + 1
  }
  const order = (value: string) => value === NOT_RECORDED ? 2 : value === NONE ? 1 : 0
  return [{value: '', title: 'Any'}, ...Object.entries(counts)
    .sort((a, b) => order(a[0]) - order(b[0]) || b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([value]) => ({value, title: value === NOT_RECORDED ? 'Not recorded' : value === NONE ? none : value}))]
}
const sitesShown = computed(() => originChoices('referrer', 'No referring site'))
const clientsShown = computed(() => originChoices('client', 'No User-Agent'))

const shown = computed<RequestLine[]>(() => (report.value?.lines || []).filter(line =>
  (!outcome.value || line.outcome === outcome.value) && (!reason.value || line.reason === reason.value)
  && (!site.value || originValue(line.origin, 'referrer') === site.value)
  && (!client.value || originValue(line.origin, 'client') === client.value)))

watch(outcome, value => {
  if (value === 'served') {
    reason.value = ''
  }
})

// New lines to page through start on the first page (MON-75): a page kept from another range or filter could be past
// the end, showing none. The page in the address on first load stays, and so does a Refresh's.
watch([museum, range, outcome, reason, site, client], () => {
  table.page = 1
})

// Reading the log again (issue #100): see readAgain().
const KEPT_MS = 60_000
const refreshing = ref(false)
const tryAgainIn = ref<number | null>(null)
const cacheCounts = ref<InstanceType<typeof CacheCounts> | null>(null)
const originCounts = ref<InstanceType<typeof OriginCounts> | null>(null)

watch([museum, range], async ([m, r], before) => {
  loading.value = true
  error.value = ''
  tryAgainIn.value = null
  if (before?.[1] !== undefined) {
    reason.value = '' // a new range has its own reasons; the address's, on first load, stays
    site.value = '' // and its own sites and clients (MON-73)
    client.value = ''
  }
  try {
    report.value = await api.requests(m, r)
  } catch (e) {
    report.value = null
    error.value = problem(e)
  } finally {
    loading.value = false
  }
}, {immediate: true})

// Reading the log again (issue #100): the numbers shown stay while Serena reads, and the counts cards read today's
// counts with them (Serena reads them once for both). Refresh is fresh: it skips Serena's minute (D108), and Serena allows one every 10 seconds per
// museum; inside that it gives the same numbers and says when to try again.
async function readAgain(fresh: boolean) {
  if (refreshing.value || loading.value) {
    return
  }
  refreshing.value = true
  error.value = ''
  try {
    const reads = [api.requests(museum.value, range.value, fresh), cacheCounts.value?.load(fresh),
                   originCounts.value?.load(fresh)] as const
    const [again] = await Promise.all(reads)
    report.value = again
    tryAgainIn.value = fresh ? again.try_again_in : null
  } catch (e) {
    error.value = problem(e)
  } finally {
    refreshing.value = false
  }
}

// Which Refresh was pressed (MON-117): the page's, or the Requests pane's; its "less than 10 seconds" note is by it.
const refreshedFrom = ref<'page' | 'lines'>('page')

function refreshNow(from: 'page' | 'lines') {
  refreshedFrom.value = from
  void readAgain(true)
}

// Kept alive (App.vue): coming back reads again once the numbers shown are over a minute old, through Serena's
// minute, so a quick look elsewhere starts no queries (issue #100).
// Served, Unserved, From the cache or CollectionSpace and By day start collapsed each time the page opens (MON-117):
// now, and each time it's shown again.
collapseOnOpen()
let seen = false
onActivated(() => {
  if (seen) {
    collapseOnOpen()
  }
  if (seen && report.value && Date.now() - Date.parse(report.value.read_at) > KEPT_MS) {
    void readAgain(false)
  }
  seen = true
})
</script>

<style scoped>
.summary-card {
  min-width: 240px;
}
.lead {
  flex: 1 1 400px;
}
.turning :deep(.v-icon) {
  animation: turn 0.8s linear infinite;
}
@keyframes turn {
  to { transform: rotate(360deg); }
}
@media (prefers-reduced-motion: reduce) {
  .turning :deep(.v-icon) {
    animation: none;
    opacity: 0.4;
  }
}
</style>
