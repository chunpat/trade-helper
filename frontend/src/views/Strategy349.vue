<template>
  <section class="monitor strategy-349">
    <header class="toolbar">
      <div>
        <h1>349 战法监控</h1>
        <p>{{ sourceLabel }} · USDT 永续合约 · 5 分钟收盘确认 · 仅供观察，不自动交易</p>
      </div>
      <div class="actions">
        <el-button text @click="showRules = true">判定规则</el-button>
        <el-radio-group v-model="tab">
          <el-radio-button value="scan">机会监控</el-radio-button>
          <el-radio-button value="test">历史回测</el-radio-button>
        </el-radio-group>
      </div>
    </header>

    <template v-if="tab === 'scan'">
      <div class="toolbar">
        <p>{{ current ? '最近收盘 ' + stamp(current.end) : '暂无有效收盘快照' }} · 每分钟检查更新</p>
        <el-button size="small" :loading="loading" @click="refresh">刷新行情</el-button>
      </div>
      <el-alert v-if="scanError || stale" type="error" :closable="false"
        :title="scanError || '已进入新的收盘周期，旧信号已隐藏，正在等待最新行情'" />
      <el-alert v-if="current?.failed.length" type="warning" :closable="false"
        :title="'以下合约行情不可用，未参与本轮判断：' + current.failed.map(base).join('、')" />
      <strategy349-trend v-if="available" class="panel" :markets="current.markets" :zone="zone" @choose="focusMarket" />
      <div class="stats">
        <div><span>已扫描合约</span><b>{{ current ? current.markets.length + ' / ' + current.symbols.length : '—' }}</b></div>
        <div><span>本根新确认</span><b class="positive">{{ count('confirmed') }}</b></div>
        <div><span>等待突破</span><b>{{ count('waiting') }}</b></div>
        <div><span>模拟跟踪中</span><b>{{ count('tracking') }}</b></div>
      </div>
      <div v-if="current?.markets.length && !count('confirmed')" class="notice">
        已扫描合约本次收盘没有新确认信号。待确认形态仍需收盘突破，跟踪中的模拟交易已过入场时点。
      </div>
      <article class="panel">
        <div class="toolbar">
          <h2>形态列表 <small>{{ filtered.length }}</small></h2>
          <div class="actions">
            <el-select v-model="scope" aria-label="信号状态" style="width: 148px">
              <el-option label="当前观察" value="active" />
              <el-option label="新确认" value="confirmed" />
              <el-option label="待确认" value="waiting" />
              <el-option label="跟踪中" value="tracking" />
              <el-option label="已结束 · 24h" value="ended" />
            </el-select>
            <el-select v-model="kind" placeholder="全部战法" aria-label="筛选战法" style="width: 144px">
              <el-option label="全部战法" value="all" />
              <el-option v-for="(name, code) in kinds" :key="code" :label="code + ' · ' + name" :value="code" />
            </el-select>
            <el-select v-model="symbol" clearable filterable placeholder="全部合约" aria-label="筛选合约" style="width: 130px">
              <el-option v-for="s in symbols" :key="s" :label="base(s)" :value="s" />
            </el-select>
          </div>
        </div>
        <div class="actions">
          <el-radio-group v-model="alignmentFilter" size="small" aria-label="筛选形成时的趋势">
            <el-radio-button value="all">全部方向</el-radio-button>
            <el-radio-button v-for="name in ['顺势', '逆势', '未同向']" :key="name" :value="name">{{ name }}</el-radio-button>
            <el-radio-button value="B">背离反转 B</el-radio-button>
          </el-radio-group>
          <p>顺逆势按形态形成时的 1H、4H 判定。D、E 为独立实验，可能与原版重叠。</p>
        </div>
        <el-table :data="filtered" max-height="350" highlight-current-row @row-click="select"
          :empty-text="!available ? (loading ? '正在核对收盘行情…' : '行情不可用') : '该条件下没有形态，可切换至已结束查看历史'">
          <el-table-column label="合约 / 方向" width="130">
            <template #default="{ row }"><strong>{{ base(row.symbol) }}</strong> <span :class="row.side">{{ direction(row) }}</span></template>
          </el-table-column>
          <el-table-column label="战法" min-width="138"><template #default="{ row }">{{ row.kind }} · {{ kinds[row.kind] }}</template></el-table-column>
          <el-table-column label="形成时" width="90"><template #default="{ row }">{{ relation(row) }}</template></el-table-column>
          <el-table-column label="状态" width="100"><template #default="{ row }"><el-tag :type="tag(row)">{{ status[row.status] }}</el-tag></template></el-table-column>
          <el-table-column label="形成时间" width="132"><template #default="{ row }">{{ shortTime(row.formed_at) }}</template></el-table-column>
          <el-table-column label="最新收盘" min-width="104"><template #default="{ row }">{{ price(row.close) }}</template></el-table-column>
          <el-table-column label="突破位" min-width="104"><template #default="{ row }">{{ price(row.trigger) }}</template></el-table-column>
          <el-table-column label="净盈亏比" width="96"><template #default="{ row }">{{ row.net_rr.toFixed(2) }}</template></el-table-column>
          <el-table-column width="85" fixed="right"><template #default="{ row }"><el-button link type="primary" :disabled="testing" @click.stop="openTest(row.symbol, row.kind)">回测</el-button></template></el-table-column>
        </el-table>
      </article>

      <article v-if="market" class="panel detail">
        <div>
          <div class="toolbar">
            <h2>{{ base(market.symbol) }} / USDT <small>5 分钟 · MA20 / 60 / 99</small></h2>
            <el-select v-if="!selected" :model-value="market.symbol" @update:model-value="focusMarket" aria-label="查看行情" style="width: 115px">
              <el-option v-for="m in current.markets" :key="m.symbol" :label="base(m.symbol)" :value="m.symbol" />
            </el-select>
          </div>
          <strategy349-chart :market="market" :signal="selected" :zone="zone" />
        </div>
        <aside>
          <p v-if="market.trend">当前{{ market.trend.label }} · {{ market.trend.stage }} · 综合 {{ market.trend.score }} 分</p>
          <template v-if="selected">
            <h2>{{ kinds[selected.kind] }} · {{ direction(selected) }} <small>{{ status[selected.status] }}</small></h2>
            <p>形成时{{ relation(selected) }} · {{ selected.reason }}</p>
            <div class="levels">
              <div><span>结构止损</span><strong>{{ price(selected.stop) }}</strong></div>
              <div><span>参考目标</span><strong>{{ price(selected.target) }}</strong></div>
              <div><span>{{ selected.entry ? '模拟成交' : '测算参考' }}</span><strong>{{ price(selected.reference) }}</strong></div>
              <div><span>扣费后盈亏比</span><strong>{{ selected.net_rr.toFixed(2) }} : 1</strong></div>
            </div>
            <p v-if="selected.confirmed_at">确认于 {{ stamp(selected.confirmed_at) }}</p>
            <p v-if="selected.status === 'waiting'">等待 {{ shortTime(selected.formed_at + 900000) }} 前（含）收盘{{ selected.side === 'long' ? '高于' : '低于' }} {{ price(selected.trigger) }}。</p>
            <p v-if="selected.net_pct != null">模拟净收益 {{ percent(selected.net_pct) }} · {{ shortTime(selected.exit_at) }} 结束</p>
            <p v-else-if="selected.net_rr < 1" class="negative">目标净空间低于止损风险。</p>
          </template>
          <template v-else>
            <h2>观察行情</h2>
            <p>没有匹配的形态。可选择合约查看最近走势，或在“已结束”中复盘失效与止盈案例。</p>
          </template>
          <el-button plain type="primary" :disabled="testing" @click="openTest(market.symbol, selected?.kind)">回测 {{ base(market.symbol) }}</el-button>
        </aside>
      </article>
    </template>

    <template v-else>
      <article class="panel">
        <div class="toolbar">
          <h2>单合约回测</h2>
          <div class="actions">
            <el-select v-model="testSymbol" filterable :disabled="testing" aria-label="回测合约" style="width: 150px">
              <el-option v-for="s in symbols" :key="s" :label="base(s) + ' / USDT'" :value="s" />
            </el-select>
            <el-radio-group v-model="days" :disabled="testing">
              <el-radio-button :value="7">近 7 天</el-radio-button><el-radio-button :value="30">近 30 天</el-radio-button>
            </el-radio-group>
            <el-button type="primary" :disabled="!testSymbol" :loading="testing" @click="runTest">{{ testing ? '校验历史行情中' : '开始回测' }}</el-button>
          </div>
        </div>
        <p>按 1 倍名义敞口复利模拟，各组内同币种不叠仓。单边手续费 0.05% + 滑点 0.02%，未计资金费。仅统计已结束交易。</p>
        <p>形态形成后 3 根内收盘突破，下一根开盘模拟成交。先碰止损或目标即退出，同根双触按止损，满 12 根按收盘退出。</p>
        <el-alert v-if="testError" :title="testError" type="error" :closable="false" />
      </article>
      <template v-if="result">
        <article class="panel">
          <h2>独立回测对比</h2>
          <p>原版 A/B/C、实验 D、实验 E 分别模拟，可能同时持仓，收益不可直接相加。点击行查看对应明细。</p>
          <el-table :data="comparison" row-key="code" highlight-current-row :current-row-key="experiment" @row-click="row => experiment = row.code">
            <el-table-column prop="name" label="策略" min-width="155" />
            <el-table-column prop="count" label="笔数" width="80" />
            <el-table-column v-for="(name, key) in metrics" :key="key" :label="name" min-width="126">
              <template #default="{ row }"><span :class="key === 'mean_pct' ? tone(row[key]) : ''">{{ percent(row[key]) }}</span></template>
            </el-table-column>
          </el-table>
        </article>
        <h2>{{ strategyNames[experiment] }} <small>回测详情</small></h2>
        <p>{{ sources[result.source] }} · {{ result.symbol }} · {{ stamp(result.start) }} 至 {{ stamp(result.end) }} · {{ report.pending }} 个待确认或未结束形态不计入收益</p>
        <div class="stats">
          <div><span>已结束交易</span><b>{{ report.total.count }}</b></div>
          <div><span>净胜率</span><b>{{ percent(report.total.win_pct) }}</b></div>
          <div><span>累计净收益</span><b :class="tone(report.total.return_pct)">{{ percent(report.total.return_pct) }}</b></div>
          <div><span>平仓权益最大回撤</span><b>{{ percent(report.total.drawdown_pct) }}</b></div>
        </div>
        <article v-if="experiment === 'ABC'" class="panel">
          <h2>各战法表现</h2>
          <p>按实际入选交易分组，不单独重跑。样本少时胜率波动大，历史表现不代表未来。</p>
          <el-table :data="groups">
            <el-table-column prop="name" label="战法" min-width="146" />
            <el-table-column prop="count" label="笔数" width="80" />
            <el-table-column v-for="(name, key) in metrics" :key="key" :label="name" min-width="126">
              <template #default="{ row }"><span :class="key === 'mean_pct' ? tone(row[key]) : ''">{{ percent(row[key]) }}</span></template>
            </el-table-column>
          </el-table>
        </article>
        <article class="panel">
          <h2>交易明细</h2>
          <el-table :data="report.trades" max-height="420" empty-text="区间内无已结束交易">
            <el-table-column type="expand"><template #default="{ row }"><p>{{ stamp(row.formed_at) }} · {{ row.reason }} · 止损 {{ price(row.stop) }} · 目标 {{ price(row.target) }}</p></template></el-table-column>
            <el-table-column label="确认 / 入场" min-width="130"><template #default="{ row }">{{ shortTime(row.confirmed_at) }}</template></el-table-column>
            <el-table-column label="战法" min-width="130"><template #default="{ row }">{{ kinds[row.kind] }} · {{ direction(row) }}</template></el-table-column>
            <el-table-column label="形成时" min-width="88"><template #default="{ row }">{{ relation(row) }}</template></el-table-column>
            <el-table-column label="入场价"><template #default="{ row }">{{ price(row.entry) }}</template></el-table-column>
            <el-table-column label="结束时间" min-width="130"><template #default="{ row }">{{ shortTime(row.exit_at) }}</template></el-table-column>
            <el-table-column label="退出价"><template #default="{ row }">{{ price(row.exit_price) }}</template></el-table-column>
            <el-table-column label="原因"><template #default="{ row }">{{ status[row.status] }}</template></el-table-column>
            <el-table-column label="净收益" min-width="100"><template #default="{ row }"><span :class="tone(row.net_pct)">{{ percent(row.net_pct) }}</span></template></el-table-column>
          </el-table>
        </article>
      </template>
    </template>

    <el-drawer v-model="showRules" title="349 战法 · 量化口径" size="min(460px, 100%)">
      <div class="rules">
        <p>阈值是对课程的量化假设。全程只用已收盘 K 线，以 5 分钟代替主观的 1 分钟择时。当前观察及已结束列表仅展示近 24 小时形成的形态。</p>
        <h3>综合趋势 · 独立于形态</h3>
        <p>日线（UTC）、4H、1H、15m、5m 权重依次为 15%、30%、30%、15%、10%。每周期看收盘与三条均线的相对位置、MA20/60/99 的排列、MA20 和 MA60 三根斜率、最近两组各六根的高低点变化、MACD 的 DIF 正负。十项各记 ±1 或 0，ADX14 低于 20、20 至不足 25、达到 25 时分别乘 6、8、10。</p>
        <p>综合分绝对值不足 25 为震荡，达到 60 为强趋势。15m 与 5m 同向 MACD 柱同时缩短时标记衰竭观察，仍计入原方向，不代表已反转。</p>
        <h3>顺势与逆势</h3>
        <p>1H、4H 的收盘都低于各自 MA20，且两条 MA20 都低于三根前，记为同跌。同涨相反。以形态形成时已收盘的数据标注顺逆势，不过滤原版。背离反转筛选仅展示 B 形态。</p>
        <h3>A、B、C 共同条件</h3><p>信号 K 线振幅至少为此前 14 根平均真实波幅（ATR）的 0.35 倍。对应影线占比至少 45% 且达到实体 1.5 倍，或实体不超过 15% 且两侧影线各至少 25%。</p>
        <h3>A · 均线回踩</h3><p>5 分钟 MA99 相比 6 根前同向，前后收盘同侧，极值距均线不超过 0.5 ATR。近 12 根 5 分钟收盘反复穿越 MA99 达 3 次时排除。15 分钟收盘在 MA99 同向一侧，最近 1 小时或 4 小时收盘变化同向。</p>
        <h3>B · 背离反转</h3><p>与此前 4 至 24 根中的极值比较，价格创新低或新高，MACD（12、26、9）的 DIF 和柱体反向变化，成交量减少。目标为形态形成时的 MA99。</p>
        <h3>C · 二次回踩</h3><p>测试同一极值，未突破且距离不超过 0.65 ATR，成交量减少。B、C 均要求两次测试之间反向移动至少 1 ATR，期间未破前极值。</p>
        <h3>实验 D · 缩量回撤</h3>
        <p>D、E 仅在 1H、4H 同向时顺势观察。信号 K 线须顺势收阳或收阴，收盘位于顺势一端的 40% 内。D 要求此前三根净逆向移动，均量低于再前十二根。从趋势一侧回测同向倾斜的 5m MA20 或 MA60，极值距线不超过 0.5 ATR，收回趋势侧。目标取此前 24 根极值。</p>
        <h3>实验 E · 突破回测</h3>
        <p>前 12 根区间高度不超过 3.5 ATR，突破收盘越过边界且成交量达到区间均量 1.5 倍。随后六根内首次回测，极值距边界不超过突破时的 0.35 ATR，收盘守住突破侧。目标为边界顺势延伸一个区间高度。</p>
        <h3>确认与退出</h3><p>A、C 目标取此前 24 根最高或最低价。止损放在信号极值外 0.1 ATR。后续 3 根收盘突破信号高低点才确认，提前触及止损或目标就取消。下一根开盘越过止损或目标则跳过。持有最多 12 根，同币种按确认顺序保留首笔。</p>
        <p>净盈亏比按待确认突破价、新确认收盘价或模拟成交价计算，含双边手续费和滑点。页面不读取账户，不下单。</p>
      </div>
    </el-drawer>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { useStore } from 'vuex'
