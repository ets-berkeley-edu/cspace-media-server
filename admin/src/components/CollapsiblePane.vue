<template>
  <!-- A pane of Past requests (MON-113, mockup version 76): its name, as a button that opens or collapses it; opened,
       its contents; collapsed, one line, the summary slot. -->
  <v-card :id="id" variant="outlined" class="pane">
    <div class="d-flex align-center flex-wrap ga-2 px-4 pt-3" :class="{'pb-1': !open}">
      <button
        :id="`${id}-toggle`"
        type="button"
        class="disclose text-subtitle-1"
        :aria-expanded="open"
        :aria-controls="`${id}-body`"
        @click="setOpen(pane, !open)"
      >
        <v-icon :icon="open ? mdiChevronDown : mdiChevronRight" size="small" />
        {{ title }}
      </button>
      <v-spacer />
      <slot v-if="open" name="actions" />
    </div>
    <v-card-text v-if="open" :id="`${id}-body`"><slot /></v-card-text>
    <div v-else :id="`${id}-summary`" class="px-4 pb-3 pane-summary"><slot name="summary" /></div>
  </v-card>
</template>

<script setup lang="ts">
import {computed} from 'vue'
import {mdiChevronDown, mdiChevronRight} from '@mdi/js'
import type {Pane} from '@/panes'
import {isOpen, setOpen} from '@/panes'

const props = defineProps<{id: string, pane: Pane, title: string}>()
const open = computed(() => isOpen(props.pane))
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
.pane-summary {
  overflow-wrap: anywhere;
}
</style>
