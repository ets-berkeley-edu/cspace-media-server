<template>
  <div class="recall-lower">
    <!-- The double arrow above the list, upright: drag it, or select it and press ↑ or ↓. -->
    <div
      v-if="sized"
      id="recall-list-grip"
      ref="heightGrip"
      class="row-resize"
      :class="{dragging: draggingHeight}"
      role="separator"
      aria-orientation="horizontal"
      tabindex="0"
      aria-controls="recall-list"
      aria-label="Height of the list of Media records to recall: drag, or use the arrow keys"
      :aria-valuemin="height.least"
      :aria-valuemax="height.most"
      :aria-valuenow="height.now"
      :aria-valuetext="`${height.now} pixels high`"
      title="Drag to make the list taller or shorter; double-click for its tallest or shortest"
      @pointerdown="dragHeight"
      @keydown="heightKey"
      @dblclick="setHeight(height.now < height.most ? 1e6 : 0)"
    >
      <svg v-bind="ICON"><path :d="ARROW" /></svg>
    </div>
    <slot />
    <div
      id="recall-list"
      ref="wrap"
      class="recall-list"
      tabindex="0"
      role="region"
      aria-label="Media records to recall"
      :style="sized && height.now ? {height: `${height.now}px`} : {}"
    >
      <table id="recall-summary" ref="table">
        <thead>
          <tr>
            <th><span class="visually-hidden">Picture</span></th>
            <th
              v-for="h in HEADINGS"
              :key="h.key"
              :class="{'gave-col': h.key === 'gave'}"
              :aria-sort="view.sort.key !== h.key ? 'none' : view.sort.desc ? 'descending' : 'ascending'"
            >
              <button
                type="button"
                class="sort"
                :class="{on: view.sort.key === h.key}"
                :title="view.sort.key === h.key && view.sort.desc ? 'Back to the order of your list' : `Sort by ${h.title}`"
                @click="sortBy(h.key)"
              >
                {{ h.title }}<span class="arrow" aria-hidden="true">{{ view.sort.key === h.key && view.sort.desc ? '▼' : '▲' }}</span>
              </button>
              <span
                v-if="h.key === 'gave' && gave.max - gave.min >= 2"
                id="recall-gave-grip"
                ref="gaveGrip"
                class="col-resize"
                :class="{dragging: draggingGave}"
                role="separator"
                aria-orientation="vertical"
                tabindex="0"
                aria-label="Width of the You gave column"
                :aria-valuemin="gave.min"
                :aria-valuemax="gave.max"
                :aria-valuenow="gaveNow"
                :aria-valuetext="`${gaveNow} pixels wide`"
                title="Drag to widen or narrow this column, or use the ← and → keys"
                @pointerdown="dragGave"
                @click.stop
                @keydown="gaveKey"
              >
                <svg v-bind="ICON"><path :d="ARROW" /></svg>
              </span>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in shown" :key="r.media_csid" :data-row="r.media_csid">
            <td>
              <RecallThumbnail
                :museum="museum"
                :csid="r.media_csid"
                :kind="r.kind"
                :height="40"
                @open="emit('full', r.media_csid, r.kind)"
              />
            </td>
            <td class="gave-col">
              <div
                v-for="given in r.gave"
                :key="given"
                class="gave-line"
                :style="gave.max ? {width: `${gaveNow}px`} : {}"
                :title="pathOf(given) || given"
              >
                <template v-if="pathOf(given)">
                  <span class="gave-text mono">{{ shortPath(pathOf(given)) }}</span>
                  <CopyButton v-if="shortPath(pathOf(given)) !== pathOf(given)" :value="pathOf(given)" label="path" />
                </template>
                <template v-else-if="isCsid(given)">
                  <router-link
                    class="gave-text mono"
                    :to="{name: 'lookup', params: {museum}, query: {q: given}}"
                    target="_blank"
                    :title="`Media look up: ${given} (opens in a new tab)`"
                  >
                    {{ short(given) }}
                  </router-link>
                  <CopyButton :value="given" label="CSID" />
                </template>
                <span v-else class="gave-text sel-all">{{ given }}</span>
              </div>
            </td>
            <td class="number">
              <template v-if="r.number">
                <span class="sel-all">{{ r.number }}</span><span
                  v-if="r.matches && r.matches > 1"
                  class="text-medium-emphasis"
                  :title="`${r.matches} Media records have this identification number`"
                > ({{ r.matches }})</span>
              </template>
              <span v-else class="text-medium-emphasis">{{ r.number_read ? 'none' : 'not read' }}</span>
            </td>
            <td><LookUpCsid :museum="museum" :csid="r.media_csid" label="Media CSID" /></td>
            <td>
              <div v-for="blob in r.blob_csids" :key="blob"><LookUpCsid :museum="museum" :csid="blob" label="Blob CSID" /></div>
            </td>
            <td>{{ r.kind ? kindWord(r.kind) : 'not known' }}</td>
          </tr>
          <tr v-if="!rows.length">
            <td colspan="6" class="text-medium-emphasis">
              {{ choices ? 'Nothing to recall yet: choose records above.' : 'Nothing to recall.' }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup lang="ts">
import {computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch} from 'vue'
import CopyButton from '@/components/CopyButton.vue'
import LookUpCsid from '@/components/LookUpCsid.vue'
import RecallThumbnail from '@/components/RecallThumbnail.vue'
import type {ListView, Row, SortKey} from '@/recallList'
import {nextSort, sorted} from '@/recallList'
import {isCsid, isPath, kindWord, short, shortPath} from '@/words'

// The list of what will be recalled (MON-118): it stays in sight under the numbers to choose for, scrolls on its own and
// shows at least three and a half records, so it's plain that it scrolls.
const HEADINGS: {key: SortKey, title: string}[] = [
  {key: 'gave', title: 'You gave'},
  {key: 'number', title: 'Identification number'},
  {key: 'media', title: 'Media CSID'},
  {key: 'blob', title: 'Blob CSID'},
  {key: 'kind', title: 'Kind'}
]
const ICON = {viewBox: '0 0 18 14', 'aria-hidden': true, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.6,
              'stroke-linecap': 'round', 'stroke-linejoin': 'round'} as const
const ARROW = 'M2 7h14M5 4L2 7l3 3M13 4l3 3-3 3'

const props = defineProps<{museum: string, rows: Row[], choices: boolean, view: ListView, cameFrom: Record<string, string>}>()
const emit = defineEmits<{full: [csid: string, kind: string | null]}>()
const view = props.view // the dialog's own reactive object, kept while the list is changed
const wrap = ref<HTMLElement | null>(null)
const table = ref<HTMLElement | null>(null)
const heightGrip = ref<HTMLElement | null>(null)
const gaveGrip = ref<HTMLElement[] | null>(null)
const draggingHeight = ref(false)
const draggingGave = ref(false)

const sized = computed(() => props.rows.length > 3 || props.choices)
const shown = computed(() => sorted(props.rows, view.sort))

function sortBy(key: SortKey) {
  view.sort = nextSort(view.sort, key)
  if (wrap.value) {
    wrap.value.scrollTop = 0
  }
}

/** The path a CSID was cut out of, or the entry when it's a path itself. */
function pathOf(given: string): string {
  return props.cameFrom[given] || (isPath(given) ? given : '')
}

// ---- "You gave"'s width: from 10 characters to its longest entry.
const gave = reactive({min: 0, max: 0})
const gaveNow = computed(() => view.gaveWidth === 'narrowest' ? gave.min : view.gaveWidth === 'widest' ? gave.max
  : Math.min(gave.max, Math.max(gave.min, view.gaveWidth)))

function measureGave() {
  const lines = [...(table.value?.querySelectorAll<HTMLElement>('.gave-line') || [])]
  const widest = (width: string) => {
    const was = lines.map(l => l.style.width)
    lines.forEach(l => { l.style.width = width })
    const px = Math.ceil(Math.max(0, ...lines.map(l => l.getBoundingClientRect().width)))
    lines.forEach((l, i) => { l.style.width = was[i] })
    return px
  }
  gave.max = widest('max-content')
  gave.min = Math.min(gave.max, widest('10ch'))
}

function setGave(px: number) {
  const width = Math.min(gave.max, Math.max(gave.min, Math.round(px)))
  view.gaveWidth = width >= gave.max ? 'widest' : width <= gave.min ? 'narrowest' : width
}

// ---- The list's height: from three and a half records to half the dialog, or as tall as keeps the reason and the
// buttons in sight.
const height = reactive({least: 0, most: 0, now: 0})

function measureHeight() {
  const list = wrap.value
  const card = list?.closest<HTMLElement>('.v-card')
  if (!list || !card || !sized.value) {
    return
  }
  const rows = [...list.querySelectorAll<HTMLElement>('tbody tr[data-row]')]
  const tall = (i: number) => rows[i]?.offsetHeight || rows[0]?.offsetHeight || 57
  const head = list.querySelector<HTMLElement>('thead')?.offsetHeight || 0
  height.least = head + list.offsetHeight - list.clientHeight + tall(0) + tall(1) + tall(2) + Math.round(tall(3) / 2)
  const top = card.querySelector<HTMLElement>('.recall-top')
  const body = card.querySelector<HTMLElement>('.recall-body')
  const room = (top ? top.clientHeight - (parseFloat(getComputedStyle(top).minHeight) || 0) : 0)
    + Math.max(0, window.innerHeight - 48 - card.offsetHeight)
    - (body ? Math.max(0, body.scrollHeight - body.clientHeight) : 0)
  height.most = Math.max(height.least, Math.floor(Math.min(card.offsetHeight / 2, list.offsetHeight + room)))
}

function setHeight(px: number) {
  measureHeight()
  height.now = Math.round(Math.min(height.most, Math.max(height.least, px)))
  view.height = height.now === height.least ? 0 : height.now // 0: its shortest, whatever that becomes
}

async function fit() {
  await nextTick()
  measureGave()
  // The part above keeps some height of its own, however tall the list is dragged.
  const top = wrap.value?.closest('.v-card')?.querySelector<HTMLElement>('.recall-top')
  if (top) {
    top.style.minHeight = `${Math.min(150, top.scrollHeight + 2)}px`
  }
  if (sized.value) {
    measureHeight()
    height.now = height.now || height.least
    await nextTick()
    measureHeight()
    height.now = Math.min(height.most, Math.max(height.least, view.height))
  }
}
const refit = () => { void fit() }
onMounted(() => {
  refit()
  window.addEventListener('resize', refit)
})
onBeforeUnmount(() => window.removeEventListener('resize', refit))
watch(() => props.rows.map(r => r.media_csid).join(), async (now, before) => {
  await fit()
  // A record just chosen is brought into view, wherever it sorts.
  const was = new Set(before.split(','))
  const added = props.rows.find(r => !was.has(r.media_csid))
  const row = added && [...(wrap.value?.querySelectorAll<HTMLElement>('tbody tr[data-row]') || [])]
    .find(tr => tr.dataset.row === added.media_csid)
  if (row && wrap.value) {
    wrap.value.scrollTop = row.offsetTop - (wrap.value.querySelector('thead')?.offsetHeight || 0)
  }
})

// ---- The two handles
function drag(e: PointerEvent, grip: HTMLElement | null | undefined, dragging: {value: boolean}, to: (m: PointerEvent) => void) {
  if (!grip) {
    return
  }
  e.preventDefault()
  e.stopPropagation()
  grip.focus()
  grip.setPointerCapture(e.pointerId)
  dragging.value = true
  const end = () => {
    dragging.value = false
    grip.removeEventListener('pointermove', to)
  }
  grip.addEventListener('pointermove', to)
  grip.addEventListener('pointerup', end, {once: true})
  grip.addEventListener('pointercancel', end, {once: true})
}

function dragHeight(e: PointerEvent) {
  const from = height.now
  drag(e, heightGrip.value, draggingHeight, m => setHeight(from + e.clientY - m.clientY))
}

function dragGave(e: PointerEvent) {
  const from = gaveNow.value
  drag(e, gaveGrip.value?.[0], draggingGave, m => setGave(from + m.clientX - e.clientX))
}

function heightKey(e: KeyboardEvent) {
  const now = height.now
  const to = {ArrowUp: now + 20, ArrowDown: now - 20, PageUp: now + 100, PageDown: now - 100, Home: 0, End: 1e6}[e.key]
  if (to !== undefined) {
    e.preventDefault()
    setHeight(to)
  }
}

function gaveKey(e: KeyboardEvent) {
  const now = gaveNow.value
  const to = {ArrowLeft: now - 10, ArrowRight: now + 10, Home: 0, End: 1e6}[e.key]
  if (to !== undefined) {
    e.preventDefault()
    e.stopPropagation()
    setGave(to)
  }
}
</script>

<style scoped>
.recall-lower {
  flex: none;
}
.row-resize {
  border-radius: 4px;
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity));
  cursor: row-resize;
  display: grid;
  height: 16px;
  margin: 4px 0 -8px;
  place-items: center;
  touch-action: none;
}
.row-resize svg,
.col-resize svg {
  height: 14px;
  width: 18px;
}
.row-resize svg {
  transform: rotate(90deg);
}
.row-resize:hover,
.row-resize:focus-visible,
.row-resize.dragging {
  background: rgba(var(--v-theme-on-surface), 0.06);
  color: rgb(var(--v-theme-primary));
}
.recall-list {
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 6px;
  margin-bottom: 12px;
  overflow: auto;
  position: relative;
}
table {
  border-collapse: separate;
  border-spacing: 0;
  font-size: 0.85rem;
  width: 100%;
}
th {
  background: rgb(var(--v-theme-surface));
  border-bottom: 1px solid rgba(var(--v-border-color), 0.35);
  padding: 6px 10px;
  position: sticky;
  text-align: left;
  top: 0;
  vertical-align: bottom;
  z-index: 1;
}
td {
  border-bottom: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  padding: 7px 10px;
}
tr:last-child td {
  border-bottom: 0;
}
th.gave-col {
  padding-right: 26px;
}
.sort {
  background: none;
  border: 0;
  color: inherit;
  cursor: pointer;
  font: inherit;
  font-weight: 600;
  padding: 0;
  text-align: left;
}
.arrow {
  font-size: 0.65rem;
  margin-left: 4px;
  opacity: 0;
}
.sort:hover .arrow,
.sort:focus-visible .arrow {
  opacity: 0.5;
}
.sort.on .arrow {
  opacity: 1;
}
.col-resize {
  bottom: 0;
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity));
  cursor: col-resize;
  display: grid;
  place-items: center;
  position: absolute;
  right: 0;
  top: 0;
  touch-action: none;
  width: 24px;
}
.col-resize:hover,
.col-resize:focus-visible,
.col-resize.dragging {
  color: rgb(var(--v-theme-primary));
}
.gave-line {
  align-items: center;
  display: flex;
}
.gave-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.gave-line :deep(.copy-button) {
  flex: none;
}
.number {
  overflow-wrap: anywhere;
}
.mono {
  font-family: monospace;
}
.visually-hidden {
  clip: rect(0 0 0 0);
  height: 1px;
  overflow: hidden;
  position: absolute;
  white-space: nowrap;
  width: 1px;
}
</style>
