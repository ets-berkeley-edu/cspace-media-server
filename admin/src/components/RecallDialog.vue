<template>
  <v-dialog
    :model-value="modelValue"
    max-width="1000"
    scrollable
    @update:model-value="(open: boolean) => emit('update:modelValue', open)"
  >
    <v-card id="recall-dialog">
      <v-card-title>Recall Media records</v-card-title>
      <v-card-text v-if="!summary">
        <p class="mb-3">
          Give up to {{ page?.max_in_box || 12 }} Media records, one per line, or a text file of up to
          {{ (page?.max_in_file || 1000).toLocaleString('en-US') }}: each by its identification number, its Media CSID or
          its Blob CSID. A file's path or URL works too: it's cut down to its CSID as you paste it. Nothing is recalled
          until you confirm.
        </p>
        <v-textarea
          id="recall-csids"
          v-model="box"
          label="Identification numbers, CSIDs, paths or URLs"
          rows="6"
          :disabled="!!file"
          @paste="pasted"
        />
        <v-file-input
          id="recall-file"
          v-model="file"
          label="Or a text file, one per line"
          accept=".txt,text/plain"
          show-size
        />
        <v-alert v-if="formError" type="error" density="compact">{{ formError }}</v-alert>
      </v-card-text>
      <v-card-text v-else class="recall-body">
        <!-- CollectionSpace changed since the preview, or the recall failed. -->
        <v-alert
          v-if="formError"
          id="recall-problem"
          type="error"
          density="compact"
          class="mb-2"
        >
          {{ formError }}
        </v-alert>
        <div
          v-if="skipped.length || summary.shared.length"
          class="recall-top"
          tabindex="0"
          role="region"
          :aria-label="summary.shared.length ? 'Records to choose from, and what isn\'t recalled' : 'Not recalled'"
        >
          <div
            v-if="skipped.length"
            id="recall-not-found"
            ref="notRecalled"
            class="not-recalled"
            role="group"
            aria-labelledby="recall-not-found-heading"
          >
            <h3 id="recall-not-found-heading"><span class="not-mark" aria-hidden="true">!</span>{{ wontBe }}</h3>
            <table>
              <thead><tr><th>You gave</th><th>Why it isn't recalled</th></tr></thead>
              <tbody>
                <tr v-for="n in skipped" :key="n.entry">
                  <td>
                    <LookUpCsid
                      v-if="n.recalled && isCsid(n.entry)"
                      :museum="museum"
                      :csid="n.entry"
                      whole
                    />
                    <span v-else class="entry" :title="n.entry">{{ shortPath(n.entry) }}</span>
                  </td>
                  <td class="why">{{ n.message }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <RecallChoice
            v-for="s in summary.shared"
            :key="s.number"
            :museum="museum"
            :shared="s"
            :picks="picks"
            :open="openNumbers.has(s.number)"
            @update:open="(open: boolean) => open ? openNumbers.add(s.number) : openNumbers.delete(s.number)"
            @choose="choose"
            @full="openFull"
          />
        </div>
        <RecallList
          :museum="museum"
          :rows="rows"
          :choices="summary.shared.length > 0"
          :view="view"
          :came-from="cameFrom"
          @full="openFull"
        >
          <div class="recall-line">
            <span><strong>{{ what }} to recall.</strong><template v-if="rows.length"> Click a thumbnail to see the full size.</template></span>
            <button
              v-if="skipped.length"
              id="recall-not-found-link"
              type="button"
              class="not-pill"
              @click="notRecalled?.scrollIntoView?.({block: 'nearest'})"
            >
              ! {{ skipped.length }} not recalled
            </button>
          </div>
        </RecallList>
        <p v-if="confirmable && page?.staff_images" id="recall-staff" class="my-2">
          This hides {{ rows.length === 1 ? 'it' : 'them' }} from the public only. Staff signed in to a portal that shows them internal images still see
          {{ rows.length === 1 ? 'it' : 'them' }}.
        </p>
        <ReasonField
          v-if="confirmable"
          id="recall-reason"
          ref="recallReason"
          v-model="reason"
          class="recall-reason"
          recorded="the audit log and the alert emailed to the team"
        />
      </v-card-text>
      <v-card-actions class="actions">
        <div v-if="summary" class="foot-notes">
          <span v-if="skipped.length" id="recall-wont-be" class="not-foot">{{ wontBe }}{{ rows.length ? '; they\'ll be in the audit log' : '' }}</span>
          <span id="recall-undecided" class="undecided" role="status">{{ undecided }}</span>
        </div>
        <v-spacer v-else />
        <v-btn variant="outlined" @click="emit('update:modelValue', false)">Cancel</v-btn>
        <v-btn
          v-if="summary"
          id="recall-change"
          variant="outlined"
          @click="change"
        >
          Change the list
        </v-btn>
        <v-btn
          v-if="!summary"
          id="recall-summarize"
          color="primary"
          variant="flat"
          :loading="busy"
          @click="summarize"
        >
          Preview recall
        </v-btn>
        <v-btn
          v-else-if="confirmable"
          id="recall-confirm"
          color="error"
          variant="flat"
          :loading="busy"
          :disabled="!rows.length"
          @click="confirm"
        >
          Recall {{ what }}
        </v-btn>
      </v-card-actions>
      <v-dialog v-model="full" max-width="1200">
        <v-card v-if="fullRecord">
          <v-card-title>{{ fullRecord.csid }}</v-card-title>
          <v-card-text>
            <a
              v-if="fullRecord.kind === 'pdf'"
              id="full-pdf"
              :href="api.previewUrl(museum, fullRecord.csid, 'full')"
              target="_blank"
              rel="noopener"
            >Open the document</a>
            <img
              v-else
              id="full-image"
              class="full-image"
              :src="api.previewUrl(museum, fullRecord.csid, 'full')"
              alt=""
            >
          </v-card-text>
          <v-card-actions><v-spacer /><v-btn id="full-close" variant="outlined" @click="full = false">Close</v-btn></v-card-actions>
        </v-card>
      </v-dialog>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import {computed, reactive, ref, watch} from 'vue'
import type {RecallDone, RecallSummary, RecallsPage} from '@/api'
import {ApiError, api, problem} from '@/api'
import LookUpCsid from '@/components/LookUpCsid.vue'
import ReasonField from '@/components/ReasonField.vue'
import RecallChoice from '@/components/RecallChoice.vue'
import RecallList from '@/components/RecallList.vue'
import type {ListView} from '@/recallList'
import {confirmBody, rowsOf, skippedOf, undecidedOf} from '@/recallList'
import {csidsOfText, entriesOf, isCsid, shortPath} from '@/words'

// Recall Media records (design: Recalls): the list the admin gives, then the preview, where nothing is recalled until
// they confirm. Since MON-118 an entry may be an identification number, which several Media records can share: the
// admin chooses which in the preview.
const props = defineProps<{modelValue: boolean, museum: string, page: RecallsPage | null}>()
const emit = defineEmits<{'update:modelValue': [open: boolean], recalled: [done: RecallDone]}>()

const box = ref('')
const file = ref<File | File[] | null>(null)
const summary = ref<RecallSummary | null>(null)
const reason = ref('')
const busy = ref(false)
const formError = ref('')
const picks = reactive(new Set<string>()) // the Media CSIDs chosen for shared numbers
const openNumbers = reactive(new Set<string>()) // the numbers whose boxes show all their records
const view = reactive<ListView>({sort: {key: null, desc: false}, height: 0, gaveWidth: 'narrowest'})
// Each CSID the form cut out of a path or URL, and that path (without its host, query string or PDF link suffix).
const cameFrom = reactive<Record<string, string>>({})
const recallReason = ref<InstanceType<typeof ReasonField> | null>(null)
const notRecalled = ref<HTMLElement | null>(null)
const full = ref(false)
const fullRecord = ref<{csid: string, kind: string | null} | null>(null)
let sent = ''

const rows = computed(() => summary.value ? rowsOf(summary.value, picks) : [])
const skipped = computed(() => summary.value ? skippedOf(summary.value) : [])
const confirmable = computed(() => rows.value.length > 0 || !!summary.value?.shared.length)
const what = computed(() => `${rows.value.length.toLocaleString('en-US')} Media record${rows.value.length === 1 ? '' : 's'}`)
const wontBe = computed(() => `${skipped.value.length === 1 ? '1 entry' : `${skipped.value.length} entries`} won't be recalled`)
const undecided = computed(() => {
  const numbers = summary.value ? undecidedOf(summary.value, picks) : []
  return !numbers.length ? '' : `Nothing chosen for ${numbers.length === 1 ? '1 number' : `${numbers.length} numbers`}: `
    + numbers.slice(0, 3).join('; ') + (numbers.length > 3 ? `; and ${numbers.length - 3} more` : '')
})

// Opened again, it starts afresh.
watch(() => props.modelValue, open => {
  if (!open) {
    return
  }
  for (const csid of Object.keys(cameFrom)) {
    delete cameFrom[csid]
  }
  box.value = ''
  file.value = null
  summary.value = null
  reason.value = ''
  formError.value = ''
  picks.clear()
  openNumbers.clear()
  Object.assign(view, {sort: {key: null, desc: false}, height: 0, gaveWidth: 'narrowest'})
})

// A pasted path or URL is cut down to its CSID at once, so the PDF link suffix (a visitor's email) never stays in the box.
function pasted() {
  setTimeout(() => { box.value = csidsOfText(box.value, props.museum, cameFrom) })
}

// Paths and URLs are cut down again before anything is sent: typed ones and a file's.
async function textToSend(): Promise<string | null> {
  const chosen = Array.isArray(file.value) ? file.value[0] : file.value
  if (chosen) {
    return csidsOfText(await chosen.text(), props.museum, cameFrom)
  }
  box.value = csidsOfText(box.value, props.museum, cameFrom)
  const most = props.page?.max_in_box || 12
  if (entriesOf(box.value).length > most) {
    formError.value = `More than ${most} Media records: use a text file instead.`
    return null
  }
  return box.value
}

async function summarize() {
  formError.value = ''
  const text = await textToSend()
  if (text === null) {
    return
  }
  if (!text.trim()) {
    formError.value = 'Give at least one identification number, CSID, path or URL.'
    return
  }
  busy.value = true
  try {
    sent = text
    show(await api.recallSummary(props.museum, text))
  } catch (e) {
    formError.value = problem(e)
  } finally {
    busy.value = false
  }
}

/** Shows a summary, keeping the choices of the records it still lists. */
function show(found: RecallSummary) {
  const listed = new Set(found.shared.flatMap(s => s.records.map(r => r.media_csid)))
  for (const csid of [...picks].filter(c => !listed.has(c))) {
    picks.delete(csid)
  }
  summary.value = found
}

function change() {
  formError.value = ''
  summary.value = null
}

function choose(csids: string[], on: boolean) {
  for (const csid of csids) {
    if (on) {
      picks.add(csid)
    } else {
      picks.delete(csid)
    }
  }
}

async function confirm() {
  if (!summary.value || !recallReason.value?.check()) {
    return
  }
  busy.value = true
  formError.value = ''
  try {
    const done = await api.recall(props.museum, confirmBody(sent, reason.value.trim(), summary.value, picks))
    emit('update:modelValue', false)
    emit('recalled', done)
  } catch (e) {
    formError.value = problem(e)
    // CollectionSpace changed since the preview: nothing was recalled, and the answer is a new preview.
    const again = e instanceof ApiError && e.status === 409 ? (e.data as {summary?: RecallSummary} | null)?.summary : null
    if (again) {
      show(again)
    }
  } finally {
    busy.value = false
  }
}

function openFull(csid: string, kind: string | null) {
  fullRecord.value = {csid, kind}
  full.value = true
}
</script>

<style scoped>
/* The preview: the choices and "Not recalled" scroll in .recall-top; the list of what will be recalled, the reason and
   the buttons stay put. In a very short window, the whole body scrolls too. */
.recall-body {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow-y: auto;
}
.recall-body > * {
  flex: none;
}
.recall-body > .recall-top {
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 8px;
  flex: 0 1 auto;
  overflow-y: auto;
  padding: 8px 12px;
}
.recall-top > :last-child {
  margin-bottom: 0;
}
.recall-line {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  justify-content: space-between;
  margin: 12px 0 6px;
}
.not-recalled {
  margin: 0 0 12px;
}
.not-recalled h3 {
  align-items: center;
  color: rgb(var(--v-theme-error));
  display: flex;
  font-size: 0.95rem;
  gap: 6px;
  margin: 0 0 6px;
}
.not-mark {
  background: rgb(var(--v-theme-error));
  border-radius: 50%;
  color: #fff;
  display: inline-grid;
  flex: none;
  font-size: 0.75rem;
  height: 18px;
  place-items: center;
  width: 18px;
}
.not-recalled table {
  background: rgb(var(--v-theme-surface));
  border: 1px solid rgb(var(--v-theme-error));
  border-collapse: separate;
  border-radius: 6px;
  border-spacing: 0;
  font-size: 0.85rem;
  overflow: hidden;
  width: 100%;
}
.not-recalled th {
  background: rgba(var(--v-theme-error), 0.1);
  color: rgb(var(--v-theme-error));
  text-align: left;
  white-space: nowrap;
}
.not-recalled th,
.not-recalled td {
  border-bottom: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  padding: 6px 10px;
  vertical-align: top;
}
.not-recalled tr:last-child td {
  border-bottom: 0;
}
.entry {
  font-family: monospace;
  font-weight: 600;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.why {
  color: rgb(var(--v-theme-error));
}
.not-pill {
  background: rgba(var(--v-theme-error), 0.1);
  border: 1px solid rgb(var(--v-theme-error));
  border-radius: 12px;
  color: rgb(var(--v-theme-error));
  cursor: pointer;
  font-size: 0.85rem;
  font-weight: 600;
  padding: 1px 10px;
}
/* The buttons stay on one line, whatever the notes beside them say; on a phone, they go under the notes. */
.foot-notes {
  display: flex;
  flex: 1 1 0;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  padding-left: 16px;
}
.actions > .v-btn {
  flex: none;
}
@media (max-width: 760px) {
  .actions {
    flex-wrap: wrap;
  }
  .foot-notes {
    flex-basis: 100%;
  }
}
.not-foot {
  color: rgb(var(--v-theme-error));
  font-size: 0.85rem;
  font-weight: 600;
}
.undecided {
  color: rgb(var(--v-theme-warning));
  font-size: 0.85rem;
  overflow-wrap: anywhere;
}
.full-image {
  display: block;
  max-width: 100%;
}
</style>
