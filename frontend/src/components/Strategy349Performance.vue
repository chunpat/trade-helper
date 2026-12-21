<template>
  <div class="performance">
    <section>
      <header>
        <h3>累计收益</h3>
        <div class="controls">
          <el-radio-group v-model="metric" size="small" aria-label="收益口径">
            <el-radio-button value="total">含浮盈亏</el-radio-button>
            <el-radio-button value="closed">已实现</el-radio-button>
          </el-radio-group>
          <el-radio-group v-model="unit" size="small" aria-label="收益单位">
            <el-radio-button value="USDT">USDT</el-radio-button>
            <el-radio-button value="%">收益率</el-radio-button>
          </el-radio-group>
          <el-radio-group :model-value="days" size="small" :disabled="loading" aria-label="时间范围" @change="$emit('range', $event)">
            <el-radio-button v-for="range in ranges" :key="range[0]" :value="range[0]">{{ range[1] }}</el-radio-button>
          </el-radio-group>
        </div>
      </header>
      <div class="legend">
        <button v-for="line in lines" :key="line.mode" :aria-pressed="!hidden.includes(line.mode)"
          :disabled="lines.length === 1" :style="{ '--accent': colors[line.mode] }" @click="toggle(line.mode)">
          {{ names[line.mode] }} <b>{{ signed(line.last) }}{{ line.last == null ? '' : unit === '%' ? '%' : ' U' }}</b>
        </button>
      </div>
      <div v-show="plottable" ref="host" class="chart" role="img" :aria-label="'横轴为时间，纵轴为累计净收益（' + unit + '）'"></div>
      <p v-if="!plottable" class="empty">{{ points.length < 2 ? '等待首次分钟记账' : '暂无可用的分钟估值，请查看已实现收益' }}</p>
      <p>按初始资金计算累计净收益，切换时间范围不重置收益。{{ metric === 'total' ? '浮盈亏已估扣平仓成本。' : '仅统计已平仓交易。' }}
        <span v-if="interval > 1">每 {{ interval }} 分钟取区间末值。</span>
        <span v-if="partial">{{ time(report.performance.since) }} 前仅能还原已实现收益。</span>
        <span v-if="hasGap">缺失估值处留空。</span>
      </p>
    </section>
    <section class="holdings">
      <header>
        <h3>当前持仓 <span>{{ visible.length }}</span></h3>
        <el-radio-group v-if="report.config.modes.length > 1" v-model="filter" size="small" aria-label="持仓模式">
          <el-radio-button value="all">全部</el-radio-button>
          <el-radio-button v-for="(label, mode) in names" :key="mode" :value="mode">{{ label.slice(0, 1) }} 组</el-radio-button>
        </el-radio-group>
      </header>
      <p v-if="!visible.length" class="empty">暂无已成交的持仓，待确认和挂单可在下方记录中查看</p>
      <div v-else class="positions">
        <div class="row headings">
          <span>合约 / 来源</span><span>开仓金额 / 数量</span><span>入场价 / 最新价</span>
          <span>浮动净收益 / 收益率</span><span>止盈 / 当前止损</span><span>持有时间 / 成交时间</span>
        </div>
        <div v-for="pos in visible" :key="pos.symbol + pos.mode" class="row">
          <div><strong>{{ pos.symbol }}</strong> <b :class="pos.side">{{ pos.side === 'long' ? '多' : '空' }}</b><small>{{ pos.mode === 'portfolio' ? pos.kind + ' · ' + kinds[pos.kind] + ' / ' + entries[pos.entryMode] : names[pos.mode] }}</small></div>
          <div><span class="field">开仓 / 数量</span>{{ number(pos.size) }} U<small>{{ price(pos.quantity) }}</small></div>
          <div><span class="field">入场 / 最新</span>{{ price(pos.entry) }}<small :title="time(pos.markAt)">{{ price(pos.mark) }}
            <em v-if="stale || pos.delayed">延迟 {{ clock(pos.markAt) }}</em></small></div>
          <div><span class="field">浮动净收益</span><b :class="tone(pos.pnl)">{{ signed(pos.pnl) }} U</b><small :class="tone(pos.net_pct)">{{ signed(pos.net_pct) }}%</small></div>
          <div><span class="field">止盈 / 止损</span>{{ price(pos.target) }}<small>{{ price(pos.stop) }}</small></div>
          <div><span class="field">持有 / 成交</span>{{ pos.held ?? 0 }} 分钟<small>{{ time(pos.fill, true) }}</small></div>
        </div>
      </div>
      <p v-if="visible.length">持仓收益率按开仓金额计算。最新价取已收盘的 1 分钟行情。</p>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { formatDateTime, resolveDisplayTimezone } from '@/utils/datetime'
