<template>
  <v-dialog
    :model-value="!!line"
    max-width="760"
    scrollable
    @update:model-value="open => {
      if (!open) emit('close')
    }"
  >
    <v-card v-if="line && d" id="cspace-error-dialog">
      <v-card-title class="text-subtitle-1">
        cspace error
        <span class="text-caption text-medium-emphasis">{{ remembered ? 'remembered' : older ? 'logged before the details' : 'from CollectionSpace' }}</span>
      </v-card-title>
      <v-card-text>
        <template v-if="older">
          <p id="cspace-error-intro">
            Serena asked CollectionSpace for this file, and CollectionSpace answered with an error, so Serena sent the
            unavailable image. This request was logged before Serena began recording what CollectionSpace answered and
            where a request came from, so only the request itself is known. Check with CollectionSpace now, below,
            shows what CollectionSpace answers today.
          </p>
        </template>
        <template v-else-if="!remembered">
          <p id="cspace-error-intro">
            Serena asked CollectionSpace for this file, and CollectionSpace answered with an error, so Serena sent the
            unavailable image. An error like this is a problem with this record or file in CollectionSpace, not with
            Serena's account (that would be "cspace refused"). In UC Berkeley's QA, it's usually a file that isn't in
            QA's storage.
          </p>
          <h3 class="dialog-heading">What CollectionSpace answered</h3>
          <dl id="cspace-error-answer" class="details">
            <dt>Serena asked for</dt>
            <dd>
              {{ CALLS[d.cspace_step || ''] || 'CollectionSpace' }}<template v-if="d.cspace_step === 'file'">, after the Media record's check passed</template>
              <div v-if="call" class="mono">{{ call }}</div>
            </dd>
            <dt>CollectionSpace answered</dt>
            <dd>{{ status }}<template v-if="d.cspace_seconds">, after {{ d.cspace_seconds }} s</template></dd>
            <dt>Its answer</dt>
            <dd>{{ d.cspace_type || 'no content type' }}, {{ length }}</dd>
            <dt>First line</dt>
            <dd>
              <span class="mono">{{ d.cspace_first_line || '(empty)' }}</span>
              <div class="text-medium-emphasis">Without markup, scrubbed like every log line, at most 300 characters. The rest isn't kept.</div>
            </dd>
            <template v-if="d.cspace_print">
              <dt>Fingerprint</dt>
              <dd><span class="mono">{{ d.cspace_print }}</span> <span class="text-medium-emphasis">· {{ samePrint === 1 ? 'seen once' : `the same error ${samePrint} times` }} {{ inRange }}</span></dd>
            </template>
            <dt>Tries</dt>
            <dd>1: Serena doesn't retry a {{ d.cspace_status }}</dd>
            <template v-if="until">
              <dt>Remembered until</dt>
              <dd>{{ when(until) }}: until then, Serena answers requests for this size with the unavailable image without asking CollectionSpace again<template v-if="fromMemory"> ({{ fromMemory }} in this list)</template>. After that, the next request asks again.</dd>
            </template>
          </dl>
        </template>
        <template v-else>
          <p id="cspace-error-intro">
            Serena didn't ask CollectionSpace this time. Earlier, CollectionSpace answered a request for this size with
            an error, and Serena remembers such a failure for 10 minutes, so that it doesn't ask CollectionSpace again
            for every request.
          </p>
          <dl id="cspace-error-answer" class="details">
            <dt>The failed request</dt>
            <dd>
              {{ when(d.failed_at) }}<template v-if="first">
                · <a
                  id="cspace-error-first"
                  href="#"
                  @click.prevent="emit('open', first)"
                >Open it</a>
              </template>
            </dd>
            <dt>CollectionSpace answered then</dt>
            <dd>{{ status }} for {{ CALLS_SHORT[d.cspace_step || ''] || 'the call' }}: <span class="mono">{{ d.cspace_first_line || '(empty)' }}</span></dd>
            <template v-if="until">
              <dt>Remembered until</dt>
              <dd>{{ when(until) }}</dd>
            </template>
          </dl>
        </template>
        <h3 class="dialog-heading">The request</h3>
        <dl id="cspace-error-request" class="details">
          <dt>Request</dt>
          <dd>{{ when(line.at) }} · {{ size }}<div class="mono">{{ line.path }}<CopyButton :value="line.path" /></div></dd>
          <template v-if="d.media">
            <dt>Media record</dt>
            <dd><span class="mono">{{ d.media }}</span> <span class="text-medium-emphasis">(from the ETL list)</span></dd>
          </template>
          <!-- Where it came from, for a line that recorded it (D318): an older line has none of it, so nothing is guessed. -->
          <template v-if="!older">
            <dt>Linked from</dt>
            <dd v-if="d.referrer">{{ d.referrer }} <span class="text-medium-emphasis">(the referring site: its host only)</span></dd>
            <dd v-else class="text-medium-emphasis">No referring site: typed, bookmarked, a crawler or an app, or a site that sends none</dd>
            <dt>Client</dt>
            <dd>{{ d.client || 'Not known' }}</dd>
            <dt>Came in through</dt>
            <dd>{{ d.route === 'apache' ? 'A museum\'s Apache host (the legacy webapps address)' : 'Serena\'s own address' }}</dd>
          </template>
          <template v-if="d.task || d.build">
            <dt>Answered by</dt>
            <dd><template v-if="d.task">web task <span class="mono">{{ d.task }}</span></template><template v-if="d.task && d.build">, </template><template v-if="d.build">build {{ d.build }}</template></dd>
          </template>
          <template v-if="d.request_id">
            <dt>Request ID</dt>
            <dd><span class="mono">{{ d.request_id }}</span><CopyButton :value="d.request_id" /><div class="text-medium-emphasis">Every line the app logged for this request has it, in CloudWatch.</div></dd>
          </template>
        </dl>
        <h3 class="dialog-heading">Around it</h3>
        <dl id="cspace-error-around" class="details">
          <dt>Other sizes of this file</dt>
          <dd>
            <div v-for="o in others" :key="o.size">{{ o.text }}</div>
            <span v-if="!others.length" class="text-medium-emphasis">No other size requested {{ inRange }}.</span>
          </dd>
          <dt>Failures like this</dt>
          <dd>
            <template v-if="d.media">This Media record: {{ forRecord.asked + forRecord.remembered }} {{ inRange }} ({{ forRecord.asked }} asked, {{ forRecord.remembered }} from memory) · </template>this museum: {{ museumErrors }} cspace error{{ museumErrors === 1 ? '' : 's' }}
          </dd>
        </dl>
        <h3 class="dialog-heading">Check with CollectionSpace now</h3>
        <p class="text-medium-emphasis mb-2">
          Asks CollectionSpace for the Media record, the Blob's own record and every size, without serving or storing
          anything. It doesn't change what Serena remembers.
        </p>
        <v-btn
          id="cspace-error-check"
          variant="outlined"
          :loading="checking"
          :disabled="checking"
          @click="check"
        >
          Check with CollectionSpace now
        </v-btn>
        <div id="cspace-error-live" role="status" class="mt-2">
          <v-alert
            v-if="checkError"
            type="error"
            variant="tonal"
            density="compact"
          >
            {{ checkError }}
          </v-alert>
          <template v-else-if="live">
            <p class="mb-1"><strong>{{ verdict }}</strong></p>
            <dl class="details">
              <dt>Media record</dt>
              <dd>{{ mediaText }}</dd>
              <dt>Blob record</dt>
              <dd>{{ live.blob.status === 200 ? '200 OK: exists' : statusText(live.blob.status) }}</dd>
              <dt>Sizes</dt>
              <dd>
                <span v-for="(s, i) in live.sizes" :key="s.size">{{ i ? ' · ' : '' }}{{ s.size }} <strong v-if="s.status !== 200">{{ s.status }}</strong><template v-else>200</template></span>
              </dd>
              <dt>Checked</dt>
              <dd>{{ when(live.checked_at) }}</dd>
            </dl>
          </template>
        </div>
      </v-card-text>
      <v-card-actions>
        <v-spacer />
        <v-btn id="cspace-error-lookup" variant="outlined" @click="lookUp">Media look up</v-btn>
        <v-btn
          id="cspace-error-dismiss"
          color="primary"
          variant="flat"
          @click="emit('close')"
        >
          Dismiss
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import {useRoute, useRouter} from 'vue-router'
import type {CspaceCheck, RequestLine, RequestRange} from '@/api'
import {api, problem} from '@/api'
import CopyButton from '@/components/CopyButton.vue'
import {blobPathOf, mediaPathOf, reasonOf, when} from '@/words'

