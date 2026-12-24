<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { ArrowUpRight, BookOpen, Check, CodeXml, Coffee, ListChecks, Monitor, Play, Square, Trees, Workflow } from '@lucide/vue'
import { emptyRun, executeWorkflow, steps, type WorkflowInput } from './api/workflow'
import { types } from './api/client'
import WorkflowProgress from './components/WorkflowProgress.vue'
import Preview from './Preview.vue'

const examples = [
  { icon: Coffee, title: '咖啡店官网', mode: 'html', text: '设计一家街角咖啡店的单页网站，展示招牌饮品、营业时间和地址，支持切换冷热饮菜单。' },
  { icon: Trees, title: '山野旅行手册', mode: 'multi_file', text: '制作山野旅行手册，使用山景和森林图片，展示徒步路线，按难度筛选，样式和脚本独立。' },
  { icon: BookOpen, title: '我的书架', mode: 'vue_project', text: '制作 Vue 书架应用，包含书籍列表和详情页，支持搜索、收藏与取消收藏。' },
] as const
const input = ref<WorkflowInput>({ originalPrompt: '', codeGenType: 'auto', enhance: true })
const run = ref(emptyRun())
const tab = ref<'log' | 'code' | 'preview'>('log')
const running = computed(() => run.value.state === 'running')
const finished = computed(() => run.value.state === 'completed')
const names = computed(() => Object.keys(run.value.files).sort())
const stateLabel = { idle: '等待运行', running: '运行中', completed: '已完成', failed: '运行失败', stopped: '已停止' }
const output = ref<HTMLElement>()
let controller: AbortController | undefined
async function start() {
  if (running.value || !input.value.originalPrompt.trim()) return
  controller = new AbortController()
  run.value = emptyRun()
  tab.value = 'log'
  await executeWorkflow(run.value, { ...input.value }, controller.signal)
  if (finished.value) tab.value = 'preview'
  controller = undefined
}
watch(() => [run.value.messages.length, run.value.reviews.length], () => {
  if (output.value) output.value.scrollTop = output.value.scrollHeight
}, { flush: 'post' })
onUnmounted(() => controller?.abort())
</script>

