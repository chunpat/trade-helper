<template>
  <div class="paper">
    <header>
      <div>
        <h2>我的模拟盘 <el-tag v-if="book" size="small" :type="health.type">{{ health.text }}</el-tag></h2>
        <p>币安 USDT 永续 · 5 分钟选币 · 1 分钟模拟成交 · 不连接交易账户</p>
      </div>
      <div class="buttons">
        <el-button :loading="loading" @click="refresh()">刷新记录</el-button>
        <el-button type="primary" @click="launcher.open(runs.length + 1)">新建模拟盘</el-button>
      </div>
    </header>
    <strategy349-launch ref="launcher" :entries="entries" :sides="sides" :goals="goals" :last-config="runs.find(run => run.id)?.config" @started="choose" />
    <el-alert v-if="error" type="error" :title="error" :closable="false" />
    <div v-if="!runs.length && !error && !loading" class="card empty">
      <h3>启动第一个模拟账户</h3>
      <p>每个盘自动运行全部五种战法，共用一份本金。可以用不同启动时间和参数同时运行多个盘。</p>
      <el-button type="primary" plain @click="launcher.open(1)">设置启动参数</el-button>
    </div>
    <div v-if="runs.length" class="runs" aria-label="选择模拟盘">
      <button v-for="run in runs" :key="run.id" :aria-pressed="selected === run.id" @click="choose(run.id)">
        <strong>{{ run.config.name }} <small>#{{ run.id }}</small></strong>
        <small>{{ run.status === 'running' && now - (run.minute || run.since) > 150000 ? '记账延迟' : stateNames[run.status] }} · {{ time(run.since) }} 启动</small>
        <small v-if="run.id">24h &gt; {{ formatVolume(run.config.min_quote_volume) }} · 排除 {{ run.config.excluded_symbols?.length || 0 }} 个</small>
        <template v-if="run.equity.portfolio != null">
          <small>已启用 {{ duration(run) }} · 持仓 {{ run.positions }} · 已平 {{ run.closed }}</small>
          <span><strong>{{ money(run.equity.portfolio) }} U</strong>
            <b :class="tone(run.equity.portfolio - run.config.capital)">{{ signed(100 * (run.equity.portfolio / run.config.capital - 1)) }}%</b>
          </span>
          <small>本金 {{ money(run.config.capital) }} U · 最大回撤 {{ numberPct(run.drawdown) }}</small>
        </template>
        <template v-else>
          <small>旧版独立对照 · {{ money(run.config.capital) }} U / 组</small>
          <span><b v-for="key in run.config.modes" :key="key" :class="tone(run.equity[key] - run.config.capital)">
            {{ names[key].slice(0,1) }} {{ signed(100 * (run.equity[key] / run.config.capital - 1)) }}%
          </b></span>
        </template>
      </button>
    </div>
    <template v-if="book">
      <header>
        <div>
          <h3>{{ config.name }} <el-tag size="small" :type="portfolio ? 'success' : 'info'">{{ portfolio ? '五种战法全开' : '旧版独立对照' }}</el-tag></h3>
          <p class="pool-rule"><template v-if="portfolio">{{ entries[config.entry_mode] }} · </template>24 小时成交额 &gt; {{ formatVolume(data.threshold) }} · 排除 {{ exclusions }}</p>
          <p v-if="data.id">{{ sides[config.side] }} · 每单风险 {{ config.risk_pct }}% · 单笔仓位 {{ config.size_pct == null ? '按可用余额' : '≤ ' + config.size_pct + '%' }} · 最多 {{ config.max_positions }} 个合约 · {{ targetLabel }}</p>
        </div>
        <div class="buttons">
          <el-button v-if="book.scan_at" size="small" @click="poolOpen = true">候选合约 {{ pool.length }}</el-button>
          <template v-if="data.id">
            <el-button size="small" @click="launcher.open(runs.length + 1, config)">复制为新盘</el-button>
            <el-button size="small" :disabled="loading" :loading="changing" @click="toggle">{{ paused ? '恢复接收信号' : '暂停新信号' }}</el-button>
          </template>
        </div>
      </header>
      <p v-if="data.id && !portfolio">此盘继续按旧规则独立记账。复制为新盘可启用五种战法共用本金，原盘记录保留。</p>
      <p v-if="paused">已暂停接收新信号。原有挂单和持仓继续按启动时的规则处理。</p>
      <p v-else-if="!data.id">保留旧版共享记录，存量信号继续跟踪，不再新增。</p>
      <el-alert v-if="book.scan_error || delayed || stale" type="warning" :closable="false"
        :title="[book.scan_error, delayed, stale ? '记账已延迟，请检查后台模拟盘调度及币安行情' : ''].filter(Boolean).join(' · ')" />
      <p>开始于 {{ time(book.since) }}　最近记账 {{ time(data.minute) }}　最近选币 {{ time(book.scan_at) }}
        <span v-if="book.failed.length"> · {{ book.failed.length }} 个合约数据不足，点击候选合约查看</span>
      </p>
      <div v-if="portfolio" class="capital card">
        <div v-for="item in balances" :key="item[0]">
          <small>{{ item[0] }}</small><b :class="item[2]">{{ item[1] }}</b>
        </div>
      </div>
      <strategy349-screening v-if="data.id" :key="data.id" :book="book" :kinds="kinds" :zone="zone"
        :paused="paused" :stale="Boolean(stale || error)" @pool="poolOpen = true" />
      <strategy349-performance :key="data.id" :kinds="kinds" :report="data" :names="arms" :zone="zone" :days="days"
        :stale="Boolean(stale || error)" :loading="loading" @range="refresh(page, $event)" />
      <article v-if="portfolio" class="ledger contributions">
        <header>
          <h3>战法贡献</h3>
          <small>同一账户 · 已平仓 {{ portfolio.closed }} 笔 · 胜率 {{ ratio(portfolio.wins, portfolio.closed) }} · 最大回撤 {{ numberPct(portfolio.drawdown) }}</small>
        </header>
        <el-table :data="contributions" size="small">
          <el-table-column label="战法" width="138" fixed><template #default="{ row }">{{ row.code }} · {{ kinds[row.code] }}</template></el-table-column>
          <el-table-column label="入场方式" min-width="106"><template #default="{ row }">{{ entries[row.entry_mode] }}</template></el-table-column>
          <el-table-column prop="attempts" label="信号" width="66" align="right" />
          <el-table-column label="待入场 / 持仓" min-width="104" align="right"><template #default="{ row }">{{ row.pending }} / {{ row.positions }}</template></el-table-column>
          <el-table-column label="已平 / 胜率" min-width="104" align="right"><template #default="{ row }">{{ row.closed }} / {{ ratio(row.wins, row.closed) }}</template></el-table-column>
          <el-table-column label="已实现 (U)" min-width="96" align="right"><template #default="{ row }"><span :class="tone(row.realized)">{{ signed(row.realized) }}</span></template></el-table-column>
          <el-table-column label="浮盈亏 (U)" min-width="96" align="right"><template #default="{ row }"><span :class="tone(row.floating)">{{ signed(row.floating) }}</span></template></el-table-column>
          <el-table-column label="净贡献 (U)" min-width="105" align="right"><template #default="{ row }"><b :class="tone(row.realized + row.floating)">{{ signed(row.realized + row.floating) }}</b></template></el-table-column>
        </el-table>
        <small>做多已实现 {{ signed(portfolio.sides.long.realized) }} U · 做空已实现 {{ signed(portfolio.sides.short.realized) }} U · 未成交结束 {{ portfolio.unfilled }} 笔 · 成交率 {{ ratio(portfolio.closed + portfolio.positions, portfolio.closed + portfolio.positions + portfolio.unfilled) }}</small>
      </article>
      <div v-else class="accounts">
        <article v-for="(name, key) in arms" :key="key" class="card">
          <h3>{{ name }} <small>模拟权益 / USDT</small></h3>
          <div class="balance">{{ money(book[key].equity) }}
            <span :class="tone(book[key].equity - data.capital)">{{ signed((book[key].equity / data.capital - 1) * 100) }}%</span>
          </div>
          <div class="metrics">
            <div v-for="metric in metrics(book[key])" :key="metric[0]">
              <small>{{ metric[0] }}</small><b :class="metric[2]">{{ metric[1] }}</b>
            </div>
          </div>
        </article>
      </div>
      <div class="summary">
        <span>跟踪信号 <b>{{ book.attempts }}</b> 次，因持仓或额度跳过 {{ book.skipped }} 次</span>
        <span v-if="delta != null">{{ names[config.modes[1]].slice(0,1) }} 组相对 {{ names[config.modes[0]].slice(0,1) }} 组的权益差 <b :class="tone(delta)">{{ signed(delta) }} USDT</b></span>
      </div>
      <details>
        <summary>实验规则与成本</summary>
        <p v-if="portfolio">启用时长扣除暂停新信号的时间。五种战法共用 {{ money(data.capital) }} USDT 初始本金。A、D、E 按趋势和市场广度筛选，B、C 按震荡区间筛选。先按成交额从高到低分配名额，同币有挂单或持仓不叠加。同一轮优先采用形成较早的信号，时间相同时按 A 至 E 排序。下单时预留资金，成交后按实际金额占用，浮盈不增加可用资金。</p>
        <p v-else>各模式分别以 {{ money(data.capital) }} USDT 启动，独立记账，不加杠杆。各币独立选取 A、D、E 顺势形态，固定 16 个基准合约仅判断市场方向。按 24 小时成交额从高到低分配名额，同币一次只跟踪一个信号，直到所有已选模式都结束。</p>
        <p>5 分钟突破确认后，从系统观察到信号的下一完整分钟开始。直接挂单使用突破位。二次确认先等 1 分钟线触及突破位且收回，多头收在上方、空头收在下方，再于下一分钟挂同价单。市价模式在首根可执行分钟线开盘按市价入场。挂单共用 15 分钟有效期，跌出候选池仍管理原订单。</p>
        <p>限价只触碰不算成交，开盘即吃单则拒单，同分钟触发止盈止损按止损处理。成交后持有 60 分钟，可提前减损或移至保本并延长至 120 分钟。限价入场费 0.02%，市价入场和退出各计 0.07% 手续费及滑点。浮盈已估扣平仓成本。未模拟资金费率、盘口队列或部分成交。</p>
        <p v-if="data.id">按已结算余额、止损距离及双边成本反推仓位。新盘最多使用可用余额，市价单先按确认价预留，开盘后只下调。跳空可能超出预算。入场筛选沿用原策略，止盈价按配置和实际仓位计算。</p>
        <p>成交率按已成交笔数除以已有入场结果的信号数，含拒单与撤单。胜率按已平仓净盈利笔数计算。回撤按已记账的分钟权益计算。掉线期间只补已有订单的行情。</p>
      </details>
      <article class="ledger">
        <header>
          <h3>{{ portfolio ? '交易记录' : '信号对照' }}</h3>
          <el-radio-group v-model="scope" size="small">
            <el-radio-button value="open">进行中 {{ data.orders.length }}</el-radio-button>
            <el-radio-button value="done">已结束 {{ data.total }}</el-radio-button>
          </el-radio-group>
        </header>
        <el-table :data="scope === 'open' ? data.orders : data.history" :empty-text="scope === 'open' ? '当前没有待确认、挂单或持仓' : '还没有已结束的信号'">
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="detail">
                <p>{{ row.signal.reason }} · 形成 {{ time(row.signal.formed_at) }} · 观察 {{ time(row.observed) }}</p>
                <p>生效 {{ time(row.start) }} · 挂单截止 {{ time(row.expires) }} · 初始止损 {{ price(row.signal.stop) }} · 原策略目标 {{ price(row.signal.target) }} · 最新处理价 {{ price(row.mark) }}</p>
                <p v-for="(name, key) in arms" :key="key">{{ name }} · {{ statuses[row[key].status] }} {{ row[key].reason || '' }} · 计划仓位 {{ signed(row[key].size) }} U · 计划风险 {{ signed(row[key].risk) }} U · 止盈价 {{ price(row[key].target ?? row.signal.target) }} · 净目标 {{ signed(row[key].goal) }} U · 委托 {{ time(row[key].posted) }} · 成交 {{ time(row[key].fill) }} · 入场 {{ price(row[key].entry) }} · 当前止损 {{ price(row[key].stop) }} · 结束 {{ time(row[key].released_at) }} · 退出 {{ price(row[key].exit_price) }} · 持有 {{ row[key].held || 0 }} 分钟</p>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="合约 / 形态" min-width="160">
            <template #default="{ row }"><b>{{ row.signal.symbol }}</b> · {{ row.signal.kind }} {{ portfolio ? kinds[row.signal.kind] : '' }} {{ row.signal.side === 'long' ? '多' : '空' }}</template>
          </el-table-column>
          <el-table-column v-if="portfolio" label="入场方式" width="124"><template #default="{ row }">{{ entries[row.plans.portfolio.entry_mode] }}</template></el-table-column>
          <el-table-column label="确认时间" min-width="158"><template #default="{ row }">{{ time(row.signal.confirmed_at) }}</template></el-table-column>
          <el-table-column label="当时成交额" width="126"><template #default="{ row }">{{ volume(row.volume) }}</template></el-table-column>
          <el-table-column label="突破位" width="114"><template #default="{ row }">{{ price(row.signal.trigger) }}</template></el-table-column>
          <el-table-column v-for="(name, key) in arms" :key="key" :label="name + ' / USDT'" min-width="176">
            <template #default="{ row }">{{ statuses[row[key].status] }} <b :class="tone(row[key].pnl)">{{ signed(row[key].pnl) }}</b></template>
          </el-table-column>
        </el-table>
        <el-pagination v-if="scope === 'done' && data.total > data.page_size" layout="prev, pager, next"
          :total="data.total" :page-size="data.page_size" :current-page="page" :disabled="loading" @current-change="refresh" />
      </article>
      <el-drawer v-model="poolOpen" title="币安 USDT 永续 · 24 小时成交额" size="min(480px, 100%)">
        <p>{{ time(book.scan_at) }} · 严格大于 {{ formatVolume(data.threshold) }}</p>
        <p class="pool-rule">排除 {{ exclusions }}</p>
        <el-table :data="pool" max-height="70vh">
          <el-table-column prop="symbol" label="合约" min-width="132" />
          <el-table-column label="成交额" width="126"><template #default="{ row }">{{ volume(row.amount) }}</template></el-table-column>
          <el-table-column label="扫描"><template #default="{ row }">{{ book.scan_error ? '暂停' : book.failed.includes(row.symbol) ? '缺行情' : '已检查' }}</template></el-table-column>
        </el-table>
      </el-drawer>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, shallowRef } from 'vue'
