<template>
  <!-- The double arrow at the right of a time column's name (MON-117): drag it, or select it and press ← or →. -->
  <span
    :id="`${table}-time-resize`"
    ref="grip"
    class="time-resize"
    :class="{dragging}"
    role="separator"
    aria-orientation="vertical"
    tabindex="0"
    :aria-label="`Width of the ${title} column`"
    :aria-valuemin="timeLimits(table)?.min"
    :aria-valuemax="timeLimits(table)?.max"
    :aria-valuenow="timeWidth(table) ?? undefined"
    title="Drag to widen or narrow this column, or use the ← and → keys"
    @pointerdown="start"
    @click.stop
    @keydown="key"
  >
    <svg
      viewBox="0 0 18 14"
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      stroke-width="1.6"
      stroke-linecap="round"
      stroke-linejoin="round"
    ><path d="M2 7h14M5 4L2 7l3 3M13 4l3 3-3 3" /></svg>
  </span>
</template>

<script setup lang="ts">
import {computed, onMounted, ref, watch} from 'vue'
import {times} from '@/timeZone'
import {measureTimeLimits, setTimeWidth, timeLimits, timeWidth} from '@/timeColumns'

const props = defineProps<{table: string, title: string}>()
const grip = ref<HTMLElement | null>(null)
const dragging = ref(false)
const now = computed(() => timeWidth(props.table))

// Measured in the table's own font, and again when the zone shown changes (its name may be longer).
function measure() {
  const row = grip.value?.closest('table')?.querySelector('td .time-fit')
  const cell = row || grip.value?.closest('th')
  if (cell) {
    measureTimeLimits(props.table, cell, !!row)
  }
}
onMounted(measure)
watch(() => times.local, measure)

function start(e: PointerEvent) {
  const from = now.value
  if (from === null || !grip.value) {
    return
  }
  e.preventDefault()
  e.stopPropagation()
  grip.value.focus()
  grip.value.setPointerCapture(e.pointerId)
  dragging.value = true
  const x = e.clientX
  const move = (m: PointerEvent) => setTimeWidth(props.table, from + m.clientX - x)
  const end = () => {
    dragging.value = false
    grip.value?.removeEventListener('pointermove', move)
  }
  grip.value.addEventListener('pointermove', move)
  grip.value.addEventListener('pointerup', end, {once: true})
  grip.value.addEventListener('pointercancel', end, {once: true})
}

function key(e: KeyboardEvent) {
  const w = now.value
  if (w === null) {
    return
  }
  const to = {ArrowLeft: w - 10, ArrowRight: w + 10, Home: 0, End: 10_000}[e.key]
  if (to !== undefined) {
    e.preventDefault()
    e.stopPropagation()
    setTimeWidth(props.table, to)
  }
}
</script>

<style scoped>
.time-resize {
  align-items: center;
  bottom: 0;
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity));
  cursor: col-resize;
  display: grid;
  justify-items: center;
  position: absolute;
  right: 2px;
  top: 0;
  touch-action: none;
  width: 24px;
}
.time-resize svg {
  height: 14px;
  width: 18px;
}
.time-resize:hover,
.time-resize:focus-visible,
.time-resize.dragging {
  color: rgb(var(--v-theme-primary));
}
</style>