import { strategy349 } from '@/api'
import { formatDateTime } from '@/utils/datetime'
import Strategy349Trend from '@/components/Strategy349Trend.vue'
import Strategy349Chart from '@/components/Strategy349Chart.vue'

const kinds = { A: '均线回踩', B: '背离反转', C: '二次回踩', D: '缩量回撤', E: '突破回测' }
const strategyNames = { ABC: '原版 A/B/C', D: '实验 D · 缩量回撤', E: '实验 E · 突破回测' }
function relation(s) {
  if (s.alignment == null) return '数据不足'
  if (!s.alignment) return '未同向'
  return (s.side === 'long' ? 1 : -1) === s.alignment ? '顺势' : '逆势'
}
const status = { confirmed: '新确认', waiting: '待确认', tracking: '跟踪中', invalid: '已失效', missed: '提前达标',
  expired: '已过期', gap: '跳空跳过', stop: '止损', target: '止盈', timeout: '到时退出' }
const metrics = { win_pct: '净胜率', mean_pct: '每笔平均净收益', return_pct: '组内复利收益', drawdown_pct: '组内最大回撤' }
const active = ['confirmed', 'waiting', 'tracking']
const store = useStore()
const zone = computed(() => store.getters.displayTimezone)
const stamp = t => formatDateTime(t, zone.value)
const shortTime = t => formatDateTime(t, zone.value, { year: undefined })
const sources = { binance: '币安 Binance', okx: 'OKX' }
const base = s => s.replace(/(-USDT-SWAP|USDT)$/, '')
const price = p => Number(p.toPrecision(8)).toString()
const percent = v => v == null ? '—' : v.toFixed(2) + '%'
const tone = v => v > 0 ? 'positive' : v < 0 ? 'negative' : ''
const direction = row => row.side === 'long' ? '多' : '空'
const tag = row => ({ confirmed: 'success', waiting: 'warning', stop: 'danger', tracking: 'primary' }[row.status] || 'info')

