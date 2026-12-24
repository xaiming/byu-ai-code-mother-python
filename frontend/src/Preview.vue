<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { builtSite, site } from './preview/site'
import type { Version } from './api/code'

const props = defineProps<{
  version: Pick<Version, 'codeGenType'>
  files: Record<string, string>
  dist?: Record<string, string> | null
  buildError?: string | null
}>()
const source = ref('')
const error = ref('')
onMounted(async () => {
  try {
    if (props.buildError) throw new Error(props.buildError)
    source.value = props.version.codeGenType === 'vue_project' && props.dist
      ? builtSite(props.dist)
      : await site(props.files, props.version.codeGenType)
  } catch (e) { error.value = (e as Error).message }
})
</script>

<template>
  <iframe v-if="source" title="网站预览" sandbox="allow-scripts" referrerpolicy="no-referrer" :srcdoc="source"></iframe>
  <p v-else-if="error" class="error" role="alert">{{ error }}</p>
  <p v-else class="muted">正在准备预览…</p>
</template>

<style scoped>
iframe { width: 100%; flex: 1; min-height: 0; border: 0; background: white; }
p { margin: auto; }
</style>
