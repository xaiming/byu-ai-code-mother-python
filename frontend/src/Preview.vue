<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue'
import { builtSite, site } from './preview/site'
import type { PickedElement, Version } from './api/code'

const props = defineProps<{
  version: Pick<Version, 'codeGenType'>
  files: Record<string, string>
  dist?: Record<string, string> | null
  buildError?: string | null
  picking?: boolean
}>()
const emit = defineEmits<{ pick: [value: PickedElement], cancelPick: [] }>()
const source = ref('')
const error = ref('')
const frame = ref<HTMLIFrameElement>()

function sendPick() {
  frame.value?.contentWindow?.postMessage(
    { source: 'byu-preview-host', type: 'pick', active: !!props.picking }, '*')
}

function onMessage(event: MessageEvent) {
  if (!frame.value || event.source !== frame.value.contentWindow) return
  const data = event.data
  if (!data || data.source !== 'byu-preview') return
  if (data.type === 'pick_cancelled') { emit('cancelPick'); return }
  if (data.type !== 'picked' || !data.element) return
  emit('pick', data.element as PickedElement)
}

watch(() => props.picking, sendPick)
onMounted(async () => {
  window.addEventListener('message', onMessage)
  try {
    if (props.buildError) throw new Error(props.buildError)
    source.value = props.version.codeGenType === 'vue_project' && props.dist
      ? builtSite(props.dist)
      : await site(props.files, props.version.codeGenType)
  } catch (e) { error.value = (e as Error).message }
})
onUnmounted(() => window.removeEventListener('message', onMessage))
</script>

<template>
  <iframe v-if="source" ref="frame" title="网站预览" sandbox="allow-scripts" referrerpolicy="no-referrer"
    :srcdoc="source" @load="sendPick"></iframe>
  <p v-else-if="error" class="error" role="alert">{{ error }}</p>
  <p v-else class="muted">正在准备预览…</p>
</template>

<style scoped>
iframe { width: 100%; flex: 1; min-height: 0; border: 0; background: white; }
p { margin: auto; }
</style>
