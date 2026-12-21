<template>
  <section class="screening">
    <header>
      <div class="title">
        <h3>实时机会筛选</h3>
        <small v-if="book.scan_at">{{ time(book.scan_at) }} 收盘 · 每 5 分钟扫描</small>
        <span v-if="paused || stale || late" class="notice">{{ paused ? '已暂停 · 上次结果' : '数据延迟 · 上次结果' }}</span>
      </div>
      <div class="controls">
        <button v-if="book.scan_at" class="pool" @click="$emit('pool')">达标合约 {{ poolSize }}</button>
        <button :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? '收起' : '展开' }}</button>
      </div>
    </header>
    <p v-if="!book.screening" class="empty">{{ paused ? '恢复接收信号后开始记录筛选结果' : '等待下一轮 5 分钟收盘扫描' }}</p>
    <p v-else-if="book.scan_error && !rows.length" class="notice">{{ book.scan_error }}，本轮没有有效筛选结果。</p>
    <template v-else>
      <div class="summary" aria-label="按筛选结果查看">
        <button v-for="key in tabs" :key="key" :class="key" :aria-pressed="filter === key" @click="choose(key)">
          {{ labels[key] }} <b>{{ counts[key] }}</b>
        </button>
      </div>
      <template v-if="expanded">
        <div class="tools">
          <div class="stages">
            <small v-if="stages.length">过滤环节</small>
            <button v-for="[label, count] in stages" :key="label" :aria-pressed="stage === label"
              @click="byStage(label)">{{ label }} {{ count }}</button>
          </div>
          <input v-model.trim="keyword" type="search" placeholder="搜索合约或原因" aria-label="搜索合约或原因">
        </div>
        <div v-if="visible.length" class="list">
          <div class="row heading">
            <span>合约 / 战法</span><span>形态形成</span><span>收盘 / 突破位</span><span>结果</span><span>判定依据</span>
          </div>
          <details v-for="row in visible" :key="[row.symbol,row.kind,row.side,row.formed_at].join('-')">
            <summary class="row">
              <span class="symbol"><strong>{{ row.symbol }}</strong>
                <small v-if="row.kind">{{ row.kind }} · {{ kinds[row.kind] }} <b :class="row.side">{{ row.side === 'long' ? '多' : '空' }}</b></small>
              </span>
              <span class="formed">{{ time(row.formed_at) }}</span>
              <span class="price"><i>收盘 / 突破</i>{{ price(row.close) }} <small>{{ price(row.trigger) }}</small></span>
              <span class="status"><b :class="row.status">{{ labels[row.status] }}</b>
                <small v-if="row.status === 'waiting' && !paused && !stale && !late">{{ remainingTime(row.expires, now) }}</small>
                <small v-else>{{ row.stage }}</small>
              </span>
              <span class="why">{{ row.reason }}</span>
            </summary>
            <div class="evidence">
              <p v-if="row.pattern">{{ row.pattern }}</p>
              <p>24h 成交额 {{ formatVolume(book.pool[row.symbol]) }}
                <template v-if="row.kind"> · 形态止损 {{ price(row.stop) }} · 目标 {{ price(row.target) }} · 确认截止 {{ time(row.expires) }}</template>
                <template v-if="row.confirmed_at"> · 确认于 {{ time(row.confirmed_at) }}</template>
              </p>
            </div>
          </details>
        </div>
        <p v-else class="empty">{{ rows.length ? '当前筛选条件下没有记录' : poolSize ? '本轮未识别到确认窗口内的形态' : '本轮没有满足成交额及排除条件的合约' }}</p>
        <p class="hint">同一合约可出现多个形态。点击行查看形态依据和价位。已接收表示已进入模拟委托流程，实际成交见交易记录。</p>
      </template>
    </template>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { formatDateTime } from '@/utils/datetime'
import { formatVolume } from '@/utils/strategy349Pool.mjs'
import { screeningRows, screeningSummary, remainingTime } from '@/utils/strategy349Screening.mjs'

