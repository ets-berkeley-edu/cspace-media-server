<template>
  <span v-if="kind === '3D'" class="preview-placeholder" :style="box">3D</span>
  <button
    v-else
    type="button"
    class="preview-button"
    :aria-label="`Full size of ${csid}`"
    @click="emit('open')"
  >
    <img
      v-if="!broken"
      class="thumbnail"
      :style="box"
      :src="api.previewUrl(museum, csid)"
      loading="lazy"
      alt=""
      @error="broken = true"
    >
    <span v-else class="preview-placeholder" :style="box">{{ kind === 'pdf' ? 'PDF' : 'No preview' }}</span>
  </button>
</template>

<script setup lang="ts">
import {computed, ref} from 'vue'
import {api} from '@/api'

// A Media record's thumbnail in the recall preview, one size whatever the file's shape; it opens the full size (D129).
// Loaded only once it's in view, since a shared number can have 50 records.
const props = defineProps<{museum: string, csid: string, kind: string | null, height?: number}>()
const emit = defineEmits<{open: []}>()
const broken = ref(false)
const box = computed(() => {
  const h = props.height || 48
  return {width: `${Math.round(h * 4 / 3)}px`, height: `${h}px`}
})
</script>

<style scoped>
.thumbnail {
  border-radius: 4px;
  display: block;
  object-fit: cover;
}
.preview-button {
  background: none;
  border: 0;
  cursor: zoom-in;
  display: block;
  flex: none;
  padding: 0;
}
.preview-placeholder {
  align-items: center;
  border: 1px solid rgba(0, 0, 0, 0.2);
  border-radius: 4px;
  display: inline-flex;
  flex: none;
  font-size: 0.7rem;
  justify-content: center;
  line-height: 1.1;
  text-align: center;
}
</style>