import { formatVolume } from '@/utils/strategy349Pool.mjs'
import Strategy349Screening from './Strategy349Screening.vue'
import Strategy349Performance from './Strategy349Performance.vue'
import Strategy349Launch from './Strategy349Launch.vue'
import { strategy349 } from '@/api'
import { formatDateTime } from '@/utils/datetime'

const props = defineProps({ zone: String })
const launcher = ref(null)
const runs = shallowRef([])
const selected = ref(null)
const changing = ref(false)
const entries = { auto: '按战法自动入场', direct: '直接挂单', retest: '1 分钟二次确认', market: '市价入场' }
const names = { portfolio: '账户合计', direct: 'A · 直接挂单', retest: 'B · 1 分钟二次确认', market: 'C · 市价入场' }
const kinds = { A: '均线回踩', B: '背离反转', C: '二次回踩', D: '缩量回撤', E: '突破回测' }
const sides = { both: '多空双向', long: '只做多', short: '只做空' }
const goals = { strategy: '沿用 349 目标', rr: '净盈亏比', usdt: '固定净利润', pct: '仓位净收益率' }
const stateNames = { running: '运行中', paused: '已暂停', legacy: '只读' }
const data = shallowRef(null)
const config = computed(() => data.value?.config)
const exclusions = computed(() => config.value?.excluded_symbols?.map(s => s.replace(/USDT$/, '')).join('、') || '无')
const paused = computed(() => data.value?.status === 'paused')
const targetLabel = computed(() => {
  const { target_mode: mode, target } = config.value
  const unit = { rr: ' 倍', usdt: ' U', pct: '%' }
  return mode === 'strategy' ? goals[mode] : goals[mode] + ' ' + target + unit[mode]
})
const book = computed(() => data.value?.book)
const portfolio = computed(() => book.value?.portfolio)
const contributions = computed(() => Object.keys(kinds).map(code => ({ code, ...portfolio.value.strategies[code] })))
const balances = computed(() => {
  const account = portfolio.value
  return [
    ['账户权益 (U)', money(account.equity)], ['可用资金 (U)', money(account.available)],
    ['挂单及持仓占用 (U)', money(account.reserved)], ['已实现净收益 (U)', signed(account.realized), tone(account.realized)],
    ['浮动净收益 (U)', signed(account.floating), tone(account.floating)], ['待入场 / 持仓', account.pending + ' / ' + account.positions]
  ]
})
const pool = computed(() => Object.entries(book.value?.pool || {}).map(([symbol, amount]) => ({ symbol, amount })).sort((a, b) => b.amount - a.amount))
const poolOpen = ref(false)
const scope = ref('open')
const page = ref(1)
const days = ref(1)
const loading = ref(false)
const error = ref('')
const now = ref(Date.now())
const stale = computed(() => (data.value?.status === 'running' || data.value?.orders?.length) &&
  now.value - (data.value.minute || book.value.since) > 150000)