const props = defineProps({ book: Object, kinds: Object, zone: String, paused: Boolean, stale: Boolean })
defineEmits(['pool'])
const labels = { all: '全部形态', waiting: '等待突破', accepted: '已接收', filtered: '已过滤', previous: '此前已确认', failed: '行情缺失' }
const expanded = ref(true)
const filter = ref('all')
const stage = ref('')
const keyword = ref('')
const now = ref(Date.now())
const late = computed(() => props.book.scan_at && now.value - props.book.scan_at > 390000)
const poolSize = computed(() => Object.keys(props.book.pool).length)
const rows = computed(() => screeningRows(props.book))
const summary = computed(() => screeningSummary(rows.value))
const counts = computed(() => summary.value.counts)
const stages = computed(() => summary.value.stages)
const tabs = computed(() => Object.keys(labels).filter(k => !['failed', 'previous'].includes(k) || counts.value[k]))
const visible = computed(() => rows.value.filter(row => {
  if (filter.value === 'all' ? row.status === 'failed' : filter.value !== row.status) return false
  if (stage.value && stage.value !== row.stage) return false
  return [row.symbol, row.reason, props.kinds[row.kind]].join(' ').toLowerCase().includes(keyword.value.toLowerCase())
}))
function choose(key) {
  filter.value = key
  stage.value = ''
  expanded.value = true
}
function byStage(label) {
  const next = stage.value === label ? '' : label
  choose('filtered')
  stage.value = next
}
watch(() => props.book.scan_at, () => {
  if (!tabs.value.includes(filter.value)) filter.value = 'all'
  if (!stages.value.some(([label]) => label === stage.value)) stage.value = ''
  if (!counts.value.all && counts.value.failed) filter.value = 'failed'
}, { immediate: true })
const time = value => value ? formatDateTime(value, props.zone, { year: undefined }) : '—'
const price = value => value == null ? '—' : Number(value.toPrecision(9))
let timer
onMounted(() => { timer = setInterval(() => { now.value = Date.now() }, 1000) })
onUnmounted(() => clearInterval(timer))
</script>

<style scoped>
.screening { min-width: 0; background: #fff; border: 1px solid #dce5ef; border-radius: 10px; padding: 16px 18px; color: #183247; font-size: 13px; }
header, .title, .controls, .tools, .stages, .summary { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
header, .tools { justify-content: space-between; }
h3, p { margin: 0; }
h3 { font-size: 15px; }
small, .hint, .heading, i { font-size: 12px; color: #647990; font-style: normal; }
button, input { font: inherit; color: #51677e; background: #fff; border: 1px solid #dce5ef; border-radius: 6px; padding: 5px 10px; }
button { cursor: pointer; }
button:hover, button[aria-pressed=true] { background: #eff6ff; border-color: #609ff4; color: #2266be; }
.pool { color: #2266be; }
.summary { margin-top: 14px; }
.summary button { padding: 8px 14px; display: flex; gap: 12px; align-items: center; }
.summary b { font-size: 17px; }
.waiting b, .status .waiting, .notice { color: #a65c00; }
.accepted b, .status .accepted, .long { color: #078353; }
.filtered b, .failed b, .status .failed, .short { color: #bf394b; }
.status .filtered, .status .previous { color: #60758c; }
.tools { margin: 12px 0 8px; }
.stages button { font-size: 12px; padding: 4px 8px; }
.list { max-height: 328px; overflow: auto; }
.row { display: grid; grid-template-columns: 1.35fr 1fr 1fr 1fr 3.1fr; align-items: center; gap: 10px; padding: 9px 10px; border-bottom: 1px solid #edf1f6; }
.heading { position: sticky; top: 0; background: #f4f8fc; }
summary { cursor: pointer; list-style: none; overflow-wrap: anywhere; }
summary::-webkit-details-marker { display: none; }
summary:hover, details[open] { background: #f8fbff; }
.row small { display: block; margin-top: 3px; }
.why { line-height: 1.6; display: flex; justify-content: space-between; gap: 6px; }
.why::after { content: '⌄'; color: #71869c; }
details[open] .why::after { transform: rotate(180deg); }
.evidence { background: #f2f7fd; padding: 10px 14px; line-height: 1.8; color: #445f77; }
.hint, .notice { margin-top: 10px; line-height: 1.6; }
.empty { padding: 20px 0; color: #647990; text-align: center; }
i { display: none; }
@media (max-width: 1080px) {
  .screening { padding: 12px; }
  .row { grid-template-columns: 1.2fr 1fr 1fr; gap: 6px; padding: 10px 2px; }
  .heading { display: none; }
  .formed { grid-row: 2; grid-column: 1 / -1; font-size: 12px; color: #647990; }
  .formed::before { content: '形成于 '; }
  .why { grid-column: 1 / -1; }
  .price i { display: block; }
  .price small { display: inline; }
  .price small::before { content: '/ '; }
  .summary button { padding: 6px 9px; gap: 6px; }
  input { max-width: 100%; }
}
</style>
