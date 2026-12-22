<template>
  <span
    ref="cell"
    class="time-fit"
    :title="text"
    :style="width ? {width: `${width}px`} : {}"
  >{{ text }}</span>
</template>

<script setup lang="ts">
import {computed, onMounted, ref} from 'vue'
import {when} from '@/words'
import {measureTimeLimits, timeLimits, timeWidth} from '@/timeColumns'

// A time column's cell (MON-117): one line, at the width the admin left the column; "…" when cut short, the whole on
// hover. `table` names the table, as its header's handle does.
const props = defineProps<{at: string | null | undefined, table: string}>()
const text = computed(() => when(props.at))
const width = computed(() => timeWidth(props.table))
const cell = ref<HTMLElement | null>(null)
// The first row shown measures the column in its own font, if only the header could before (its rows came later).
onMounted(() => {
  if (cell.value && !timeLimits(props.table)?.fromCell) {
    measureTimeLimits(props.table, cell.value, true)
  }
})
</script>
