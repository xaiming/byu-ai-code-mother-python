<script setup lang="ts">
import { Check, CircleAlert, LoaderCircle, Minus, Square } from '@lucide/vue'
import { steps, type Run, type NodeId } from '../api/workflow'
const props = defineProps<{ run: Run }>()
function status(node: NodeId) {
  const run = props.run
  if (run.current === node && run.state !== 'completed') return run.state
  if (['待接入', '无需构建'].includes(run.completed[node] ?? '')) return 'skip'
  if (run.completed[node] === '未通过') return 'failed'
  return run.completed[node] ? 'done' : 'idle'
}
</script>
<template>
  <ol aria-label="节点进度">
    <li v-for="(label, id, i) in steps" :key="id" :class="status(id)">
      <span class="dot">
        <LoaderCircle v-if="status(id) === 'running'" class="spin" :size="15" />
        <Check v-else-if="status(id) === 'done'" :size="14" />
        <CircleAlert v-else-if="status(id) === 'failed'" :size="15" />
        <Minus v-else-if="status(id) === 'skip'" :size="14" />
        <Square v-else-if="status(id) === 'stopped'" :size="10" />
        <template v-else>{{ i + 1 }}</template>
      </span>
      {{ label }}
      <small v-if="status(id) === 'running'">{{ id === 'code_generator' && run.retry ? '修复 ' + run.retry + '/' + run.maxRetries : '执行中' }}</small>
      <small v-else>{{ run.completed[id] }}</small>
    </li>
  </ol>
</template>
<style scoped>
ol { margin: 10px 0 0; padding: 0; }
li { display: flex; align-items: center; gap: 12px; position: relative; min-height: 42px; font-size: 14px; color: #454d66; }
li:not(:last-child)::before { content: ""; position: absolute; top: calc(50% + 12px); height: 18px; left: 11px; border-left: 1px solid #e2e6f0; }
.dot { display: grid; place-items: center; border-radius: 50%; width: 23px; height: 23px; background: #f1f3f9; font-size: 12px; font-weight: 600; }
.idle, .skip, .stopped { color: #747e97; }
.running, .running small { color: #624bdd; font-weight: 600; }
.running .dot { color: white; background: #6552e4; }
.done .dot { color: #13795d; background: #dff6ed; }
li.failed { color: #b45425; background: transparent; }
.failed .dot { background: #fff0df; }
small { margin: 0 0 0 auto; }
</style>
