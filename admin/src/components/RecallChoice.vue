<template>
  <fieldset class="choice" :data-number="shared.number">
    <legend>
      <button
        v-if="long"
        type="button"
        class="disclose"
        :aria-expanded="open ? 'true' : 'false'"
        :aria-controls="listId"
        :aria-label="`${open ? `Show only the first ${SHOWN}` : `Show all ${shared.records.length}`} Media records with the identification number ${shared.number}`"
        @click="emit('update:open', !open)"
      >
        <svg
          viewBox="0 0 16 16"
          aria-hidden="true"
          fill="none"
          stroke="currentColor"
          stroke-width="2.2"
          stroke-linecap="round"
          stroke-linejoin="round"
          :class="{turned: open}"
        ><path d="M6 3.5 10.5 8 6 12.5" /></svg>
      </button>
      {{ shared.records.length }} Media records have the identification number <strong class="sel-all">{{ shared.number }}</strong>
    </legend>
    <div class="choice-bar">
      <span>Choose the ones to recall:</span>
      <v-btn
        class="choose-all"
        size="small"
        variant="outlined"
        :disabled="chosen.length === choosable.length"
        @click="emit('choose', choosable.map(r => r.media_csid), true)"
      >
        All
      </v-btn>
      <v-btn
        class="choose-none"
        size="small"
        variant="outlined"
        :disabled="!chosen.length"
        @click="emit('choose', choosable.map(r => r.media_csid), false)"
      >
        None
      </v-btn>
      <v-spacer />
      <span role="status">{{ count }}</span>
    </div>
    <div :id="listId" ref="list" class="choice-list">
      <!-- Rendered once shown, then only hidden: thumbnails come with no-store, so drawing them again would fetch them again. -->
      <div
        v-for="(r, i) in drawn"
        v-show="open || i < SHOWN"
        :key="r.media_csid"
        class="choice-row"
      >
        <input
          type="checkbox"
          :aria-label="`Recall ${r.media_csid}`"
          :checked="!canChoose(r) || picks.has(r.media_csid)"
          :disabled="!canChoose(r)"
          @change="emit('choose', [r.media_csid], ($event.target as HTMLInputElement).checked)"
        >
        <RecallThumbnail
          :museum="museum"
          :csid="r.media_csid"
          :kind="r.kind"
          :height="44"
          @open="emit('full', r.media_csid, r.kind)"
        />
        <div>
          <LookUpCsid
            :museum="museum"
            :csid="r.media_csid"
            label="Media CSID"
            whole
          />
          <div v-if="r.title" class="choice-title">{{ r.title }}</div>
          <div class="text-medium-emphasis">{{ r.kind ? kindWord(r.kind) : 'kind not known' }} · {{ stateOf(r) }}</div>
        </div>
      </div>
      <div v-if="long && !open" class="choice-row">
        <button type="button" class="more" @click="showMore">Show {{ shared.records.length - SHOWN }} more</button>
        <span v-if="unseen">{{ unseen }} of them chosen</span>
      </div>
    </div>
  </fieldset>
</template>

<script setup lang="ts">
import {computed, nextTick, ref, useId, watch} from 'vue'
import type {SharedNumber, SharedRecord} from '@/api'
import LookUpCsid from '@/components/LookUpCsid.vue'
import RecallThumbnail from '@/components/RecallThumbnail.vue'
import {canChoose} from '@/recallList'
import {kindWord} from '@/words'

// The Media records that share an identification number the admin gave (MON-118): a checkbox each, All, None and how many
// are chosen. With more than three it has an arrow, and starts collapsed to its first three.
const SHOWN = 3
const props = defineProps<{museum: string, shared: SharedNumber, picks: Set<string>, open: boolean}>()
const emit = defineEmits<{
  'update:open': [open: boolean]
  choose: [csids: string[], on: boolean]
  full: [csid: string, kind: string | null]
}>()

const listId = useId()
const list = ref<HTMLElement | null>(null)
const long = computed(() => props.shared.records.length > SHOWN)
const choosable = computed(() => props.shared.records.filter(canChoose))
const chosen = computed(() => choosable.value.filter(r => props.picks.has(r.media_csid)))
const unseen = computed(() => props.shared.records.slice(SHOWN).filter(r => canChoose(r) && props.picks.has(r.media_csid)).length)
const count = computed(() => chosen.value.length ? `${chosen.value.length} of ${choosable.value.length} chosen`
  : choosable.value.length ? 'None chosen: nothing is recalled for this number' : 'None can be chosen')
const wasOpen = ref(props.open)
watch(() => props.open, open => { wasOpen.value ||= open })
const drawn = computed(() => wasOpen.value ? props.shared.records : props.shared.records.slice(0, SHOWN))

function stateOf(r: SharedRecord): string {
  return r.recalled ? 'already recalled' : r.in_list ? 'already in the list below, by its CSID'
    : !r.blob_csids.length ? 'no file: nothing to recall' : `served today: ${r.served_today ? 'yes' : 'no'}`
}

// The button goes once they're shown, so the focus moves to the first of them.
async function showMore() {
  emit('update:open', true)
  await nextTick()
  await nextTick()
  list.value?.querySelectorAll<HTMLInputElement>('input[type=checkbox]')[SHOWN]?.focus({preventScroll: true})
}
</script>

<style scoped>
.choice {
  background: rgba(var(--v-theme-warning), 0.08);
  border: 1px solid rgb(var(--v-theme-warning));
  border-radius: 8px;
  margin: 0 0 14px;
  min-width: 0;
  padding: 4px 12px 10px;
}
.choice legend {
  background: rgb(var(--v-theme-surface));
  border: 1px solid rgb(var(--v-theme-warning));
  border-radius: 6px;
  font-size: 0.85rem;
  padding: 2px 8px;
}
.disclose {
  background: none;
  border: 0;
  border-radius: 4px;
  color: rgb(var(--v-theme-primary));
  cursor: pointer;
  height: 24px;
  margin: -4px 4px -4px -4px;
  padding: 4px;
  vertical-align: middle;
  width: 24px;
}
.disclose:hover {
  background: rgba(var(--v-theme-on-surface), 0.08);
}
.disclose svg {
  display: block;
  height: 16px;
  width: 16px;
}
.disclose svg.turned {
  transform: rotate(90deg);
}
.choice-bar {
  align-items: center;
  display: flex;
  flex-wrap: wrap;
  font-size: 0.85rem;
  gap: 8px;
  margin: 4px 0 8px;
}
.choice-list {
  background: rgb(var(--v-theme-surface));
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 6px;
}
.choice-row {
  align-items: center;
  display: flex;
  font-size: 0.85rem;
  gap: 10px;
  padding: 7px 10px;
}
.choice-row + .choice-row {
  border-top: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
}
.choice-title {
  overflow-wrap: anywhere;
}
.more {
  background: none;
  border: 0;
  color: rgb(var(--v-theme-primary));
  cursor: pointer;
  font: inherit;
  padding: 0;
  text-decoration: underline;
}
</style>