import { openPositions, profitSeries } from '@/utils/strategy349Performance.mjs'

const props = defineProps({ report: Object, names: Object, kinds: Object, zone: String, days: Number, stale: Boolean, loading: Boolean })
defineEmits(['range'])
const ranges = [[1, '24 小时'], [7, '7 天'], [30, '30 天'], [0, '全部']]
const entries = { direct: '挂单', retest: '二次确认', market: '市价' }
const colors = { portfolio: '#2468d8', direct: '#2468d8', retest: '#008578', market: '#9152d1' }
const number = n => n == null ? '—' : n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const signed = n => (n > 0 ? '+' : '') + number(n)
const price = n => n == null ? '—' : Number(n.toPrecision(9))
const tone = n => n > 0 ? 'long' : n < 0 ? 'short' : ''
const time = (t, short = false) => t ? formatDateTime(t, props.zone, short ? { year: undefined } : {}) : '—'
const clock = t => time(t).slice(-5)
const filter = ref('all')
const visible = computed(() => openPositions(props.report).filter(p => filter.value === 'all' || p.mode === filter.value))
const points = computed(() => props.report.performance?.points || [])
const partial = computed(() => points.value[0]?.[0] < props.report.performance?.since)
const interval = computed(() => props.report.performance?.step / 60000)
const metric = ref(partial.value ? 'closed' : 'total')
const unit = ref('USDT')
const hidden = ref([])
const host = ref(null)
const lines = computed(() => props.report.config.modes.map(mode => {
  const data = profitSeries(points.value, mode, metric.value === 'closed', unit.value === '%', props.report.capital)
  return { mode, data, last: data.at(-1)?.[1] }
}))
const shown = computed(() => lines.value.filter(s => !hidden.value.includes(s.mode)))
const plottable = computed(() => points.value.length > 1 && shown.value.some(s => s.data.some(p => p[1] != null)))
const hasGap = computed(() => shown.value.some(s => s.data.some(p => p[1] == null)))
function toggle(mode) {
  if (hidden.value.includes(mode)) hidden.value = hidden.value.filter(key => key !== mode)
  else if (shown.value.length > 1) hidden.value = [...hidden.value, mode]
  else hidden.value = []
}