/**
 * A cspace error on Past requests (MON-74; mockup version 66): what CollectionSpace answered, where the request came
 * from, what else this range's lines say about the file, and a live check with CollectionSpace.
 */
const props = defineProps<{line: RequestLine | null, lines: RequestLine[], range: RequestRange, museum: string}>()
const emit = defineEmits<{close: [], open: [line: RequestLine]}>()
const route = useRoute()
const router = useRouter()

const REMEMBER_MS = 10 * 60 * 1000 // fetch.py's failure_seconds
const CALLS: Record<string, string> = {record: 'The Media record (the check before every fetch)', file: 'The file'}
const CALLS_SHORT: Record<string, string> = {record: 'the Media record', file: 'the file'}
const STATUS_TEXT: Record<string, string> = {
  400: 'Bad Request', 404: 'Not Found', 405: 'Method Not Allowed', 409: 'Conflict', 410: 'Gone',
  500: 'Internal Server Error', 501: 'Not Implemented', 505: 'HTTP Version Not Supported'
}
const RANGE_WORDS: Record<RequestRange, string> = {'1h': 'in the last hour', '24h': 'in the last 24 hours', '7d': 'in the last 7 days'}

const d = computed(() => props.line?.details || null)
const remembered = computed(() => d.value?.remembered === 'true')
// A cspace error logged before the build that records the details (MON-74): in AWS its details hold only the web
// task, from the log stream, so there is no answer to show and nothing to say where the request came from.
const older = computed(() => !remembered.value && !d.value?.cspace_status)
const inRange = computed(() => RANGE_WORDS[props.range])
const statusText = (status: number | string | undefined) => status === undefined ? '' : `${status} ${STATUS_TEXT[String(status)] || ''}`.trim()
const status = computed(() => statusText(d.value?.cspace_status))
const sizeOf = (path: string) => blobPathOf(path)?.size || mediaPathOf(path)?.size || ''
const blobOf = (path: string) => blobPathOf(path)?.blob || mediaPathOf(path)?.media || ''
const size = computed(() => props.line ? sizeOf(props.line.path) : '')
const call = computed(() => {
  const media = d.value?.media
  if (!media) {
    return ''
  }
  if (d.value?.cspace_step === 'record') {
    return `GET /cspace-services/media/${media}`
  }
  return `GET /cspace-services/media/${media}/blob/${size.value === 'original' ? '' : `derivatives/${size.value}/`}content`
})
const length = computed(() => {
  const n = Number(d.value?.cspace_length)
  return !d.value?.cspace_length || Number.isNaN(n) ? 'length not known' : n === 1 ? '1 byte' : `${n.toLocaleString('en-US')} bytes`
})
const until = computed(() => {
  const at = d.value?.failed_at ? Date.parse(d.value.failed_at) : NaN
  return Number.isNaN(at) ? '' : new Date(at + REMEMBER_MS).toISOString().replace('.000', '')
})
const errors = computed(() => props.lines.filter(l => l.reason === 'cspace_error' && l.details))
const sameFailure = (l: RequestLine) => l.path === props.line?.path && l.details?.failed_at === d.value?.failed_at
const fromMemory = computed(() => errors.value.filter(l => sameFailure(l) && l.details?.remembered === 'true').length)
const first = computed(() => errors.value.find(l => sameFailure(l) && l.details?.remembered !== 'true') || null)
const samePrint = computed(() => errors.value.filter(l => l.details?.remembered !== 'true' &&
  l.details?.cspace_print === d.value?.cspace_print).length)
