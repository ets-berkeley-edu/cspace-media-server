<template>
  <v-container fluid>
    <h1 id="page-title" class="text-h5 mb-4">{{ museumName(museum) }} Recalls</h1>
    <v-alert
      v-if="note"
      id="recall-note"
      type="info"
      variant="tonal"
      density="compact"
      role="status"
      class="mb-3"
    >
      {{ note }} <router-link :to="{name: 'audit', params: {museum}}">Audit log</router-link>
    </v-alert>
    <p class="mb-3">
      A recall stops Serena serving a Media record's file to the public at once, until CollectionSpace and a later refresh catch up.
      Change the record in CollectionSpace too: a refresh, on a later day, ends the recall once its ETL list
      no longer has the file as public. If the list still has it as public, the recall stays and Serena raises an
      alert, and an admin can release it if CollectionSpace is right. Until a refresh decides it, an admin can cancel a
      recall made by mistake.
    </p>
    <p v-if="page?.staff_images" id="recalls-staff" class="mb-3">
      A recall is for the public only: {{ museumName(museum) }}'s staff, signed in to a portal that shows them internal images, still see
      a recalled one. To hide it from them too, delete the record in CollectionSpace: they stop seeing it within a day.
    </p>
    <!-- Under the explanation, before the tables, outlined red (Richard, October 14, 2026): it only opens the form;
         solid red is kept for the form's own "Recall <n> Media records", which recalls. -->
    <v-btn
      id="recall"
      class="mb-5"
      color="error"
      variant="outlined"
      @click="openForm"
    >
      Recall…
    </v-btn>
    <LoadError :message="error" />

    <h2 class="text-h6 mb-2">Active recalls</h2>
    <v-data-table
      id="active-recalls"
      v-scroll-under
      :headers="activeHeaders"
      :items="page?.active || []"
      :sort-by="activeTable.sortBy"
      must-sort
      :items-per-page="activeTable.itemsPerPage"
      :page="activeTable.page"
      :items-per-page-options="PAGE_SIZES"
      :loading="loading"
      :expanded="openActive"
      item-value="media_csid"
      show-expand
      density="compact"
      no-data-text="No active recalls."
      class="mb-6"
      @update:expanded="(open: string[]) => openActive = open"
      @update:sort-by="(v: {key: string, order: 'asc' | 'desc'}[]) => activeTable.sortBy = v"
      @update:page="(v: number) => activeTable.page = v"
      @update:items-per-page="(v: number) => activeTable.itemsPerPage = v"
    >
      <!-- Vue 3 keys a template v-for on the template itself; BOA's rules also carry Vue 2's rule against it. -->
      <!-- eslint-disable-next-line vue/no-v-for-template-key -->
      <template v-for="h in activeHeaders" :key="h.key" #[`header.${h.key}`]="slot">
        <ColumnHeader v-bind="slot" :help="h.help" :resize="h.time ? 'recalls-active' : undefined" />
      </template>
      <template #[`item.data-table-expand`]="{item, internalItem, isExpanded, toggleExpand}">
        <button
          type="button"
          class="row-expand"
          :aria-expanded="isExpanded(internalItem) ? 'true' : 'false'"
          :aria-label="`${isExpanded(internalItem) ? 'Hide' : 'Show'} the CSIDs of ${numberOrCsid(item)}`"
          @click="toggleExpand(internalItem)"
        >
          {{ isExpanded(internalItem) ? '▾' : '▸' }}
        </button>
      </template>
      <template #[`item.identification_number`]="{item}"><RecordName :number="item.identification_number" :csid="item.media_csid" /></template>
      <template #expanded-row="{columns, item}">
        <tr class="row-details">
          <td :colspan="columns.length">
            <dl class="row-detail">
              <dt>Media CSID</dt>
              <dd><CsidLine :csid="item.media_csid" what="Media CSID" @open="openCsid(item.media_csid, 'Media CSID')" /></dd>
              <!-- eslint-disable-next-line vue/no-v-for-template-key -->
              <template v-for="blob in item.blob_csids" :key="blob">
                <dt>Blob CSID</dt>
                <dd><CsidLine :csid="blob" what="Blob CSID" @open="openCsid(blob, 'Blob CSID')" /></dd>
              </template>
              <dt />
              <dd><router-link :to="{name: 'lookup', params: {museum}, query: {q: item.media_csid}}">Media look up</router-link></dd>
            </dl>
          </td>
        </tr>
      </template>

      <template #[`item.at`]="{item}"><TimeCell :at="item.at" table="recalls-active" /></template>
      <template #[`item.kept_by`]="{item}">
        <template v-if="item.kept_by">
          <v-chip size="small" color="error" variant="tonal">Still public in CollectionSpace</v-chip>
          <div class="text-medium-emphasis text-no-wrap">kept by <RefreshLink :id="item.kept_by" /></div>
        </template>
        <v-chip
          v-else
          size="small"
          color="info"
          variant="tonal"
        >
          Waiting for a later refresh
        </v-chip>
      </template>
      <template #[`item.actions`]="{item}">
        <v-btn
          v-if="item.kept_by"
          class="release"
          size="small"
          variant="outlined"
          @click="openEnd(item, 'release')"
        >
          Release…
        </v-btn>
        <v-btn
          v-else
          class="cancel-recall"
          size="small"
          variant="outlined"
          @click="openEnd(item, 'cancel')"
        >
          Cancel recall…
        </v-btn>
      </template>
    </v-data-table>

    <h2 class="text-h6 mb-2">Ended in the last {{ page?.days || 30 }} days</h2>
    <v-data-table
      id="ended-recalls"
      :headers="endedHeaders"
      :items="ended"
      :sort-by="endedTable.sortBy"
      must-sort
      :items-per-page="endedTable.itemsPerPage"
      :page="endedTable.page"
      :items-per-page-options="PAGE_SIZES"
      :expanded="openEnded"
      item-value="row_key"
      show-expand
      density="compact"
      no-data-text="None."
      @update:expanded="(open: string[]) => openEnded = open"
      @update:sort-by="(v: {key: string, order: 'asc' | 'desc'}[]) => endedTable.sortBy = v"
      @update:page="(v: number) => endedTable.page = v"
      @update:items-per-page="(v: number) => endedTable.itemsPerPage = v"
    >
      <!-- Vue 3 keys a template v-for on the template itself; BOA's rules also carry Vue 2's rule against it. -->
      <!-- eslint-disable-next-line vue/no-v-for-template-key -->
      <template v-for="h in endedHeaders" :key="h.key" #[`header.${h.key}`]="slot">
        <ColumnHeader v-bind="slot" :help="h.help" :resize="h.time ? 'recalls-ended' : undefined" />
      </template>
      <template #[`item.at`]="{item}"><TimeCell :at="item.at" table="recalls-ended" /></template>
      <template #[`item.action`]="{item}">
        <template v-if="item.action === 'recall_release'">Released</template>
        <template v-else-if="item.action === 'recall_cancel'">Cancelled</template>
        <template v-else-if="item.by.startsWith('refresh ')">Ended by refresh <RefreshLink :id="item.by.slice(8)" /></template>
        <template v-else>Ended by a refresh</template>
      </template>
      <template #[`item.by`]="{item}">{{ actorOf(item.by) }}</template>
      <template #[`item.data-table-expand`]="{item, internalItem, isExpanded, toggleExpand}">
        <button
          type="button"
          class="row-expand"
          :aria-expanded="isExpanded(internalItem) ? 'true' : 'false'"
          :aria-label="`${isExpanded(internalItem) ? 'Hide' : 'Show'} the CSIDs of ${numberOrCsid(item)}`"
          @click="toggleExpand(internalItem)"
        >
          {{ isExpanded(internalItem) ? '▾' : '▸' }}
        </button>
      </template>
      <template #[`item.identification_number`]="{item}"><RecordName :number="item.identification_number" :csid="item.media_csid" /></template>
      <template #expanded-row="{columns, item}">
        <tr class="row-details">
          <td :colspan="columns.length">
            <dl class="row-detail">
              <dt>Media CSID</dt>
              <dd><CsidLine :csid="item.media_csid" what="Media CSID" @open="openCsid(item.media_csid, 'Media CSID')" /></dd>
              <!-- eslint-disable-next-line vue/no-v-for-template-key -->
              <template v-for="blob in blobsOf(item)" :key="blob">
                <dt>Blob CSID</dt>
                <dd><CsidLine :csid="blob" what="Blob CSID" @open="openCsid(blob, 'Blob CSID')" /></dd>
              </template>
              <dt />
              <dd><router-link :to="{name: 'lookup', params: {museum}, query: {q: item.media_csid}}">Media look up</router-link></dd>
            </dl>
          </td>
        </tr>
      </template>
      <template #[`item.details`]="{item}">{{ item.details.reason || item.details.why || '' }}</template>
    </v-data-table>
    <FileDialog :file="shownFile" @close="shownFile = null" />

    <RecallDialog
      v-model="form"
      :museum="museum"
      :page="page"
      @recalled="recalled"
    />

    <!-- Release (a recall a refresh kept, D119) and Cancel recall (one no refresh has decided yet, D148) share it. -->
    <v-dialog v-model="ending" max-width="560">
      <v-card>
        <v-card-title>{{ endMode === 'release' ? 'Release a recall' : 'Cancel a recall' }}</v-card-title>
        <v-card-text>
          <p v-if="endMode === 'release'" class="mb-3">
            Refresh {{ endOf?.kept_by }} still lists Media record {{ endOf?.media_csid }} as public. Release the
            recall only if CollectionSpace is right and the file should be served again.
          </p>
          <p v-else class="mb-3">
            No refresh has decided the recall of Media record {{ endOf?.media_csid }} yet. Cancel it only if it was a
            mistake: Serena serves its files again at once.
          </p>
          <ReasonField
            :id="`${endMode}-reason`"
            ref="endReasonField"
            v-model="endReason"
            recorded="the audit log and the alert emailed to the team"
          />
          <v-alert v-if="formError" type="error" density="compact">{{ formError }}</v-alert>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn variant="outlined" @click="ending = false">Keep the recall</v-btn>
          <v-btn
            :id="`${endMode}-confirm`"
            color="error"
            variant="flat"
            :loading="busy"
            @click="confirmEnd"
          >
            {{ endMode === 'release' ? 'Release' : 'Cancel recall' }}
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
  </v-container>
