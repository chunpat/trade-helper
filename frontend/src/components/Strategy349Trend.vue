<template>
  <article>
    <div class="heading">
      <h2>市场趋势 <small>按合约等权统计</small></h2>
      <el-radio-group v-model="filter" size="small" aria-label="筛选市场方向">
        <el-radio-button value="all">全部 {{ markets.length }}</el-radio-button>
        <el-radio-button v-for="item in counts" :key="item.key" :value="item.key">{{ item.name }} {{ item.count }}</el-radio-button>
      </el-radio-group>
    </div>
    <div class="breadth" aria-hidden="true">
      <div v-for="item in counts" :key="item.key" :class="item.key" :style="{ flex: item.count }" />
    </div>
    <p v-if="incomplete.length">缺少高周期数据，{{ incomplete.join('、') }} 未计入趋势分布。缺少 1H 或 4H 时暂停 D、E 判断。</p>
    <el-table :data="visible" size="small" max-height="260" empty-text="暂无匹配合约" @row-click="choose">
      <el-table-column label="合约" min-width="116" fixed>
        <template #default="{ row }"><el-button link type="primary" @click.stop="choose(row)">{{ base(row.symbol) }}</el-button></template>
      </el-table-column>
      <el-table-column v-if="markets.some(m => m.quote_volume != null)" label="24h 成交额" prop="quote_volume" sortable width="125">
        <template #default="{ row }">{{ (row.quote_volume / 1e8).toFixed(2) }} 亿 U</template>
      </el-table-column>
      <el-table-column label="综合趋势" min-width="112">
        <template #default="{ row }">
          <button type="button" class="detail-link" aria-haspopup="dialog" :aria-label="base(row.symbol) + ' 趋势详情'"
            @click.stop="detailSymbol = row.symbol">
            <strong :class="tone(row.trend?.direction)">{{ row.trend?.label || '数据不足' }}</strong>
            <span>详情</span>
          </button>
        </template>
      </el-table-column>
      <el-table-column label="综合分" prop="trend.score" sortable width="86">
        <template #default="{ row }">{{ row.trend?.score ?? '—' }}</template>
      </el-table-column>
      <el-table-column v-for="key in periods" :key="key" :label="key" width="62" align="center">
        <template #default="{ row }">
          <el-popover v-if="row.trend" trigger="click" placement="top" width="258">
            <template #reference>
              <button class="score" :class="tone(row.trend.frames[key].score)" @click.stop>
                {{ signed(row.trend.frames[key].score) }}
              </button>
            </template>
            <strong>{{ base(row.symbol) }} · {{ key }} · {{ stamp(row.trend.frames[key].end) }}</strong>
            <div v-for="line in evidence(row.trend.frames[key])" :key="line">{{ line }}</div>
          </el-popover>
          <span v-else>—</span>
        </template>
      </el-table-column>
      <el-table-column label="1H / 4H" width="92">
        <template #default="{ row }"><span :class="tone(row.alignment)">{{ alignment(row.alignment) }}</span></template>
      </el-table-column>
      <el-table-column label="5m 状态" min-width="103">
        <template #default="{ row }">{{ row.trend?.stage || '—' }}</template>
      </el-table-column>
      <el-table-column label="距 MA99" min-width="100">
        <template #default="{ row }">{{ row.trend?.distance != null ? row.trend.distance.toFixed(2) + ' ATR' : '—' }}</template>
      </el-table-column>
    </el-table>
    <p>点击综合趋势查看详情，点击周期分数查看依据，点击合约筛选形态。距 MA99 按下跌时的最高价、上涨时的最低价计算，超过 0.5 ATR 不满足顺势 A 的距离条件。</p>
    <el-dialog v-model="detailOpen" append-to-body width="min(520px, calc(100vw - 24px))"
      :title="detailSymbol && base(detailSymbol) + ' / USDT · 趋势详情'" align-center>
      <div v-if="detailMarket" class="breakdown">
        <div v-if="detail" class="summary">
          <div>
            <strong :class="tone(detailMarket.trend.direction)">{{ detailMarket.trend.label }} · 综合 {{ signed(detailMarket.trend.score) }} 分</strong>
            <span>{{ stamp(end) }} 收盘</span>
          </div>
          <p>综合分由大趋势 45%、1H（{{ signed(frames['1H'].score) }} 分）30%、短线 25% 加权计算。</p>
        </div>
        <div v-else class="summary">周期数据不足，暂无法解读大趋势和当前阶段。</div>
        <template v-if="detail">
          <section>
            <h3>大趋势 <strong :class="tone(detail.major.direction)">{{ detail.major.label }}</strong></h3>
            <p>日线 {{ signed(frames['1D'].score) }} · 4H {{ signed(frames['4H'].score) }}　按 1 ∶ 2 加权得 {{ signed(detail.major.score) }} 分</p>
            <p>下次收盘　4H {{ stamp(nextClose('4H')) }} · 日线 {{ stamp(nextClose('1D')) }}</p>
          </section>
          <section>
            <h3>当前阶段 <strong :class="tone(detail.phase.direction)">{{ detail.phase.label }}</strong></h3>
            <p>15m {{ signed(frames['15m'].score) }} · 5m {{ signed(frames['5m'].score) }}　按 3 ∶ 2 加权得 {{ signed(detail.phase.score) }} 分</p>
            <p>下次收盘　5m {{ stamp(nextClose('5m')) }} · 15m {{ stamp(nextClose('15m')) }}</p>
          </section>
        </template>
        <section>
          <h3>入场状态 <strong>{{ entry.label }}</strong></h3>
          <p>{{ modeName }} · {{ entry.summary }}</p>
          <p>当前 1H / 4H 的 MA20 {{ detailMarket.alignment == null ? '数据不足' : alignment(detailMarket.alignment) }}<template v-if="detail"> · 1H 下次收盘 {{ stamp(nextClose('1H')) }}</template></p>
        </section>
        <section>
          <h3>持仓周期 <strong>最长 {{ timing.holdMinutes === 240 ? '4 小时' : timing.holdMinutes + ' 分钟' }}</strong></h3>
          <p>形态形成后 {{ timing.waitBars }} 根内确认（{{ timing.waitMinutes }} 分钟），仅在确认后的下一根开盘模拟入场。</p>
          <p>成交后最多持有 {{ timing.holdBars }} 根 {{ timing.minutes }} 分钟线，触及止损或目标提前退出。趋势更新不重置持仓时间。</p>
          <p v-if="!activeSignals.length">当前没有生效中的形态或模拟持仓。</p>
          <template v-else>
            <p>以下剩余时间按 {{ stamp(end) }} 收盘计算。</p>
            <strategy349-window v-for="signal in activeSignals" :key="signal.key"
              :signal="signal" :end="end" :timing="timing" :zone="zone" />
          </template>
        </section>
        <p v-if="detail" class="explanation">分组仅用于解读。分数绝对值低于 25 为震荡，达到 60 为强。组内两周期分数绝对值均达到 25 且方向相反时标为分歧。入场以所选档位的形态确认为准。</p>
      </div>
    </el-dialog>
  </article>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { formatDateTime } from '@/utils/datetime'