const tab = ref('scan')
const showRules = ref(false)
const loading = ref(false)
const scanError = ref('')
const scan = shallowRef(null)
const scope = ref('active')
const kind = ref('all')
const alignmentFilter = ref('all')
const symbol = ref('')
const chartSymbol = ref('')
const selection = ref('')
const now = ref(Date.now())
const stale = computed(() => scan.value && now.value >= scan.value.end + 300000)
const current = computed(() => stale.value ? null : scan.value)
const available = computed(() => Boolean(current.value?.markets.length))
const symbols = ref([])
const rows = computed(() => (current.value?.markets || []).flatMap(m => m.signals.map(s => ({
  ...s, close: m.close, key: [s.symbol, s.formed_at, s.side, s.kind].join('/')
}))))
const count = state => available.value ? rows.value.filter(s => s.status === state).length : '—'
const filtered = computed(() => rows.value.filter(s => {
  const filter = alignmentFilter.value
  if (filter === 'B' ? s.kind !== 'B' : filter !== 'all' && relation(s) !== filter) return false
  if ((kind.value !== 'all' && s.kind !== kind.value) || (symbol.value && s.symbol !== symbol.value)) return false
  if (scope.value === 'ended') return !active.includes(s.status)
  return scope.value === 'active' ? active.includes(s.status) : s.status === scope.value
}).sort((a, b) => active.indexOf(a.status) - active.indexOf(b.status) || b.formed_at - a.formed_at))
const selected = computed(() => filtered.value.find(r => r.key === selection.value) || filtered.value[0])
const market = computed(() => {
  const list = current.value?.markets || []
  return list.find(m => m.symbol === (selected.value?.symbol || chartSymbol.value)) || list[0]
})
watch(symbol, value => { chartSymbol.value = value })
function focusMarket(s) {
  symbol.value = s
  chartSymbol.value = s
  selection.value = ''
}
watch(alignmentFilter, value => { if (value === 'B') kind.value = 'all' })
watch(kind, value => { if (value !== 'all' && alignmentFilter.value === 'B') alignmentFilter.value = 'all' })
function select(row) { selection.value = row.key }