</template>

<script setup lang="ts">
import {computed, onActivated, onDeactivated, ref, watch} from 'vue'
import type {Directive} from 'vue'
import {useRoute} from 'vue-router'
import {museumName} from '@/session'
import type {EndedRecall, Recall, RecallDone, RecallsPage} from '@/api'
import {api, problem} from '@/api'
import FileDialog from '@/components/FileDialog.vue'
import type {ShownFile} from '@/components/FileDialog.vue'
import ColumnHeader from '@/components/ColumnHeader.vue'
import CsidLine from '@/components/CsidLine.vue'
import LoadError from '@/components/LoadError.vue'
import ReasonField from '@/components/ReasonField.vue'
import RecallDialog from '@/components/RecallDialog.vue'
import RecordName from '@/components/RecordName.vue'
import RefreshLink from '@/components/RefreshLink.vue'
import TimeCell from '@/components/TimeCell.vue'
import {PAGE_SIZES, actorOf, short} from '@/words'
import {useTableState} from '@/tableState'

// The state as a tag, and the one action a recall allows in its own column at the right (D155).
// Each row opens (▸) to show its Media CSID and Blob CSID; the first column names the record as staff know it, by its
// identification number (Richard, October 14, 2026).
const NUMBER_HELP = 'The Media record\'s identification number in CollectionSpace, read when it was recalled (its shortened Media CSID if it has none). ▸ shows its Media CSID and Blob CSID.'
const activeHeaders = [
  {title: '', key: 'data-table-expand', sortable: false},
  {title: 'Recalled', key: 'at', help: 'When the admin recalled it.', headerProps: {class: 'time-col'}, time: true},
  {title: 'Identification number', key: 'identification_number', help: NUMBER_HELP,
   value: (r: Recall) => r.identification_number || r.media_csid},
  {title: 'By', key: 'by', help: 'The admin who recalled it.'},
  {title: 'Reason', key: 'reason', help: 'The reason the admin gave.'},
  {title: 'State', key: 'kept_by', help: 'Waiting for a later refresh: no refresh has decided it yet, so it can be cancelled. Still public in CollectionSpace: a refresh on a later day still listed the file as public, so the recall stays until it\'s released.'},
  // Its buttons stay at the table's right edge, in view, when the table is wider than the window (MON-117).
  {title: '', key: 'actions', sortable: false, align: 'end' as const, fixed: 'end' as const}
]
const endedHeaders = [
  {title: '', key: 'data-table-expand', sortable: false},
  {title: 'Ended', key: 'at', help: 'When the recall ended.', headerProps: {class: 'time-col'}, time: true},
  {title: 'Identification number', key: 'identification_number', help: NUMBER_HELP,
   value: (r: EndedRow) => r.identification_number || r.media_csid},
  {title: 'How', key: 'action', help: 'Ended by a refresh (its ETL list no longer had the file as public), released, or cancelled.'},
  {title: 'By', key: 'by', help: 'The admin who released or cancelled it, or Serena for a refresh.'},
  {title: 'Why', key: 'details', sortable: false, help: 'The admin\'s reason, or why the refresh ended it.'}
]

