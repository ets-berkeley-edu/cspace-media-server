<template>
  <v-dialog :model-value="modelValue" max-width="600" @update:model-value="(v: boolean) => emit('update:modelValue', v)">
    <v-card>
      <v-card-title>Change: Placeholder image</v-card-title>
      <v-card-text>
        <v-radio-group
          v-model="source"
          label="Where the picture comes from"
          density="compact"
          hide-details
          class="mb-4"
        >
          <v-radio id="placeholder-media" label="A Media record in CollectionSpace" value="media" />
          <v-radio id="placeholder-blob" label="A Blob in CollectionSpace, with or without a Media record" value="blob" />
          <v-radio id="placeholder-upload" label="An image I upload" value="upload" />
        </v-radio-group>
        <template v-if="source === 'upload'">
          <v-file-input
            id="placeholder-file"
            ref="field"
            v-model="file"
            label="Image file"
            accept="image/jpeg,image/png"
            :hint="`A JPEG or a PNG, at most ${limits.maxMb} MB and ${number(limits.maxSide)} pixels on a side`"
            persistent-hint
            :error-messages="problem ? [problem] : []"
          />
          <figure v-if="preview" id="placeholder-preview" class="mt-3 mb-0">
            <img :src="preview" alt="The image you chose">
            <figcaption class="text-body-2">{{ chosen?.name }}, {{ fileSize(chosen?.size || 0) }}</figcaption>
          </figure>
        </template>
        <v-text-field
          v-else
          id="setting-value"
          ref="field"
          v-model="csid"
          :label="source === 'media' ? 'Media CSID' : 'Blob CSID'"
          :hint="source === 'blob' && listed ? `The ETL lists ${listed} for this museum's placeholder image`
            : `The CSID of a ${source === 'media' ? 'Media record' : 'Blob'} in this museum's CollectionSpace`"
          persistent-hint
          :error-messages="problem ? [problem] : []"
        />
        <p id="placeholder-saving" class="text-body-2 mt-3 mb-0">
          <template v-if="source === 'upload'">
            Saving checks the image and makes each size the museum serves. Serena publishes its own copy, without the
            file's location or camera details.
          </template>
          <template v-else>
            Saving checks the {{ source === 'media' ? 'record' : 'Blob' }} with CollectionSpace and fetches each of its
            sizes, which can take a minute.
          </template>
        </p>
        <ReasonField ref="reasonField" v-model="reason" class="mt-4" />
      </v-card-text>
      <v-card-actions>
        <v-spacer />
        <v-btn variant="outlined" @click="emit('update:modelValue', false)">Cancel</v-btn>
        <v-btn
          id="save-setting"
          color="primary"
          variant="flat"
          :loading="busy"
          @click="save"
        >
          Save
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import type {PlaceholderValue, SettingsResponse} from '@/api'
import {ApiError, api, problem as problemOf} from '@/api'
import ReasonField from '@/components/ReasonField.vue'
import {fileSize} from '@/words'

// Where the museum's placeholder image comes from (MON-81, decided December 16, 2026, D329): one of a Media record, a
// Blob or an uploaded image. Serena checks what's given and says what's wrong, which is shown under the field.
const props = defineProps<{
  modelValue: boolean
  museum: string
  value: PlaceholderValue | null // what's chosen now
  listed: string | null // the Blob the museum's ETL lists for its placeholder image
  limits: {maxMb: number, maxSide: number}
}>()
const emit = defineEmits<{'update:modelValue': [open: boolean], saved: [settings: SettingsResponse], failed: [why: string]}>()

const source = ref<'media' | 'blob' | 'upload'>('media')
const csid = ref('')
const file = ref<File | File[] | null>(null)
const preview = ref('')
const reason = ref('')
const problem = ref('')
const busy = ref(false)
const field = ref<{focus: () => void} | null>(null)
const reasonField = ref<InstanceType<typeof ReasonField> | null>(null)
const chosen = computed(() => (Array.isArray(file.value) ? file.value[0] : file.value) || null)
const number = (n: number) => n.toLocaleString('en-US')

watch(() => props.modelValue, open => {
  if (open) {
    source.value = props.value?.source || 'media'
    csid.value = props.value?.csid || ''
    file.value = null
    reason.value = ''
    problem.value = ''
    reasonField.value?.reset()
  }
}, {immediate: true})
watch(source, now => {
  problem.value = ''
  csid.value = now === props.value?.source ? props.value?.csid || '' : ''
})
watch(csid, () => { problem.value = '' })
watch(chosen, now => {
  problem.value = now ? problemWith(now) : ''
  preview.value = ''
  if (now && !problem.value) {
    // A data URL: the admin app's Content-Security-Policy allows those for images, and not blob: ones.
    const reader = new FileReader()
    reader.onload = () => {
      if (now === chosen.value) {
        preview.value = String(reader.result)
      }
    }
    reader.readAsDataURL(now)
  }
})

/** What can be said before sending it; Serena checks the file's content itself. */
function problemWith(picked: File): string {
  if (!['image/jpeg', 'image/png'].includes(picked.type)) {
    return 'Choose a JPEG or a PNG image.'
  }
  return picked.size > props.limits.maxMb * 1024 * 1024 ? `This file is over ${props.limits.maxMb} MB.` : ''
}

async function save() {
  problem.value = source.value === 'upload' ? (chosen.value ? problemWith(chosen.value) : 'Choose an image first.')
    : csid.value.trim() ? '' : `Give a ${source.value === 'media' ? 'Media' : 'Blob'} CSID first.`
  if (problem.value) {
    field.value?.focus()
    return
  }
  if (!reasonField.value?.check()) {
    return
  }
  busy.value = true
  try {
    const saved = source.value === 'upload'
      ? await api.uploadPlaceholder(props.museum, chosen.value as File, reason.value.trim())
      : await api.setPlaceholder(props.museum, source.value, csid.value.trim(), reason.value.trim())
    emit('saved', saved)
    emit('update:modelValue', false)
  } catch (e) {
    if (e instanceof ApiError && [413, 422].includes(e.status)) {
      problem.value = e.message // what was given won't do: the dialog stays open (D170)
      field.value?.focus()
    } else {
      emit('failed', problemOf(e))
      emit('update:modelValue', false)
    }
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
#placeholder-preview img {
  display: block;
  max-width: 100%;
  max-height: 240px;
  border: 1px solid rgba(0, 0, 0, 0.2);
  border-radius: 4px;
}
</style>
