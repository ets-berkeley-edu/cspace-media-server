<template>
  <!-- Where the range's requests came from (MON-73, mockup version 72): Top referring sites and Requests by client, in
       a row of their own, side by side when there's room. Sites and clients are shown as text, never links: the
       sender sets them. -->
  <div class="d-flex flex-wrap align-start ga-4 mb-4">
    <CollapsiblePane
      id="requests-sites"
      pane="sites"
      title="Top referring sites"
      class="origin-card"
    >
      <template #summary>{{ sitesSummary }}</template>
      <v-table id="requests-sites-table" density="compact">
        <thead>
          <tr><th>Referring site</th><th>Requests</th><th>Served</th><th>Unserved</th><th>Unserved, by reason</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in sites" :key="row.kind + (row.key || '')">
            <td>
              <span v-if="row.kind === 'site'" :title="row.key">{{ siteText(row.key || '') }}</span>
              <span v-else class="text-medium-emphasis">{{ label(row) }}</span>
            </td>
            <td>{{ n(row.requests) }}</td>
            <td>{{ n(row.served) }}</td>
            <td>{{ n(row.unserved_total) }}</td>
            <td>{{ reasons(row) }}</td>
          </tr>
          <tr v-if="!sites.length"><td colspan="5">No requests in this range.</td></tr>
        </tbody>
      </v-table>
      <p class="text-medium-emphasis mt-2 mb-0">
        The page that linked to the file, as its scheme and host only (https:// left out), from the request's
        <code>Referer</code> header; the sender sets it, so it's shown as text, not a link. No referring site: typed or
        bookmarked, an app or a crawler, or a site that sends none. These are requests that reached Serena, not page
        views: a browser that already has the file doesn't ask again.
      </p>
    </CollapsiblePane>
    <CollapsiblePane
      id="requests-clients"
      pane="clients"
      title="Requests by client"
      class="origin-card"
    >
      <template #summary>{{ clientsSummary }}</template>
      <v-table id="requests-clients-table" density="compact">
        <thead>
          <tr><th>Client</th><th>Type</th><th>Requests</th><th>Served</th><th>Unserved</th><th>No referring site</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in clients" :key="row.kind + (row.key || '')">
            <td>
              <template v-if="row.kind === 'client'">{{ row.key }}</template>
              <span v-else class="text-medium-emphasis">{{ label(row) }}</span>
            </td>
            <td>{{ row.type ? CLIENT_TYPE_WORDS[row.type] : '' }}</td>
            <td>{{ n(row.requests) }}</td>
            <td>{{ n(row.served) }}</td>
            <td :title="reasons(row) || undefined">{{ n(row.unserved_total) }}</td>
            <td>{{ row.kind === 'not_recorded' ? '' : n(row.no_referrer || 0) }}</td>
          </tr>
          <tr v-if="!clients.length"><td colspan="6">No requests in this range.</td></tr>
        </tbody>
      </v-table>
      <p class="text-medium-emphasis mt-2 mb-0">
        A short family from the request's <code>User-Agent</code> header, never the whole header. Any client can say
        it's another, so a crawler or script may be counted as a browser. Hover over an Unserved count for its reasons.
      </p>
    </CollapsiblePane>
  </div>
</template>

<script setup lang="ts">
import {computed} from 'vue'
import type {OriginRow} from '@/api'
import CollapsiblePane from '@/components/CollapsiblePane.vue'
import {CLIENT_TYPE_WORDS, reasonOf, siteText} from '@/words'

const props = defineProps<{sites: OriginRow[], clients: OriginRow[]}>()

const n = (value: number) => value.toLocaleString('en-US')
const share = (part: number, whole: number) => whole ? `${Math.round(100 * part / whole)}%` : '–'
const total = (rows: OriginRow[]) => rows.reduce((sum, row) => sum + row.requests, 0)

// Collapsed (MON-113): the site with the most requests, how many sites, and the shares with no referring site and
// not recorded.
const sitesSummary = computed(() => {
  const all = total(props.sites)
  if (!all) {
    return 'No requests in this range.'
  }
  const top = props.sites.find(row => row.kind === 'site')
  const count = props.sites.reduce((sum, row) => sum + (row.kind === 'site' ? 1 : row.kind === 'other' ? row.sites || 0 : 0), 0)
  const of = (kind: OriginRow['kind']) => props.sites.find(row => row.kind === kind)?.requests || 0
  return [top ? `most from ${siteText(top.key || '')} (${share(top.requests, all)})` : '',
          `${n(count)} site${count === 1 ? '' : 's'}`, `no referring site ${share(of('none'), all)}`,
          of('not_recorded') ? `not recorded ${share(of('not_recorded'), all)}` : ''].filter(Boolean).join(' · ')
})

// Collapsed (MON-113): how many clients, and browsers, crawlers and scripts as shares of the requests.
const clientsSummary = computed(() => {
  const all = total(props.clients)
  if (!all) {
    return 'No requests in this range.'
  }
  const count = props.clients.filter(row => row.kind === 'client').length
  const of = (type: OriginRow['type']) => total(props.clients.filter(row => row.kind !== 'not_recorded' && row.type === type))
  return [`${n(count)} client${count === 1 ? '' : 's'}`,
          ...(['browser', 'crawler', 'script'] as const).map(t => `${CLIENT_TYPE_WORDS[t].toLowerCase()}s ${share(of(t), all)}`)].join(' · ')
})

/** A row that isn't one site or client. */
function label(row: OriginRow): string {
  if (row.kind === 'other') {
    return `Other sites (${n(row.sites || 0)})`
  }
  if (row.kind === 'none') {
    return row.type === undefined ? 'No referring site' : 'No User-Agent'
  }
  return 'Not recorded'
}

/** The row's unserved requests by reason, most first. */
function reasons(row: OriginRow): string {
  return Object.entries(row.unserved).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([r, count]) => `${reasonOf(r)} ${n(count)}`).join(', ')
}
</script>

<style scoped>
.origin-card {
  flex: 1 1 600px; /* side by side only where the reasons column fits (mockup version 72) */
  min-width: 0;
}
</style>