const route = useRoute()
// Each table's place in the address (October 14, 2026): a.sort, a.page, … and e.sort, e.page, ….
const activeTable = useTableState('a.', 'at')
const endedTable = useTableState('e.', 'at')
// Kept alive, one per museum (App.vue): always this museum's, whichever page the address shows now.
const ownMuseum = String(route.params.museum)
const museum = computed(() => ownMuseum)
const shownFile = ref<ShownFile | null>(null)

// A Media record's or Blob's CSID opens its file, the largest size the museum serves, in a dialog (D145), titled
// "Media CSID" or "Blob CSID" above the CSID: a CSID shown next to a label is always called that.
function openCsid(csid: string, what: 'Media CSID' | 'Blob CSID') {
  shownFile.value = {
    title: what,
    name: csid,
    url: what === 'Blob CSID' ? api.blobPreviewUrl(museum.value, csid, 'full') : api.previewUrl(museum.value, csid, 'full'),
    lookup: csid
  }
}
const page = ref<RecallsPage | null>(null)
const openActive = ref<string[]>([])
const openEnded = ref<string[]>([])

// An ended recall's row: its audit entry, with the identification number and Blobs it recorded.
type EndedRow = EndedRecall & {row_key: string, identification_number: string | null}
const ended = computed<EndedRow[]>(() => (page.value?.ended || []).map(e => ({
  ...e, row_key: `${e.at}#${e.media_csid}`,
  identification_number: typeof e.details.identification_number === 'string' ? e.details.identification_number : null
})))

