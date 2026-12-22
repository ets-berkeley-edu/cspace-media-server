<template>
  <span class="look-up-csid">
    <router-link
      class="mono"
      :to="{name: 'lookup', params: {museum}, query: {q: csid}}"
      target="_blank"
      :title="`Media look up: ${csid} (opens in a new tab)`"
      :aria-label="`Media look up: ${csid} (opens in a new tab)`"
    >{{ whole ? csid : short(csid) }}</router-link>
    <CopyButton :value="csid" :label="label || 'CSID'" />
  </span>
</template>

<script setup lang="ts">
import CopyButton from '@/components/CopyButton.vue'
import {short} from '@/words'

// A CSID in the recall dialog, whole or shortened: it opens Media look up in a new tab, so the recall in progress, its
// choices and its reason, stays open in this one (MON-118). ⧉ copies it.
defineProps<{museum: string, csid: string, whole?: boolean, label?: string}>()
</script>

<style scoped>
.look-up-csid {
  white-space: nowrap;
}
.mono {
  font-family: monospace;
}
</style>
