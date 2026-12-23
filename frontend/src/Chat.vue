<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref } from 'vue'
import { ArrowLeft, ArrowUp, Bot, LoaderCircle, Sparkles, Square } from '@lucide/vue'
import { api, types, type Application } from './api/client'
import { sendMessage, type History, type Turn } from './api/chat'

const props = defineProps<{ appId: number }>()
const path = '/apps/' + props.appId
const app = ref<Application>()
const history = ref<History>()
const loading = ref(false)
const sending = ref(false)
const streaming = ref(true)
const input = ref('')
const question = ref('')
const answer = ref('')
const error = ref('')
const timeline = ref<HTMLDivElement>()
const composer = ref<HTMLTextAreaElement>()
let controller: AbortController | undefined

async function scrollEnd() {
  await nextTick()
  if (timeline.value) timeline.value.scrollTop = timeline.value.scrollHeight
}

async function load(before?: number) {
  if (loading.value || sending.value) return
  error.value = ''
  loading.value = true
  try {
    if (!app.value) app.value = await api<Application>(path)
    const data = await api<History>(path + '/chat/history' + (before ? '?before=' + before : ''))
    if (before && history.value && timeline.value) {
      const previous = timeline.value.scrollHeight
      data.items.push(...history.value.items)
      history.value = data
      await nextTick()
      if (timeline.value) timeline.value.scrollTop += timeline.value.scrollHeight - previous
    } else {
      history.value = data
      await scrollEnd()
    }
  } catch (e) { error.value = (e as Error).message }
  finally { loading.value = false }
}

function append(text: string) {
  const el = timeline.value
  const follow = el && el.scrollHeight - el.scrollTop - el.clientHeight < 80
  answer.value += text
  if (follow) scrollEnd()
}

async function send() {
  if (!history.value?.configured || loading.value || sending.value || !input.value.trim()) return
  sending.value = true
  question.value = input.value.trim()
  input.value = answer.value = error.value = ''
  controller = new AbortController()
  scrollEnd()
  try {
    const turn: Turn = await sendMessage(props.appId, question.value, streaming.value, controller.signal, append)
    history.value.items.push(turn)
    scrollEnd()
  } catch (e) {
    input.value = question.value
    error.value = controller.signal.aborted ? '已停止接收回复，可修改问题后重试。' : (e as Error).message
  } finally {
    sending.value = false
    controller = undefined
    await nextTick()
    composer.value?.focus()
  }
}

function enter(event: KeyboardEvent) {
  if (event.shiftKey || event.isComposing) return
  event.preventDefault()
  send()
}

onMounted(() => load())
onUnmounted(() => controller?.abort())
</script>

<template>
  <main class="chat">
    <div class="chat-head">
      <a href="#" aria-label="返回我的应用"><ArrowLeft :size="19" /></a>
      <h1>{{ app?.appName || '应用对话' }}</h1>
      <span v-if="app" class="count">{{ types[app.codeGenType] }}</span>
      <span class="model">{{ history?.model }}</span>
      <a :href="'#code/' + appId" class="to-code">生成代码</a>
    </div>
    <section class="conversation">
      <div ref="timeline" class="timeline">
        <button v-if="history?.nextBefore" class="older" :disabled="loading || sending"
          @click="load(history.nextBefore)">加载更早的对话</button>
        <div v-if="!history && loading" class="muted">正在加载对话…</div>
        <div v-if="app && history && !history.items.length && !sending" class="welcome">
          <span class="spark"><Sparkles /></span>
          <h2>一起梳理应用需求</h2>
          <p>{{ app.initPrompt }}</p>
          <div v-if="history.configured" class="suggestions">
            <button v-for="idea in ['梳理核心功能', '规划页面结构', '给出设计建议']" :key="idea"
              @click="input = '请帮我' + idea; composer?.focus()">{{ idea }}</button>
          </div>
        </div>
        <template v-for="turn in history?.items" :key="turn.id">
          <div class="question">{{ turn.question }}</div>
          <div class="assistant">
            <span><Bot :size="18" /></span>
            <div>
              <small>{{ turn.model }} · {{ new Date(turn.createdAt).toLocaleString('zh-CN') }}</small>
              <p>{{ turn.answer }}</p>
            </div>
          </div>
        </template>
        <template v-if="sending">
          <div class="question">{{ question }}</div>
          <div class="assistant">
            <span><Bot :size="18" /></span>
            <p v-if="answer">{{ answer }}</p>
            <p v-else class="muted"><LoaderCircle :size="15" class="spin" /> 正在回复…</p>
          </div>
        </template>
      </div>
      <div v-if="error" role="alert" class="error">{{ error }}
        <button @click="load()">刷新对话</button>
      </div>
      <p v-else-if="history && !history.configured" class="setup">
        模型尚未配置。请在项目根目录的 .env 设置 DEEPSEEK_API_KEY，重启后端后
        <button @click="load()">重新检测</button>。
      </p>
      <form class="composer" @submit.prevent="send">
        <textarea ref="composer" v-model="input" rows="3" maxlength="8000" aria-label="消息"
          :disabled="!history?.configured || sending" placeholder="输入问题，Enter 发送，Shift + Enter 换行"
          @keydown.enter="enter"></textarea>
        <div>
          <button type="button" class="switch" role="switch" :aria-checked="streaming"
            :disabled="sending" @click="streaming = !streaming"><span></span>流式回复</button>
          <small>{{ input.length }} / 8000</small>
          <button v-if="sending && streaming" class="primary" type="button" @click="controller?.abort()">
            <Square :size="13" />停止
          </button>
          <button v-else class="primary" :disabled="!history?.configured || !input.trim() || sending || loading">
            <ArrowUp :size="17" />发送
          </button>
        </div>
      </form>
    </section>
  </main>
