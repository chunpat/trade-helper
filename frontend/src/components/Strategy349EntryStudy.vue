<template>
  <section class="entry-study">
    <article>
      <div class="heading">
        <h2>入场与退出实验</h2>
        <el-radio-group v-model="group" size="small" aria-label="研究战法">
          <el-radio-button v-for="(label, key) in groupNames" :key="key" :value="key">{{ label }}</el-radio-button>
        </el-radio-group>
      </div>
      <p>{{ result.symbol }} · {{ stamp(result.start) }} 至 {{ stamp(result.end) }}</p>
      <el-table :data="rows" row-key="key" highlight-current-row :current-row-key="choice" @row-click="select">
        <el-table-column label="实验条件" width="150" fixed>
          <template #default="{ row }">
            <el-button link :type="choice === row.key ? 'primary' : 'default'" @click.stop="select(row)">{{ row.label }}</el-button>
          </template>
        </el-table-column>
        <el-table-column label="候选" prop="candidates" width="74" />
        <el-table-column label="完成" prop="count" width="74" />
        <el-table-column label="净胜率" min-width="92"><template #default="{ row }">{{ percent(row.win_pct, 1) }}</template></el-table-column>
        <el-table-column label="每笔毛收益" min-width="110"><template #default="{ row }">{{ percent(row.gross_pct) }}</template></el-table-column>
        <el-table-column label="每笔净收益" min-width="110">
          <template #default="{ row }"><strong :class="tone(row.mean_pct)">{{ percent(row.mean_pct) }}</strong></template>
        </el-table-column>
        <el-table-column label="较对照变化" min-width="124">
          <template #default="{ row }">
            <span v-if="row.key === 'control'">基准</span>
            <span v-else :class="tone(row.delta)">{{ deltaText(row.delta) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="最大回撤" min-width="98"><template #default="{ row }">{{ percent(row.drawdown_pct, 2) }}</template></el-table-column>
        <el-table-column label="累计净收益" min-width="108"><template #default="{ row }">{{ percent(row.return_pct, 2) }}</template></el-table-column>
        <el-table-column label="平均持有" width="94"><template #default="{ row }">{{ row.avg_minutes == null ? '—' : row.avg_minutes.toFixed(1) + ' 分' }}</template></el-table-column>
      </el-table>
      <p>每行独立回放，先筛选再判断持仓冲突。变化为相对 5 分钟对照的每笔净收益差，单位为百分点。候选含未确认或未通过入场检查的形态。不同实验的交易笔数可能相差较大。</p>
      <p v-if="!reports.btc">{{ result.symbol.startsWith('BTC') ? 'BTC 自身不参与 BTC 联动实验。' : '同源 BTC 的高周期数据不完整，本次跳过联动实验。' }}</p>
      <p v-if="!reports.selective">缺少完整的 16 合约市场数据，已跳过市场方向、趋势阶段、多空参数及挂单实验。</p>
      <p v-else-if="reports.direction_levels && !reports.directional">缺少完整的 BTC 方向数据，已跳过多空入场实验。</p>
    </article>
    <article>
      <div class="heading">
        <h2>{{ selected.label }} · {{ groupNames[group] }}</h2>
        <span class="summary">{{ selected.count }} 笔已结束交易</span>
      </div>
      <p class="rule">{{ selected.description }}</p>
      <template v-if="orders">
        <p>确认后下一根开始挂单，做多等回踩，做空等反弹。最长等待 {{ orders.wait_minutes }} 分钟，等待期间占用同组名额。价格须穿过限价，仅触价不成交。若挂出时可立即成交则拒单，未成交先到目标则撤单。</p>
        <p>入场手续费 {{ percent(orders.maker_pct, 2) }}，退出手续费 {{ percent(orders.taker_pct, 2) }} 加滑点 {{ percent(orders.slippage_pct, 2) }}。未成交不计费。成交所在 5 分钟线计入持仓，实际成交时间与排队情况未知。</p>
        <div class="order-stats">
          <span>尝试 {{ orders.attempts }} 次</span><span>拒单 {{ orders.rejected }}</span>
          <span>挂出 {{ orders.posted }}</span><strong>成交 {{ orders.filled }} · {{ percent(orders.fill_pct, 1) }}</strong>
          <span>过期 {{ orders.expired }}</span><span>撤单 {{ orders.cancelled }}</span>
          <span>仍挂单 {{ orders.pending }}</span><span>持仓中 {{ orders.tracking }}</span>
        </div>
        <p>成交率按已挂出且结束等待的订单计算。未成交按零收益计，排除仍挂单及持仓中的记录，每次尝试平均净收益 {{ percent(orders.mean_attempt_pct) }}。对应「{{ rules[orders.baseline][0] }}」开盘入场每笔净收益 {{ percent(reports[orders.baseline].total.mean_pct) }}。</p>
        <details v-if="reports[choice].unclosed.length">
          <summary>查看未成交及未平仓记录（{{ reports[choice].unclosed.length }}）</summary>
          <el-table :data="reports[choice].unclosed" max-height="260">
            <el-table-column label="方向"><template #default="{ row }">{{ row.side === 'long' ? '回踩做多' : '反弹做空' }}</template></el-table-column>
            <el-table-column label="挂单时间" min-width="132"><template #default="{ row }">{{ shortTime(row.confirmed_at) }}</template></el-table-column>
            <el-table-column label="限价"><template #default="{ row }">{{ price(row.price) }}</template></el-table-column>
            <el-table-column label="状态"><template #default="{ row }">{{ orderStatuses[row.status] }}</template></el-table-column>
            <el-table-column label="结束时间" min-width="132"><template #default="{ row }">{{ row.released_at ? shortTime(row.released_at) : '—' }}</template></el-table-column>
          </el-table>
        </details>
      </template>
      <template v-if="directionExperiment && params">
        <template v-if="choice !== 'direction_levels'">
          <p>多头等收盘突破含形态在内的近 {{ params.long.breakout_bars }} 根最高价，量比 ≥ {{ params.long.volume_ratio }}、波幅比 ≥ {{ params.long.atr_ratio }}。</p>
          <p>空头要求阴线收在振幅底部 {{ percent(100 * params.short.close_fraction, 0) }} 以内，再等收盘跌破形态低点，量比 ≥ {{ params.short.volume_ratio }}、波幅比 ≥ {{ params.short.atr_ratio }}。</p>
          <p>量比对照前 20 根均量，波幅比比较形态前相邻两组 14 根 5m 线的 ATR。</p>
        </template>
        <p v-if="choice !== 'direction_entry'">当前档位的最小止损 / 目标距离（ATR）为多头 {{ params.long.levels.join(' / ') }}，空头 {{ params.short.levels.join(' / ') }}。保留更远的结构止损。止损和目标会影响净盈亏比检查及成交笔数。</p>
        <p>与「市场同向 · 阶段」相比，每笔净收益变化 <strong :class="tone(stageDelta)">{{ deltaText(stageDelta) }}</strong>。沿用动态退出，仅供回测研究。</p>
      </template>
      <p v-if="selected.count">每笔净收益 {{ percent(selected.mean_pct) }} · 累计净收益 {{ percent(selected.return_pct, 2) }} · 最大回撤 {{ percent(selected.drawdown_pct, 2) }}</p>
      <p v-if="sensitivity" :class="{ loss: selected.mean_pct > 0 && sensitivity.mean_pct <= 0 }">
        按入场日汇总，剔除净收益合计最高的 {{ utcDate(sensitivity.day) }}（UTC，{{ sensitivity.dropped }} 笔）后，剩余 {{ sensitivity.count }} 笔平均净收益 {{ percent(sensitivity.mean_pct) }}。
      </p>
      <p v-if="orders || directionExperiment || ['managed', 'breadth', 'selective'].includes(choice)">提前减损 {{ reports[choice].early_count }} 笔 · 超过原时限 {{ selected.extended_count }} 笔 · 保本止损触发 {{ selected.trailing_count }} 笔。跳空可能导致实际亏损。</p>
      <p v-if="selected.count && selected.count < 30">本组不足 30 笔，少量交易就可能明显改变均值。</p>
      <p v-if="selected.mean_pct < 0" class="loss">本组平均毛收益 {{ percent(selected.gross_pct) }}，每笔平均成本 {{ percent(selected.cost_pct) }}，扣费后仍亏损。</p>
      <el-table :data="reports[choice].trades" max-height="410" empty-text="没有已结束交易">
        <el-table-column type="expand">
          <template #default="{ row }"><p>{{ row.reason }} · 初始止损 {{ price(row.stop) }} · 目标 {{ price(row.target) }}<template v-if="row.trailing_stop != null"> · 保本止损 {{ price(row.trailing_stop) }}</template></p></template>
        </el-table-column>
        <el-table-column label="形态" width="90">
          <template #default="{ row }">{{ row.kind }} · {{ row.side === 'long' ? '多' : '空' }}</template>
        </el-table-column>
        <el-table-column label="形态收盘" min-width="132"><template #default="{ row }">{{ shortTime(row.formed_at) }}</template></el-table-column>
        <el-table-column label="5m 确认" min-width="132"><template #default="{ row }">{{ shortTime(row.confirmed_at) }}</template></el-table-column>
        <el-table-column v-if="orders" label="成交 K 线起点" min-width="132"><template #default="{ row }">{{ shortTime(row.fill_bar) }}</template></el-table-column>
        <el-table-column v-if="orders" label="原开盘价" min-width="100"><template #default="{ row }">{{ price(row.reference_open) }}</template></el-table-column>
        <el-table-column label="模拟入场" min-width="100"><template #default="{ row }">{{ price(row.entry) }}</template></el-table-column>
        <el-table-column label="退出时间" min-width="132"><template #default="{ row }">{{ shortTime(row.exit_at) }}</template></el-table-column>
        <el-table-column label="退出价" min-width="100"><template #default="{ row }">{{ price(row.exit_price) }}</template></el-table-column>
        <el-table-column label="退出原因" min-width="104"><template #default="{ row }">{{ statuses[row.status] }}</template></el-table-column>
        <el-table-column label="净收益" min-width="100"><template #default="{ row }"><span :class="tone(row.net_pct)">{{ percent(row.net_pct) }}</span></template></el-table-column>
      </el-table>
    </article>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { formatDateTime } from '@/utils/datetime'

const props = defineProps({ result: { type: Object, required: true }, zone: String, group: String, choice: String })
const emit = defineEmits(['update:group', 'update:choice'])
const groupNames = { ABC: 'A/B/C', D: 'D 缩量回撤', E: 'E 突破回测' }
const rules = {
  control: ['5 分钟对照', '按原有 5 分钟形态生成候选，不叠加实验条件。'],
  strict: ['原版顺势过滤', '沿用监控里的“顺势 + 净盈亏比 ≥ 1”，形态形成时 1H、4H 都要与交易方向一致，使用原有止损、目标和固定退出。'],
  regime: ['按行情选形态', '15m ADX ≥ 25 时，A、D、E 须与两个周期的 MA20 方向一致。15 分钟档看 5m 和 15m，60 分钟档看 15m 和 1H，4 小时档看 1H 和 4H。ADX < 20 时仅保留 B、C，须触及前 12、24、48 根对应区间的外侧四分之一并收在区间内。'],
  atr: ['ATR 止损与目标', '使用形态前 14 根 5m 线的平均真实波幅。按 15 分钟、60 分钟、4 小时顺序，突破位到止损至少为 1.2、1.6、2.2 ATR，保留更远的结构止损。目标距突破位 3、4、6 ATR，B、C 不超过原目标。'],
  space: ['提高净空间', '沿用原止损和目标。突破位、确认收盘和模拟开盘三个价格都要满足目标净空间 ≥ 0.28%、净盈亏比 ≥ 1。'],
  combined: ['组合 · 固定退出', '同时应用按行情选形态、ATR 止损与目标、提高净空间三项规则，触及止损或目标提前退出，最晚按所选持仓上限退出。'],
  managed: ['组合 · 动态退出', '沿用组合入场。持有过半后若收盘净亏损达到初始风险的一半，则下一根开盘退出。到期前一根收盘净盈利时，下一根起止损移至扣费保本价，时限延至原来的两倍，保留目标。'],
  breadth: ['市场同向', '在动态退出组合上仅保留 A、D、E。形态形成时，16 个合约中至少 8 个的 1H 和 4H 均支持该方向，反向不超过 4 个。震荡时不入场。'],
  selective: ['市场同向 · 阶段', '在市场同向基础上，只取启动与延续。若同方向合约数较上个完整小时减少至少 2 个则跳过。形态前 14 根 5m 线的 ATR 除以形态收盘价须至少达到双边成本 0.14%。'],
  direction_entry: ['仅改多空入场', '沿用市场同向 · 阶段的止损和目标倍数。增加 BTC 的 1H、4H 同向要求，至少 9 个合约同向且数量较上一小时未减少，再按方向确认突破。'],
  direction_levels: ['仅改多空止损目标', '沿用市场同向 · 阶段的入场条件，分别调整多头和空头的止损与目标距离。'],
  directional: ['多空独立参数', '在市场同向 · 阶段上同时调整入场和止损目标。BTC 的 1H、4H 须同向，至少 9 个合约同向且数量较上一小时未减少。'],
  limit_stage: ['突破位挂单', '沿用市场同向 · 阶段的信号，在原突破价挂限价单，成交后沿用动态退出。'],
  limit_deep: ['深回撤挂单', '沿用市场同向 · 阶段的信号。多头挂在突破位下方 0.25 ATR，空头挂在突破位上方 0.25 ATR。'],
  limit_levels: ['分向止损目标挂单', '沿用仅改多空止损目标的设置，分别在原突破价挂单，成交后开始计时。'],
  limit_directional: ['多空独立参数挂单', '沿用多空独立参数。多头在近 3 根最高价等回踩，空头在形态低点等反弹。'],
  trend: ['强趋势顺势', '形成时 15 分钟 ADX14 ≥ 25，且本币 1H、4H 均与形态同向。'],
  range: ['弱趋势环境', '形成时 15 分钟 ADX14 < 20。低 ADX 仅表示趋势较弱，不能确认价格一定在区间内。'],
  level: ['缩量测试高低点', '多头测试前 48 根 5 分钟线的最低点，空头测试最高点。距离不超过 0.5 ATR，收盘回到区间一侧，成交量低于此前 20 根均量。'],
  btc: ['BTC 同向', '按形态形成时同一交易所 BTC 的已收盘 1H 和 4H 判断，两者必须与形态方向一致。'],
  quarter: ['15 分钟主形态', '把形态、均线、波幅和成交量改用完整 15 分钟线计算，1H、4H 方向保持原周期。收盘后按所选周期的确认时限等待 5 分钟线突破。']
}
const orderStatuses = { rejected: '只挂单拒绝', unfilled: '到期未成交', cancelled: '先到目标撤单', pending: '等待成交', tracking: '已成交未平仓' }
const orders = computed(() => reports.value[choice.value].orders)
const statuses = { stop: '止损', target: '触及目标', timeout: '到时退出', early: '提前减损', trailing: '保本止损' }
const group = computed({ get: () => props.group || 'ABC', set: value => emit('update:group', value) })
const reports = computed(() => props.result.entry_study[group.value])
const choice = computed(() => reports.value[props.choice] ? props.choice : 'control')
const sensitivity = computed(() => reports.value[choice.value].sensitivity)
const utcDate = value => new Date(value).toISOString().slice(0, 10)
const rows = computed(() => {
  const base = reports.value.control.total.mean_pct
  return Object.entries(rules).filter(([key]) => reports.value[key]).map(([key, [label, description]]) => {
    const { candidates, total } = reports.value[key]
    const delta = base == null || total.mean_pct == null ? null : total.mean_pct - base
    return { key, label, description, candidates, delta, ...total }
  })
})
const selected = computed(() => rows.value.find(row => row.key === choice.value))
const directionExperiment = computed(() => ['direction_entry', 'direction_levels', 'directional'].includes(choice.value))
const params = computed(() => props.result.direction_rules)
const stageDelta = computed(() => {
  const base = reports.value.selective?.total.mean_pct
  const value = selected.value.mean_pct
  return base == null || value == null ? null : value - base
})
const select = row => emit('update:choice', row.key)
const tone = value => value > 0 ? 'gain' : value < 0 ? 'loss' : ''
const percent = (value, digits = 3) => value == null ? '—' : value.toFixed(digits) + '%'
const deltaText = value => value == null ? '—' : (value > 0 ? '+' : '') + value.toFixed(3)
const price = p => Number(p.toPrecision(8)).toString()
const stamp = t => formatDateTime(t, props.zone)
const shortTime = t => formatDateTime(t, props.zone, { year: undefined })
</script>

<style scoped>
.entry-study { min-width: 0; display: grid; gap: 16px; grid-template-columns: minmax(0,1fr); }
article { background: white; border: 1px solid #e0e6ed; border-radius: 12px; padding: 16px; min-width: 0; }
.heading { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; }
h2 { font-size: 16px; margin: 0; }
p,.summary { font-size: 13px; color: #617389; line-height: 1.7; }
p { margin: 10px 0; }
.order-stats { display: flex; flex-wrap: wrap; gap: 8px 20px; font-size: 13px; padding: 12px; background: #f4f7fb; border-radius: 6px; }
details { margin-bottom: 12px; }
summary { color: #31557b; cursor: pointer; font-size: 13px; }
.rule { padding: 10px 14px; background: #edf5ff; color: #31557b; border-radius: 7px; }
.gain { color: #008569; }
.loss { color: #c03c4d; }
.entry-study :deep(.el-table__row) { cursor: pointer; }
</style>