const testing = ref(false)
const testSymbol = ref('')
const days = ref(7)
const result = shallowRef(null)
const sourceLabel = computed(() => sources[scan.value?.source] || (loading.value ? '正在获取行情源' : '行情源不可用'))
const testError = ref('')
const groups = computed(() => Object.entries(result.value.groups).map(([code, data]) => ({ ...data, name: code + ' · ' + kinds[code] })))
watch([days, testSymbol], () => { result.value = null; testError.value = '' }, { flush: 'sync' })
const experiment = ref('ABC')
const report = computed(() => experiment.value === 'ABC' ? result.value : result.value.experiments[experiment.value])
const comparison = computed(() => Object.entries(strategyNames).map(([code, name]) => ({
  name, code, ...(code === 'ABC' ? result.value : result.value.experiments[code]).total
})))
function openTest(s, code) {
  experiment.value = ['D', 'E'].includes(code) ? code : 'ABC'
  tab.value = 'test'
  testSymbol.value = s
  runTest()
}
async function runTest() {
  if (testing.value || !testSymbol.value) return
  testing.value = true
  result.value = null
  testError.value = ''
  try {
    const data = await strategy349.backtest(testSymbol.value, days.value)
    if (!data.experiments?.D || !data.experiments?.E) {
      testError.value = '当前接口尚未提供 D、E 回测，请确认后端版本'
      return
    }
    result.value = data
  } catch (e) {
    testError.value = e.response?.data?.detail || '回测请求失败，请稍后重试'
  } finally {
    testing.value = false
  }
}