</template>

<style scoped>
.chat { display: flex; flex-direction: column; margin: 28px auto; height: calc(100dvh - 128px); min-height: 475px; }
.chat-head, .composer > div, .suggestions { display: flex; align-items: center; gap: 12px; }
.chat-head { margin: 0 0 19px; }
h1 { font-size: 21px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.count, .model { font-size: 12px; flex-shrink: 0; }
.to-code { font-size: 13px; color: #5945d4; flex-shrink: 0; }
.model { margin-left: auto; color: #666987; max-width: 35%; overflow: hidden; text-overflow: ellipsis; }
.conversation { display: flex; flex-direction: column; flex: 1; min-height: 0; background: white; border-radius: 20px; border: 1px solid #e3e4ef; }
.timeline { flex: 1; overflow: auto; overflow-anchor: none; padding: 25px 34px; overflow-wrap: anywhere; }
.welcome { text-align: center; margin: 6vh auto 0; max-width: 560px; }
.welcome h2 { font-size: 23px; margin: 18px 0 12px; }
.welcome p { font-size: 14px; line-height: 1.8; color: #626781; white-space: pre-wrap; max-height: 15vh; overflow: auto; }
.spark, .assistant > span { display: grid; place-items: center; color: #6552e4; background: #eeebff; border-radius: 11px; }
.spark { width: 52px; height: 52px; margin: auto; border-radius: 16px; }
.suggestions { justify-content: center; margin: 24px 0 8px; flex-wrap: wrap; }
.suggestions button, .older { font-size: 13px; padding: 8px 12px; border: 1px solid #dfdff6; background: #fafaff; color: #5849ba; border-radius: 9px; }
.suggestions button:hover, .older:hover { background: #eeebff; }
.older { display: block; margin: 0 auto 20px; }
.question, .assistant { font-size: 15px; line-height: 1.75; white-space: pre-wrap; }
.question { margin: 0 0 22px auto; max-width: 82%; width: fit-content; border-radius: 15px 15px 3px 15px; padding: 11px 17px; background: #eeebff; color: #352968; }
.assistant { display: flex; gap: 12px; align-items: flex-start; margin-bottom: 28px; }
.assistant > span { width: 34px; height: 34px; flex: none; }
.assistant small { margin: 0 0 5px; }
.assistant p { padding-top: 3px; }
.composer { border: 1px solid #dcddec; border-radius: 14px; margin: 10px 24px 22px; padding: 13px; }
.composer:focus-within { border-color: #9383fb; box-shadow: 0 0 0 3px #f0edff; }
.composer textarea { resize: none; border: 0; outline: 0; padding: 2px; }
.composer small { margin-left: auto; }
.composer .primary { min-height: 35px; padding: 0 13px; }
.error, .setup { font-size: 13px; line-height: 1.7; padding: 10px 14px; margin: 0 24px; border-radius: 9px; background: #fff3ee; }
.setup { background: #fffae9; color: #805523; }
.error button, .setup button { color: #5849ba; text-decoration: underline; }
@media (max-width: 740px) {
  .chat { height: calc(100dvh - 126px); margin: 16px auto; }
  h1 { font-size: 17px; }
  .count { display: none; }
  .timeline { padding: 18px 13px; }
  .composer { padding: 10px; margin: 8px 10px 12px; }
  .composer > div, .suggestions { gap: 7px; }
  .composer small { font-size: 11px; }
  .error, .setup { margin: 0 10px; }
  .welcome { margin-top: 2vh; }
  .welcome h2 { font-size: 20px; }
}
</style>