function blobsOf(row: EndedRow): string[] {
  const blobs = row.details.blob_csids
  return Array.isArray(blobs) ? blobs.filter((b): b is string => typeof b === 'string') : []
}

function numberOrCsid(row: {identification_number: string | null, media_csid: string}): string {
  return row.identification_number || row.media_csid
}
const loading = ref(false)
const error = ref('')

const form = ref(false)
const note = ref<string | null>(null)
const busy = ref(false)
const formError = ref('')
const ending = ref(false)
const endMode = ref<'release' | 'cancel'>('release')
const endOf = ref<Recall | null>(null)
const endReason = ref('')
const endReasonField = ref<InstanceType<typeof ReasonField> | null>(null)

async function load() {
  loading.value = true
  error.value = ''
  try {
    page.value = await api.recalls(museum.value)
  } catch (e) {
    error.value = problem(e)
  } finally {
    loading.value = false
  }
}

watch(museum, load, {immediate: true})

function openForm() {
  note.value = null
  form.value = true
}

// What the recall did, under the page's title until the admin leaves or recalls again (MON-118).
function recalled(done: RecallDone) {
  const n = done.recalled.length
  const skipped = done.recalled_meanwhile
  const left = done.not_found.length
    + done.records.filter(r => r.recalled && !skipped.some(m => m.media_csid === r.media_csid)).length
  const by = [...new Set(skipped.map(m => m.by || 'another admin'))].join(', ')
  note.value = [
    `Recalled ${n.toLocaleString('en-US')} Media record${n === 1 ? '' : 's'}.`,
    skipped.length ? `${skipped.length} more you chose ${skipped.length === 1 ? 'was' : 'were'} recalled meanwhile by ${by}, so skipped (${skipped.map(m => short(m.media_csid)).join(', ')}).` : '',
    left ? `${left} ${left === 1 ? 'entry you gave wasn\'t' : 'entries you gave weren\'t'} recalled.` : ''
  ].filter(Boolean).join(' ')
  void load()
}