const forRecord = computed(() => {
  const mine = errors.value.filter(l => l.details?.media === d.value?.media)
  const fromMem = mine.filter(l => l.details?.remembered === 'true').length
  return {asked: mine.length - fromMem, remembered: fromMem}
})
const museumErrors = computed(() => props.lines.filter(l => l.reason === 'cspace_error').length)
// The same file's other sizes: the newest request for each (the lines are newest first).
const others = computed(() => {
  const line = props.line
  if (!line) {
    return []
  }
  const seen = new Map<string, RequestLine>()
  for (const l of props.lines) {
    const z = sizeOf(l.path)
    if (blobOf(l.path) === blobOf(line.path) && z !== size.value && !seen.has(z)) {
      seen.set(z, l)
    }
  }
  return [...seen].map(([z, l]) => ({
    size: z,
    text: l.outcome === 'served'
      ? `${z}: served ${when(l.at).slice(11, 19)} (${l.cache === 'hit' ? 'from the cache' : 'fetched from CollectionSpace'})`
      : `${z}: unserved ${when(l.at).slice(11, 19)} (${reasonOf(l.reason)})`
  }))
})

const checking = ref(false)
const checkError = ref('')
const live = ref<CspaceCheck | null>(null)
watch(() => props.line, () => {
  live.value = null
  checkError.value = ''
})

