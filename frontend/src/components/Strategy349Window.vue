<template>
  <div v-if="period" class="window">
    <strong>{{ signal.kind }} · {{ signal.side === 'long' ? '多' : '空' }}　{{ state }}</strong>
    <template v-if="signal.status === 'waiting'">
      <div>{{ stamp(period.start) }} 形成，最迟在 {{ stamp(period.deadline) }} 收盘时确认。收盘价须{{ signal.side === 'long' ? '高于' : '低于' }} {{ signal.trigger }}。</div>
      <div>还可等 {{ period.remaining }} 根。提前触及止损或目标即失效。</div>
    </template>
    <template v-else-if="signal.status === 'confirmed'">
      <div>{{ stamp(period.start) }} 确认，仅在下一根开盘模拟入场，{{ stamp(period.checkAt) }} 收盘核实成交。</div>
      <div>若成交，最迟 {{ stamp(period.deadline) }} 退出。</div>
    </template>
    <template v-else>
      <div>{{ stamp(period.start) }} 模拟入场，最迟 {{ stamp(period.deadline) }} 退出。</div>
      <div>已持有 {{ held * timing.minutes }} 分钟，最多剩 {{ period.remaining }} 根（{{ period.remaining * timing.minutes }} 分钟）。</div>
      <el-progress :percentage="Math.round(held * 100 / timing.holdBars)" :show-text="false" :stroke-width="5" />
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { formatDateTime } from '@/utils/datetime'
import { signalWindow } from '@/utils/strategy349Trend.mjs'

const props = defineProps({ signal: Object, end: Number, timing: Object, zone: String })
const period = computed(() => signalWindow(props.signal, props.end, props.timing))
const held = computed(() => props.timing.holdBars - period.value.remaining)
const state = computed(() => ({ waiting: '等待确认', confirmed: '新确认 · 待核实成交', tracking: '模拟持仓中' }[props.signal.status]))
const stamp = t => formatDateTime(t, props.zone, { year: undefined })
</script>

<style scoped>
.window { padding: 10px 12px; margin-top: 8px; background: #f2f6fa; color: #52667c; border-radius: 6px; font-size: 13px; line-height: 1.65; }
.window strong { color: #254364; }
.window .el-progress { margin-top: 6px; }
</style>
