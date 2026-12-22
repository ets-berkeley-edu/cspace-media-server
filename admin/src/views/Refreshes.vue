<template>
  <v-container fluid>
    <h1 id="page-title" class="text-h5 mb-4">{{ museumName(museum) }} Past refreshes</h1>
    <p class="mb-4">
      This museum's daily refreshes of the last 30 days, newest first. Click a column's name to sort by it; hover over it for what it holds. Open a refresh
      to see its ETL list, its checks and what an admin can do. "Overridden" shows only the refreshes whose delta
      threshold an admin overrode; each has an orange bar at its left edge.
    </p>
    <LoadError :message="error" />
    <!-- All or only the overridden ones (issue #120), like Alerts' All and Waiting; the menu opens All. -->
    <v-btn-toggle
      id="refreshes-show"
      v-model="show"
      mandatory
      density="compact"
      variant="outlined"
      color="primary"
      aria-label="Show"
      class="mb-3"
    >
      <v-btn id="refreshes-show-all" value="all">All</v-btn>
      <v-btn id="refreshes-show-overridden" value="overridden">Overridden ({{ overridden.length }})</v-btn>
    </v-btn-toggle>
    <v-data-table
      id="refreshes-table"
      :headers="headers"
      :items="listed"
      :sort-by="table.sortBy"
      must-sort
      :items-per-page="table.itemsPerPage"
      :page="table.page"
      :items-per-page-options="PAGE_SIZES"
      :loading="!loaded && !error"
      :row-props="rowProps"
      item-value="refresh_id"
      density="compact"
      :no-data-text="show === 'overridden' ? 'No overridden refreshes in the last 30 days.' : 'No refreshes in the last 30 days.'"
      @update:sort-by="(v: {key: string, order: 'asc' | 'desc'}[]) => table.sortBy = v"
      @update:page="(v: number) => table.page = v"
      @update:items-per-page="(v: number) => table.itemsPerPage = v"
    >
      <!-- Vue 3 keys a template v-for on the template itself; BOA's rules also carry Vue 2's rule against it. -->
      <!-- eslint-disable-next-line vue/no-v-for-template-key -->
      <template v-for="h in headers" :key="h.key" #[`header.${h.key}`]="slot">
        <ColumnHeader v-bind="slot" :help="h.help" :resize="h.time ? 'refreshes' : undefined" />
      </template>
      <template #[`item.refresh_id`]="{item}">
        <router-link :to="{name: 'refresh', params: {museum, refreshId: item.refresh_id}}">{{ item.refresh_id }}</router-link>
      </template>
      <template #[`item.refresh_date`]="{item}">
        <!-- A manual refresh: where its list came from and, when it isn't the refresh's own day, the list's date, in
             words, not colour alone (issue #116, folded into #118). -->
        {{ item.refresh_date }}<v-chip
          v-if="manual(item)"
          class="manual-tag ml-2"
          color="info"
          size="small"
          variant="tonal"
        >
          {{ manual(item) }}
        </v-chip>
      </template>
      <template #[`item.state`]="{item}"><RefreshState :state="item.state" :override="item.override" /><OverrideMark v-if="!byOverride(item)" :override="item.override" /></template>
      <template #[`item.updated_at`]="{item}"><TimeCell :at="item.updated_at" table="refreshes" /></template>
    </v-data-table>
  </v-container>
</template>

<script setup lang="ts">
import {computed, onActivated, ref, watch} from 'vue'
import {useRoute} from 'vue-router'
import {museumName} from '@/session'
import type {RefreshSummary} from '@/api'
import {api, problem} from '@/api'
import {useCheckAgain, working} from '@/checkAgain'
import ColumnHeader from '@/components/ColumnHeader.vue'
import LoadError from '@/components/LoadError.vue'
import OverrideMark from '@/components/OverrideMark.vue'
import RefreshState from '@/components/RefreshState.vue'
import TimeCell from '@/components/TimeCell.vue'
import {PAGE_SIZES, byOverride, refreshStateOf} from '@/words'
import {useQueryValue, useTableState} from '@/tableState'

// Every column has a meaningful order (D94); the state sorts by its label, as shown.
const headers = [
  {title: 'Last change', key: 'updated_at', help: 'When its state last changed.', headerProps: {class: 'time-col'}, time: true},
  {title: 'Refresh', key: 'refresh_id', help: 'The refresh\'s ID: <museum>-<refresh date>-<number>. Opens its page.'},
  {title: 'Refresh date', key: 'refresh_date', help: 'The day, in Pacific time, whose ETL list it brings in. An admin refresh says which day\'s list it used.'},
  {title: 'State', key: 'state', value: (item: RefreshSummary) => refreshStateOf(item), help: 'How far it got: Updated is done; a failed check or update says so, and its page says what an admin can do. Updated by override, or a shield: a check failed and an admin overrode the delta threshold.'},
  {title: 'Rows', key: 'rows', help: 'Rows in its ETL list: one per Blob the ETL lists.'},
]

function manual(item: RefreshSummary): string {
  if (!item.manual) {
    return ''
  }
  const list = item.admin_refresh_from ? 'ETL list' : 'uploaded list'
  const day = item.admin_refresh_date && item.admin_refresh_date !== item.refresh_date ? ` for ${item.admin_refresh_date}` : ''
  return `manual refresh · ${list}${day}`
}

// An overridden refresh (issue #110): a bar in the warning colour down the row's left edge, like a waiting alert's.
function rowProps({item}: {item: RefreshSummary}) {
  return {class: item.override ? 'override-row' : ''}
}

const route = useRoute()
const table = useTableState('', 'updated_at') // its place in the address (October 14, 2026)
// Kept alive, one per museum (App.vue): always this museum's, whichever page the address shows now.
const ownMuseum = String(route.params.museum)
const museum = computed(() => ownMuseum)
const refreshes = ref<RefreshSummary[]>([])
const loaded = ref(false)
const error = ref('')

// All or Overridden (issue #120), in the address as show=overridden. The menu links without it, so it shows All. The
// page is kept alive, so it follows the address each time it's shown.
const show = useQueryValue('show', 'all', ['all', 'overridden'] as const)
const overridden = computed(() => refreshes.value.filter(r => r.override))
const listed = computed(() => show.value === 'overridden' ? overridden.value : refreshes.value)
watch(show, () => {
  table.page = 1
})
watch(() => route.fullPath, () => {
  if (route.name === 'refreshes' && String(route.params.museum) === ownMuseum) {
    show.value = route.query.show === 'overridden' ? 'overridden' : 'all'
  }
})

// While a refresh is checking or updating, the page loads the list again by itself (checkAgain.ts), keeping what it
// shows meanwhile; one that fails leaves the list as it was and tries again.
const after = useCheckAgain(() => load(true))

async function load(background = false) {
  const m = museum.value
  if (!background) {
    loaded.value = false
    error.value = ''
  }
  try {
    refreshes.value = (await api.refreshes(m, background)).refreshes
    loaded.value = true
    error.value = ''
  } catch (e) {
    if (!background) {
      error.value = problem(e)
      after(false)
      return
    }
  }
  after(working(refreshes.value))
}

watch(museum, () => load(), {immediate: true})

// Kept alive (App.vue): coming back shows it as it was, with anything new since.
let shown = false
onActivated(() => {
  if (shown) {
    void load()
  }
  shown = true
})
</script>

<style scoped>
#refreshes-table :deep(tr.override-row > td:first-child) {
  box-shadow: inset 4px 0 0 rgb(var(--v-theme-warning));
}
</style>