import { entryDetails, signalWindow, trendDetails } from '@/utils/strategy349Trend.mjs'
import Strategy349Window from './Strategy349Window.vue'
const props = defineProps({ markets: Array, zone: String, signals: Array, modeName: String, timing: Object, end: Number })
const emit = defineEmits(['choose'])
const periods = ['1D', '4H', '1H', '15m', '5m']
const filter = ref('all')
const detailSymbol = ref('')
const detailMarket = computed(() => props.markets.find(m => m.symbol === detailSymbol.value))
const detailOpen = computed({
  get: () => Boolean(detailSymbol.value),
  set: open => { if (!open) detailSymbol.value = '' }
})
watch(detailMarket, market => { if (!market) detailSymbol.value = '' })
const frames = computed(() => detailMarket.value?.trend?.frames)
const detail = computed(() => trendDetails(frames.value))
const activeSignals = computed(() => props.signals.filter(s =>
  s.symbol === detailSymbol.value && signalWindow(s, props.end, props.timing)))
const entry = computed(() => entryDetails(activeSignals.value, detail.value?.observation))
const periodMinutes = { '1D': 1440, '4H': 240, '1H': 60, '15m': 15, '5m': 5 }
const nextClose = key => frames.value[key].end + periodMinutes[key] * 60000
const base = s => s.replace(/(-USDT-SWAP|USDT)$/, '')
const stamp = t => formatDateTime(t, props.zone, { year: undefined })
const tone = d => d == null ? 'unknown' : d > 0 ? 'up' : d < 0 ? 'down' : 'flat'
const signed = n => n > 0 ? '+' + n : n
const alignment = d => d == null ? '—' : d > 0 ? '同涨' : d < 0 ? '同跌' : '未同向'
const incomplete = computed(() => props.markets.filter(m => !m.trend).map(m => base(m.symbol)))
const counts = computed(() => Object.entries({ up: '上涨', flat: '震荡', down: '下跌' })
  .map(([key, name]) => ({ key, name, count: props.markets.filter(m => tone(m.trend?.direction) === key).length })))
