<template>
  <!-- The live region is always there, so a screen reader says the line when it appears. -->
  <div role="status">
    <div v-if="newVersion" id="new-version" class="new-version d-flex align-center px-4 py-2">
      <span><strong>Serena admin has changed since this page was loaded.</strong> Reload the page to use the version Serena serves now. Anything you haven't saved will be lost.</span>
      <v-spacer />
      <v-btn
        id="new-version-reload"
        size="small"
        variant="outlined"
        @click="reload"
      >
        Reload
      </v-btn>
    </div>
  </div>
</template>

<script setup lang="ts">
import {newVersion} from '@/version'

// Never by itself: the admin may be in the middle of a form (D334).
function reload() {
  window.location.reload()
}
</script>

<style scoped>
.new-version {
  background: rgb(var(--v-theme-info), 0.12);
  border-bottom: 1px solid rgb(var(--v-theme-info), 0.4);
  gap: 12px;
}
</style>