function openEnd(recall: Recall, mode: 'release' | 'cancel') {
  endMode.value = mode
  endOf.value = recall
  endReason.value = ''
  endReasonField.value?.reset()
  formError.value = ''
  ending.value = true
}

async function confirmEnd() {
  if (!endOf.value || !endReasonField.value?.check()) {
    return
  }
  busy.value = true
  formError.value = ''
  try {
    const end = endMode.value === 'release' ? api.release : api.cancelRecall
    await end(museum.value, endOf.value.media_csid, endReason.value.trim())
    ending.value = false
    await load()
  } catch (e) {
    formError.value = problem(e)
  } finally {
    busy.value = false
  }
}

// Kept alive (App.vue): coming back shows it as it was, with any change since.
let shown = false
// Active recalls' buttons stay at the table's right edge (MON-117): while columns pass beneath them, a shadow says so.
function markUnder(table: HTMLElement) {
  const wrap = table.querySelector<HTMLElement>('.v-table__wrapper')
  table.classList.toggle('scrolled-under', !!wrap && wrap.scrollLeft + wrap.clientWidth < wrap.scrollWidth - 1)
}
// On scrolling, and whenever the window or a column (its time column, say) changes the table's width.
const watching = new WeakMap<HTMLElement, ResizeObserver>()
const vScrollUnder: Directive<HTMLElement> = {
  mounted(table) {
    const mark = () => markUnder(table)
    const wrap = table.querySelector<HTMLElement>('.v-table__wrapper')
    const observer = new ResizeObserver(mark)
    watching.set(table, observer)
    for (const el of [wrap, wrap?.querySelector('table')]) {
      if (el) {
        observer.observe(el)
      }
    }
    wrap?.addEventListener('scroll', mark, {passive: true})
    mark()
  },
  updated: table => markUnder(table),
  unmounted: table => watching.get(table)?.disconnect()
}

onActivated(() => {
  if (shown) {
    void load()
  }
  shown = true
})
onDeactivated(() => { note.value = null })
</script>

<style scoped>
#active-recalls.scrolled-under :deep(.v-data-table-column--fixed-end) {
  box-shadow: -6px 0 6px -4px rgba(0, 0, 0, 0.25);
}
.row-expand {
  width: 24px;
  height: 24px;
  border: 1px solid rgba(var(--v-border-color), 0.35);
  border-radius: 4px;
  background: none;
  color: inherit;
  cursor: pointer;
  font-size: 0.75rem;
}
.row-detail {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 2px 14px;
  margin: 2px 0 6px;
  font-size: 0.85rem;
}
.row-detail dt {
  color: rgba(var(--v-theme-on-surface), 0.6);
}
</style>