const visible = computed(() => props.markets.filter(m => filter.value === 'all' || tone(m.trend?.direction) === filter.value))
const choose = row => emit('choose', row.symbol)
const price = p => Number(p.toPrecision(7))
const evidence = f => [
  '收盘 ' + price(f.close) + ' · ADX ' + f.adx,
  'MA20 ' + price(f.ma20) + ' · 三根变化 ' + signed(price(f.slope)),
  'MA60 ' + price(f.ma60) + ' · MA99 ' + price(f.ma99),
  'DIF ' + price(f.dif) + ' · 柱体 ' + price(f.hist),
  '近两组六根高低点' + (f.structure === 2 ? '均抬高' : f.structure === -2 ? '均降低' : '未同步变化')
]
</script>

<style scoped>
.heading { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; }
h2 { margin: 0; font-size: 16px; }
p, small { color: #617389; font-size: 13px; line-height: 1.6; font-weight: normal; margin: 10px 0 0; }
small { margin-left: 6px; }
.breadth { display: flex; height: 6px; overflow: hidden; background: #eef2f6; border-radius: 4px; }
.breadth > div { background: currentColor; }
.breadth .flat { color: #abbacb; }
.up { color: #008569; }
.down { color: #c03c4d; }
.flat { color: #647489; }
.score { border: 0; border-radius: 4px; padding: 3px 0; width: 43px; cursor: pointer; font: inherit; background: #eef2f6; }
.score.up { background: #e2f6ef; }
.score.down { background: #fcebed; }
.detail-link { display: inline-flex; align-items: center; gap: 6px; padding: 0; border: 0; background: none; color: #276cba; font: inherit; cursor: pointer; }
.score:hover, .detail-link:hover span { text-decoration: underline; }
.summary { color: #52667c; background: #f2f6fa; border-radius: 6px; padding: 12px; }
.summary > div { display: flex; flex-wrap: wrap; gap: 6px; justify-content: space-between; }
.breakdown { max-height: calc(100dvh - 130px); overflow-y: auto; }
.breakdown section { padding: 12px 2px; border-bottom: 1px solid #e7edf3; }
.breakdown h3 { display: flex; align-items: baseline; gap: 14px; font-size: 14px; color: #465974; margin: 0; }
.breakdown strong { font-size: 16px; }
.breakdown p { margin-top: 6px; }
.breakdown .explanation { margin-top: 12px; font-size: 12px; }
</style>