const delayed = computed(() => book.value?.delayed?.length ? '等待补齐分钟线 · ' + book.value.delayed.join('、') : '')
const health = computed(() => {
  if (error.value || stale.value || delayed.value || book.value?.scan_error) return { type: 'warning', text: '行情或记账异常' }
  if (paused.value || data.value?.status === 'legacy') return { type: 'info', text: stateNames[data.value.status] }
  if (!book.value?.scan_at) return { type: 'info', text: '等待扫描' }
  return { type: 'success', text: '运行中' }
})
const arms = computed(() => Object.fromEntries(config.value.modes.map(key => [key, names[key]])))
const statuses = { invalid_target: '目标无效', waiting: '等二次确认', pending: '待成交', tracking: '持仓中', rejected: '拒单', cancelled: '撤销', filtered: '空间不足', unfilled: '过期', target: '止盈', stop: '止损', timeout: '到期', early: '减损', trailing: '保本退出' }
const time = t => t ? formatDateTime(t, props.zone) : '—'
const money = n => n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const numberPct = n => n == null ? '—' : n.toFixed(2) + '%'
function duration(run) {
  const minutes = Math.floor((run.running_ms || 0) / 60000)
  if (!minutes) return '不足 1 分钟'
  return (minutes >= 1440 ? Math.floor(minutes / 1440) + ' 天 ' : '') +
    (minutes >= 60 ? Math.floor(minutes % 1440 / 60) + ' 小时 ' : '') + minutes % 60 + ' 分钟'
}
const volume = formatVolume
const price = n => n == null ? '—' : Number(n.toPrecision(9))
const signed = n => n == null ? '—' : (n > 0 ? '+' : '') + money(n)
const tone = n => n > 0 ? 'gain' : n < 0 ? 'loss' : ''
const delta = computed(() => {
  const [a, b] = config.value.modes
  return config.value.modes.length === 2 ? book.value[b].equity - book.value[a].equity : null
})
const ratio = (n, d) => d ? (100 * n / d).toFixed(1) + '%' : '—'
function metrics(a) {
  const fills = a.positions + a.closed
  return [
    ['已实现净收益', signed(a.realized), tone(a.realized)], ['浮动净收益', signed(a.floating), tone(a.floating)], ['最大回撤', a.drawdown.toFixed(2) + '%'],
    ['待入场 / 持仓', a.pending + ' / ' + a.positions], ['成交率', ratio(fills, fills + a.unfilled)], ['已平仓 / 胜率', a.closed + ' / ' + ratio(a.wins, a.closed)],
    ['做多已实现', signed(a.sides.long.realized)], ['做空已实现', signed(a.sides.short.realized)], ['未成交结束', a.unfilled + ' 笔']
  ]
}
let version = 0
async function refresh(target = page.value, range = days.value) {
  const request = ++version
  loading.value = true
  try {
    const list = await strategy349.paperRuns()
    if (request !== version) return
    runs.value = list
    if (!list.some(item => item.id === selected.value)) {
      selected.value = list[0]?.id ?? null
      target = 1
    }
    const result = selected.value == null ? null : await strategy349.paper(target, selected.value, range)
    if (request !== version) return
    data.value = result
    days.value = range
    page.value = target
    error.value = ''
  } catch {
    if (request === version) error.value = '模拟盘读取失败，请稍后刷新'
  } finally {
    if (request === version) {
      now.value = Date.now()
      loading.value = false
    }
  }
}
function choose(id) {
  selected.value = id
  data.value = null
  scope.value = 'open'
  poolOpen.value = false
  refresh(1)
}
async function toggle() {
  if (changing.value || !data.value?.id) return
  changing.value = true
  try {
    await strategy349.controlPaper(data.value.id, paused.value ? 'running' : 'paused')
    await refresh()
  } catch {
    error.value = '未能更新模拟盘状态，请刷新后重试'
  } finally {
    changing.value = false
  }
}
let timer
onMounted(() => {
  refresh()
  timer = setInterval(() => { if (!document.hidden && !loading.value && !changing.value) refresh() }, 30000)
})
onUnmounted(() => clearInterval(timer))
</script>