<template>
  <main class="lab">
    <div class="title">
      <h1>代码生成工作流</h1><span>LangGraph</span>
    </div>
    <p class="intro">独立运行，从需求分析到代码质检。结果仅保留在当前页面，不会写入我的应用。</p>
    <div class="layout">
      <aside>
        <form @submit.prevent="start">
          <label for="wf-prompt">网站需求</label>
          <textarea id="wf-prompt" v-model="input.originalPrompt" required :disabled="running" maxlength="8000"
            rows="4" placeholder="描述你想要的网站、功能和风格…" />
          <div class="options">
            <select v-model="input.codeGenType" aria-label="生成类型" :disabled="running">
              <option value="auto">自动选型</option>
              <option v-for="(label, id) in types" :key="id" :value="id">{{ label }}</option>
            </select>
            <label><input v-model="input.enhance" type="checkbox" :disabled="running" />增强提示词</label>
          </div>
          <button v-if="running" type="button" class="secondary" @click="controller?.abort()"><Square :size="13" />停止运行</button>
          <button v-else class="primary" :disabled="!input.originalPrompt.trim()"><Play :size="15" />{{ run.state === 'idle' ? '运行工作流' : '重新运行' }}</button>
          <small>一次运行可能产生多次模型调用。</small>
        </form>
        <section>
          <div class="line"><h2>执行进度</h2><span role="status" :class="run.state">{{ stateLabel[run.state] }}</span></div>
          <WorkflowProgress :run="run" />
          <p v-if="run.error" role="alert" class="error">{{ run.error }}</p>
          <small v-if="run.calls !== undefined">模型调用 {{ run.calls }} 次 · 自动修复 {{ run.retry }} 次</small>
        </section>
      </aside>
      <article>
        <div class="tabs">
          <button :class="{ chosen: tab === 'log' }" @click="tab = 'log'"><ListChecks :size="16" />执行记录</button>
          <button :class="{ chosen: tab === 'code' }" :disabled="!names.length" @click="tab = 'code'"><CodeXml :size="16" />源码</button>
          <button :class="{ chosen: tab === 'preview' }" :disabled="!finished" @click="tab = 'preview'"><Monitor :size="16" />网站预览</button>
          <small v-if="run.mode">{{ types[run.mode] }}</small>
        </div>
        <div v-if="run.state === 'idle'" class="examples">
          <div class="mark"><Workflow :size="32" /></div>
          <h2>从一个示例开始</h2>
          <p>选择示例填入需求，修改后即可运行。</p>
          <button v-for="item in examples" :key="item.title" @click="input.originalPrompt = item.text; input.codeGenType = item.mode">
            <component :is="item.icon" :size="21" /><span>{{ item.title }}<small>{{ types[item.mode] }}</small></span>
            <ArrowUpRight :size="17" />
          </button>
        </div>
        <div v-else-if="tab === 'log'" ref="output" class="log">
          <div v-for="message in run.warnings" :key="message" class="warning">{{ message }}</div>
          <section v-if="run.completed.image_aggregator">
            <h2>图片素材</h2>
            <p>{{ run.images.map(image => image.description).join('、') || '本次未选用图片素材' }}</p>
          </section>
          <details v-if="run.enhanced" :open="run.current === 'prompt_enhancer'">
            <summary>查看生成提示词</summary>
            <p>{{ run.enhanced }}</p>
          </details>
          <section v-if="run.messages.length || run.note">
            <h2>代码生成</h2>
            <p v-if="run.note">{{ run.note }}</p>
            <details v-if="run.messages.length > 6"><summary>查看更早的操作</summary>
              <p v-for="(line,i) in run.messages.slice(0,-6)" :key="i">{{ line }}</p>
            </details>
            <p v-for="(line,i) in run.messages.slice(-6)" :key="i">{{ line }}</p>
          </section>
          <section v-for="review in run.reviews" :key="review.retry_count" :class="review.is_valid ? 'pass' : 'warning'">
            <h2>{{ review.retry_count ? '第 ' + review.retry_count + ' 次修复后' : '首次' }}质检 · {{ review.is_valid ? '通过' : '未通过' }}</h2>
            <p v-for="line in review.errors" :key="line">{{ line }}</p>
            <p v-for="line in review.suggestions" :key="line">建议 · {{ line }}</p>
          </section>
          <section v-if="run.buildResult" :class="run.buildResult.status === 'built' ? 'pass' : 'warning'">
            <h2>Vue 工程构建 · {{ run.buildResult.status === 'built' ? `通过（${run.buildResult.fileCount ?? 0} 个文件）` : '失败' }}</h2>
            <p v-if="run.buildResult.message">{{ run.buildResult.message }}</p>
            <details :open="run.buildResult.status !== 'built'"><summary>查看构建日志</summary>
              <p>{{ run.buildResult.log || run.buildLog }}</p>
            </details>
          </section>
          <p v-if="running" role="status" class="now">{{ run.current ? steps[run.current] : '开始执行' }}…</p>
          <p v-if="finished" class="now"><Check :size="16" /> 已生成 {{ names.length }} 个文件，可在浏览器中预览。</p>
          <p v-if="run.error" class="error">{{ run.error }}</p>
        </div>
        <template v-if="tab === 'code'">
          <select v-model="run.selected" aria-label="源码文件"><option v-for="name in names" :key="name">{{ name }}</option></select>
          <pre>{{ run.files[run.selected] }}</pre>
        </template>
        <div v-if="finished && run.mode" v-show="tab === 'preview'" class="preview">
          <small v-if="run.mode === 'vue_project'">{{ run.dist ? '服务端构建产物预览' : '浏览器沙箱预览 · 未取得服务端构建产物' }}</small>
          <Preview :version="{ codeGenType: run.mode }" :files="run.files" :dist="run.dist" />
        </div>
      </article>
    </div>
  </main>