let timer
let lastAttempt = 0
async function refresh() {
  if (loading.value) return
  loading.value = true
  lastAttempt = Date.now()
  scanError.value = ''
  try {
    const data = await strategy349.scan()
    symbols.value = data.symbols
    if (!data.symbols.includes(testSymbol.value)) testSymbol.value = data.symbols[0]
    if (!data.symbols.includes(symbol.value)) symbol.value = ''
    if (data.updated !== scan.value?.updated || data.source !== scan.value?.source) scan.value = data
  } catch (e) {
    scan.value = null
    scanError.value = e.response?.data?.detail || '行情请求失败，请稍后刷新'
  } finally {
    now.value = Date.now()
    loading.value = false
  }
}
function tick() {
  now.value = Date.now()
  if (document.hidden || tab.value !== 'scan') return
  if (now.value - lastAttempt >= 60000 || (stale.value && now.value - lastAttempt >= 10000)) refresh()
}
watch(tab, tick)
onMounted(() => {
  refresh()
  timer = setInterval(tick, 1000)
  document.addEventListener('visibilitychange', tick)
})
onUnmounted(() => {
  clearInterval(timer)
  document.removeEventListener('visibilitychange', tick)
})
</script>

<style scoped>
.monitor { color: #183247; display: grid; gap: 16px; grid-template-columns: minmax(0, 1fr); max-width: 1600px; margin: auto; font-variant-numeric: tabular-nums; }
.toolbar,.actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.toolbar { justify-content: space-between; }
h1,h2,h3,p { margin: 0; }
h1 { font-size: 24px; }
h2 { font-size: 16px; }
small,p,.stats span,.levels span { color: #617389; font-size: 13px; line-height: 1.75; font-weight: normal; }
small { margin-left: 8px; }
.stats,.levels { display: grid; gap: 12px; grid-template-columns: repeat(4,minmax(0,1fr)); }
.panel,.stats > div { background: white; border: 1px solid #e0e6ed; border-radius: 12px; padding: 18px; min-width: 0; }
.panel > :not(:first-child) { margin-top: 12px; }
.stats b { display: block; margin-top: 8px; font-size: 25px; }
.notice { background: #e5eef9; border-radius: 8px; color: #31557b; padding: 12px 16px; font-size: 14px; }
.detail { display: grid; grid-template-columns: minmax(0,1fr) minmax(265px,28%); gap: 22px; }
.detail aside { display: flex; flex-direction: column; align-items: stretch; gap: 14px; }
.levels { grid-template-columns: repeat(2,minmax(0,1fr)); }
.levels strong { display: block; }
.positive,.long { color: #008569; }
.negative,.short { color: #c03c4d; }
.long,.short { margin-left: 6px; font-weight: bold; }
.rules h3 { font-size: 15px; margin: 20px 0 6px; }
.monitor :deep(.el-table__row) { cursor: pointer; }
@media(max-width: 1080px) {
  .stats { grid-template-columns: repeat(2,minmax(0,1fr)); }
  .detail { grid-template-columns: minmax(0,1fr); }
}
@media(max-width: 700px) {
  .panel,.stats > div { padding: 12px; }
  .stats b { font-size: 21px; }
  .actions { max-width: 100%; gap: 6px; }
  .monitor :deep(.el-radio-button--small .el-radio-button__inner) { padding: 7px; }
  .monitor :deep(.el-table) { font-size: 13px; }
}
</style>

<style>
/* 仅在 349 窄屏页把固定侧栏转为横向滚动菜单，保留其他页面布局。 */
@media(max-width: 700px) {
  .app-container:has(.strategy-349) { flex-direction: column; }
  .app-container:has(.strategy-349) > .el-aside { width: 100%; overflow-x: auto; }
  .app-container:has(.strategy-349) .app-menu { display: flex; width: max-content; }
  .app-container:has(.strategy-349) .el-menu-item { padding: 0 12px; height: 42px; }
  .app-container:has(.strategy-349) .header-title { display: none; }
  .app-container:has(.strategy-349) .header-right { width: 100%; justify-content: space-between; }
  .app-container:has(.strategy-349) .el-main { padding: 10px; }
}
</style>