async function check() {
  if (!props.line) {
    return
  }
  checking.value = true
  checkError.value = ''
  try {
    live.value = await api.cspaceCheck(props.museum, props.line.path)
  } catch (e) {
    live.value = null
    checkError.value = problem(e)
  } finally {
    checking.value = false
  }
}

const mediaText = computed(() => {
  const m = live.value?.media
  if (!m) {
    return ''
  }
  if (m.status !== 200) {
    return statusText(m.status)
  }
  const changed = m.updated_at ? `; changed ${when(m.updated_at)}` : ''
  return `200 OK: ${m.state === 'deleted' ? 'soft-deleted' : 'exists, not deleted'}${changed}`
})

const verdict = computed(() => {
  const found = live.value
  if (!found) {
    return ''
  }
  const failing = found.failing
  if (found.verdict === 'all_pass') {
    const stillRemembered = until.value && Date.parse(until.value) > Date.parse(found.checked_at)
    return `CollectionSpace answers everything now: the error has passed. ${stillRemembered
      ? 'Serena asks again on the first request after it stops remembering the failure.'
      : 'Serena no longer remembers the failure, so the next request is fetched.'}`
  }
  if (found.verdict === 'all_fail') {
    return found.sizes.length === 1
      ? 'The file still fails: it is probably missing or damaged in CollectionSpace\'s storage.'
      : 'Every size still fails: the file itself is probably missing or damaged in CollectionSpace\'s storage.'
  }
  const names = failing.join(' and ')
  const one = failing.length === 1
  return `Only ${names} still ${one ? 'fails' : 'fail'}, and the other sizes answer: CollectionSpace's ${names} ` +
    `${one ? 'derivative' : 'derivatives'} of this file ${one ? 'is' : 'are'} probably missing or damaged. ` +
    `CollectionSpace staff can usually make ${one ? 'it' : 'them'} again.`
})

async function lookUp() {
  const q = props.line?.path || ''
  emit('close')
  await router.push({name: 'lookup', params: {museum: String(route.params.museum)}, query: {q}})
}
</script>

<style scoped>
.dialog-heading {
  font-size: 14px;
  margin: 16px 0 6px;
}
.details {
  display: grid;
  grid-template-columns: minmax(0, min(13em, 40%)) minmax(0, 1fr);
  gap: 8px 16px;
  font-size: 14px;
  margin: 0;
}
.details dt {
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity));
}
.details dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.mono {
  font-family: monospace;
  font-size: 12px;
  overflow-wrap: anywhere;
}
</style>