</template>
<style scoped>
.lab { margin: 32px auto; width: min(1190px, 92%); }
.title, .line, .options, .options label, .tabs, .tabs button, .examples button, .now { display: flex; align-items: center; gap: 10px; }
.title span, .line span { background: #efedff; color: #6048cf; padding: 5px 10px; font-size: 12px; border-radius: 8px; }
.intro, .examples p, form small { color: #67718b; font-size: 14px; margin: 10px 0 22px; line-height: 1.65; }
.layout { display: grid; grid-template-columns: 330px minmax(0,1fr); gap: 20px; }
aside, article { border-radius: 16px; background: white; border: 1px solid #e1e5f0; min-width: 0; }
aside section, form { padding: 21px; }
form { border-bottom: 1px solid #ebedf6; }
form > label, h2, summary { font-size: 15px; font-weight: 600; }
textarea { line-height: 1.6; min-height: 90px; margin: 12px 0 8px; }
.line, .options { justify-content: space-between; }
.options label { font-size: 13px; gap: 6px; }
.options input { accent-color: #6552e4; width: 15px; height: 15px; }
.options select { width: 50%; font-size: 13px; padding: 9px; }
form button { width: 100%; margin-top: 16px; }
form small { text-align: center; font-size: 12px; margin: 8px 0 0; }
.line .completed, .pass { color: #087758; background: #eaf9f5; }
.line .failed, .warning { color: #9a481f; background: #fff5e8; }
article { display: flex; flex-direction: column; overflow: hidden; height: max(665px, calc(100vh - 224px)); }
.tabs { padding: 0 20px; gap: 22px; border-bottom: 1px solid #e8eaf2; }
.tabs button { gap: 6px; min-height: 58px; font-size: 14px; color: #69708a; border-bottom: 2px solid transparent; }
.tabs button.chosen { color: #6349d8; border-color: currentColor; font-weight: 600; }
.tabs button:disabled { cursor: default; opacity: .5; }
.tabs small { margin-left: auto; }
.examples { width: min(420px, 88%); margin: auto; text-align: center; }
.mark { background: #eeeaff; border-radius: 18px; width: 64px; height: 64px; display: grid; place-items: center; margin: 0 auto 20px; color: #6652dc; }
.examples h2 { font-size: 21px; }
.examples button { border: 1px solid #e4e6f2; width: 100%; text-align: left; margin-top: 12px; padding: 14px 18px; border-radius: 12px; font-size: 15px; gap: 16px; }
.examples button:hover { background: #faf9ff; border-color: #b6acf6; }
.examples svg { color: #6855db; }
.examples span { flex: 1; }
.log { overflow: auto; padding: 22px; font-size: 14px; line-height: 1.7; }
.log > * { margin-bottom: 15px; border-radius: 11px; padding: 14px 18px; border: 1px solid #e6e9f4; }
.log p, .error { white-space: pre-wrap; overflow-wrap: anywhere; }
summary { cursor: pointer; }
.log p { margin-top: 5px; }
.now { color: #6447cf; }
article > select { border: none; border-radius: 0; padding-left: 22px; }
pre { overflow: auto; margin: 0; background: #1e2335; color: #e6ebff; font: 13px/1.8 Consolas, monospace; padding: 20px; flex: 1; }
.preview { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.preview small { padding: 9px 18px; margin: 0; background: #f6f7ff; }
@media (max-width: 840px) {
  .layout { grid-template-columns: minmax(0,1fr); }
  article { height: 570px; }
  .tabs { gap: 14px; padding: 0 12px; }
  .tabs small { display: none; }
  .tabs button { font-size: 13px; }
  .title h1 { font-size: 24px; }
}
</style>