let chart, observer
function draw() {
  if (!host.value || !plottable.value || !host.value.clientWidth) return
  if (!chart) chart = echarts.init(host.value)
  chart.resize()
  const small = host.value.clientWidth < 540
  const start = points.value[0][0]
  const end = points.value.at(-1)[0]
  const zone = resolveDisplayTimezone(props.zone)
  const label = t => {
    if (end - start < 300000) return formatDateTime(t, props.zone, { second: '2-digit' }).slice(-8)
    if (end - start <= 86400000) return clock(t)
    return end - start < 4 * 86400000 ? time(t, true) : time(t, true).split(' ')[0]
  }
  const flat = shown.value.every(s => s.data.every(p => !p[1]))
  chart.setOption({
    animation: false,
    grid: { top: 36, bottom: 36, left: 6, right: 22, containLabel: true },
    tooltip: { trigger: 'axis', confine: true, formatter: items => {
      if (!items.length) return ''
      return [time(items[0].value[0]), ...items.map(i => i.marker + i.seriesName + '　' +
        (i.value[1] == null ? '缺少数据' : signed(i.value[1]) + ' ' + unit.value))].join('<br>')
    } },
    xAxis: {
      type: 'time', min: start, max: end, minInterval: end - start < 300000 ? 1000 : 60000, splitNumber: small ? 3 : 8,
      name: '时间 · ' + zone, nameLocation: 'middle', nameGap: 30,
      axisLine: { onZero: false, lineStyle: { color: '#8394a7' } },
      axisLabel: { formatter: label, hideOverlap: true, color: '#60758c' }
    },
    yAxis: {
      type: 'value', name: unit.value === '%' ? '收益率 (%)' : '净收益 (USDT)', splitNumber: 4,
      nameTextStyle: { align: 'left', color: '#60758c' },
      min: flat ? -1 : undefined, max: flat ? 1 : undefined,
      axisLabel: { color: '#60758c' }, splitLine: { lineStyle: { color: '#e7eef6', type: 'dashed' } }
    },
    series: shown.value.map(({ mode, data }) => ({
      name: props.names[mode], type: 'line', step: 'end', color: colors[mode], data,
      symbol: 'circle', symbolSize: (_, params) => {
        const i = params.dataIndex
        return i === data.length - 1 || (data[i - 1]?.[1] == null && data[i + 1]?.[1] == null) ? 6 : 0
      },
      lineStyle: { width: 2 }, connectNulls: false
    }))
  }, true)
}
onMounted(() => {
  observer = new ResizeObserver(draw)
  observer.observe(host.value)
  draw()
})
watch([shown, () => props.zone], draw, { flush: 'post' })
onUnmounted(() => { observer?.disconnect(); chart?.dispose() })
</script>

<style scoped>
.performance { display: grid; gap: 14px; min-width: 0; grid-template-columns: minmax(0, 1fr); font-variant-numeric: tabular-nums; }
section { background: white; border: 1px solid #dce5ef; border-radius: 10px; padding: 16px 18px; min-width: 0; }
header, .controls, .legend { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
header { justify-content: space-between; }
h3 { margin: 0; font-size: 15px; }
h3 span { color: #2468d8; padding: 2px 7px; background: #ecf4ff; border-radius: 5px; }
.legend { margin: 14px 0 4px; gap: 8px 20px; }
.legend button { background: none; padding: 0; color: #455d77; border: 0; cursor: pointer; font: inherit; font-size: 13px; }
.legend button:disabled { cursor: default; }
.legend button::before { content: ''; display: inline-block; background: var(--accent); width: 15px; height: 3px; border-radius: 2px; vertical-align: middle; margin-right: 6px; }
.legend b { color: var(--accent); margin-left: 4px; }
.legend button[aria-pressed=false] { opacity: 0.45; text-decoration: line-through; }
.chart { height: 270px; }
small, p, .headings, .field { font-size: 12px; color: #657b92; line-height: 1.6; }
p { margin: 8px 0 0; }
p span, em { color: #a25a13; font-style: normal; }
.empty { padding: 24px 0; text-align: center; }
.positions { margin-top: 12px; max-height: 390px; overflow: auto; }
.row { display: grid; align-items: center; grid-template-columns: 1.25fr 1fr 1fr 1.12fr 1fr 1.2fr; text-align: right; padding: 9px 10px; gap: 8px; border-bottom: 1px solid #edf1f6; font-size: 13px; overflow-wrap: anywhere; }
.row > :first-child { text-align: left; }
.headings { background: #f4f8fc; position: sticky; top: 0; font-size: 12px; }
small { display: block; margin-top: 2px; }
.field { display: none; }
.long { color: #078353; }
.short { color: #c43748; }
@media (max-width: 1060px) {
  section { padding: 12px; }
  .row { grid-template-columns: repeat(3, minmax(0, 1fr)); text-align: left; padding: 12px 0; }
  .headings { display: none; }
  .field { display: block; }
}
@media (max-width: 550px) {
  .row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .chart { height: 220px; }
}
</style>
