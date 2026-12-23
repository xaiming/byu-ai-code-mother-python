<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { ArrowUp, Bot, LoaderCircle, Square } from '@lucide/vue'
import type { History } from './api/chat'

const input = defineModel<string>({ required: true })
const props = defineProps<{
  history?: History, busy: boolean, running: boolean, past: boolean, enabled: boolean,
  question: string, progress: string, error: string
}>()
const emit = defineEmits(['send', 'stop', 'older', 'latest'])
const timeline = ref<HTMLElement>()
const composer = ref<HTMLTextAreaElement>()
function enter(event: KeyboardEvent) {
  if (event.shiftKey || event.isComposing) return
  event.preventDefault()
  emit('send')
}
watch([() => props.running, () => props.history?.items.at(-1)?.id], async () => {
  await nextTick()
  if (timeline.value) timeline.value.scrollTop = timeline.value.scrollHeight
  if (!props.running && !props.busy && window.innerWidth > 760) composer.value?.focus({preventScroll:true})
})
watch(() => props.progress, async () => {
  const node = timeline.value
  if (!node || node.scrollHeight - node.scrollTop - node.clientHeight > 70) return
  await nextTick()
  node.scrollTop = node.scrollHeight
})
</script>
<template>
  <section class="conversation">
    <h2><Bot :size="20" />应用对话 <small>{{ history?.model }}</small></h2>
    <div ref="timeline" class="timeline">
      <button v-if="history?.nextBefore" class="older" :disabled="busy || running" @click="emit('older')">查看更早的消息</button>
      <template v-for="turn in history?.items" :key="turn.id">
        <p class="question">{{ turn.question }}</p>
        <div class="answer"><Bot :size="19" /><p>{{ turn.answer }}</p></div>
      </template>
      <template v-if="running">
        <p class="question">{{ question }}</p>
        <div class="answer" role="status"><LoaderCircle :size="18" class="spin" /><p>{{ progress }}</p></div>
      </template>
      <p v-else-if="!busy && !history?.items.length" class="muted">告诉我你想做什么网站，或者描述你想调整的地方。</p>
    </div>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <p v-else-if="!enabled && !busy" class="error">请配置后端模型密钥后重启服务。</p>
    <button v-if="past" class="secondary latest" :disabled="busy" @click="emit('latest')">返回最新版本继续对话</button>
    <form v-else @submit.prevent="emit('send')">
      <textarea ref="composer" v-model="input" aria-label="消息" rows="3" maxlength="8000"
        placeholder="告诉我怎么改，或问一个问题…" :disabled="running || busy || !enabled" @keydown.enter="enter"></textarea>
      <div>
        <span>Shift + Enter 换行</span>
        <button v-if="running" type="button" class="secondary" @click="emit('stop')"><Square :size="13" />停止</button>
        <button v-else aria-label="发送" class="primary" :disabled="busy || !enabled || !input.trim()"><ArrowUp :size="20" /></button>
      </div>
    </form>
  </section>
</template>
<style scoped>
.conversation { display: flex; flex-direction: column; overflow: hidden; background: white; border: 1px solid #e2e5ef; border-radius: 16px; }
h2, form div, .answer { display: flex; align-items: center; gap: 8px; }
h2 { font-size: 16px; padding: 18px; border-bottom: 1px solid #ecedf5; }
h2 svg, .answer svg { color: #6552e4; flex: none; }
small, form span { font-size: 12px; font-weight: 400; color: #767f96; }
small { margin-left: auto; }
.timeline { flex: 1; padding: 18px 16px; overflow: auto; font-size: 14px; line-height: 1.8; }
.timeline p { white-space: pre-wrap; overflow-wrap: anywhere; min-width: 0; }
.older { display: block; margin: 0 auto 15px; color: #6552e4; font-size: 13px; }
.question { width: fit-content; max-width: 90%; margin: 0 0 16px auto; background: #efedff; padding: 10px 14px; border-radius: 14px 14px 3px 14px; color: #393362; }
.answer { align-items: flex-start; margin-bottom: 24px; }
.answer svg { margin-top: 3px; }
.error { margin: 0 16px 8px; overflow-wrap: anywhere; }
form, .latest { margin: 0 13px 13px; }
form { padding: 11px; border: 1px solid #dcdfea; border-radius: 14px; }
form:focus-within { border-color: #9784fb; box-shadow: 0 0 0 3px #8776f61a; }
textarea, textarea:focus { border: none; outline: none; resize: none; padding: 3px; font-size: 15px; }
form div { justify-content: space-between; }
form button { min-height: 35px; padding: 0 10px; }
form .primary { width: 35px; padding: 0; border-radius: 50%; }
</style>