<style scoped>
.pool-rule { overflow-wrap: anywhere; max-height: 72px; overflow: auto; }
.runs { display: flex; overflow-x: auto; gap: 10px; padding-bottom: 4px; }
.runs button { border: 1px solid #dce5ef; background: #fff; color: #183247; border-radius: 8px; padding: 12px 16px; text-align: left; cursor: pointer; flex: 0 0 auto; }
.runs button[aria-pressed="true"] { background: #f0f7ff; border-color: #409eff; }
.runs strong, .runs small { display: block; }
.runs strong small { display: inline; }
.runs span { display: flex; gap: 12px; margin-top: 6px; }
.empty { text-align: center; }
.empty p { margin: 12px 0; }
h3 { overflow-wrap: anywhere; }
.paper, .ledger { display: grid; gap: 14px; min-width: 0; grid-template-columns: minmax(0, 1fr); }
header, .summary, .buttons { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
h2, h3, p { margin: 0; }
h2 { font-size: 19px; }
h3 { font-size: 15px; }
small, p { color: #647990; font-size: 13px; font-weight: 400; line-height: 1.8; }
h3 small { float: right; }
.accounts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 365px), 1fr)); gap: 14px; }
.card, .ledger, details { background: white; border: 1px solid #dce5ef; border-radius: 10px; padding: 18px; }
.capital { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 145px), 1fr)); gap: 12px; }
.capital b { display: block; font-size: 17px; font-variant-numeric: tabular-nums; }
.contributions { overflow: hidden; }
.balance { margin: 12px 0; font-weight: 650; font-size: 26px; }
.balance span { font-size: 15px; }
.metrics { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; border-top: 1px solid #edf1f6; padding-top: 12px; }
.metrics b { display: block; font-size: 15px; }
.gain { color: #078353; }
.loss { color: #c43748; }
.summary, details { font-size: 14px; }
.summary { background: #e6f1ff; padding: 12px 16px; border-radius: 8px; }
summary { cursor: pointer; font-weight: 600; }
details p, .detail { padding: 8px 12px; }
@media (max-width: 500px) { .metrics { grid-template-columns: repeat(2, 1fr); } .card, .ledger { padding: 12px; } }
</style>
