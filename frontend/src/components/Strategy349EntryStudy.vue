<template>
  <section class="entry-study">
    <article>
      <div class="heading">
        <h2>入场条件对比</h2>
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
      </el-table>
      <p>每行独立回放，先筛选再判断持仓冲突。变化按每笔净收益之差计算，单位为百分点。候选数包含尚未确认或未通过成本检查的形态。</p>
      <p v-if="!reports.btc">{{ result.symbol.startsWith('BTC') ? 'BTC 自身不参与 BTC 联动实验。' : '同源 BTC 的高周期数据不完整，本次跳过联动实验。' }}</p>
    </article>
    <article>
      <div class="heading">
        <h2>{{ selected.label }} · {{ groupNames[group] }}</h2>
        <span class="summary">{{ selected.count }} 笔已结束交易</span>
      </div>
      <p class="rule">{{ selected.description }}</p>
      <p v-if="selected.count && selected.count < 30">本组不足 30 笔，少量交易就可能明显改变均值。</p>
      <p v-if="selected.mean_pct < 0" class="loss">本组扣费后每笔平均亏损 {{ percent(-selected.mean_pct) }}。</p>
      <el-table :data="reports[choice].trades" max-height="410" empty-text="没有已结束交易">
        <el-table-column type="expand">
          <template #default="{ row }"><p>{{ row.reason }} · 止损 {{ price(row.stop) }} · 目标 {{ price(row.target) }}</p></template>
        </el-table-column>
        <el-table-column label="形态" width="90">
          <template #default="{ row }">{{ row.kind }} · {{ row.side === 'long' ? '多' : '空' }}</template>
        </el-table-column>
        <el-table-column label="形态收盘" min-width="132"><template #default="{ row }">{{ shortTime(row.formed_at) }}</template></el-table-column>
        <el-table-column label="5m 确认" min-width="132"><template #default="{ row }">{{ shortTime(row.confirmed_at) }}</template></el-table-column>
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
import { computed, ref } from 'vue'
import { formatDateTime } from '@/utils/datetime'

const props = defineProps({ result: { type: Object, required: true }, zone: String })
const groupNames = { ABC: 'A/B/C', D: 'D 缩量回撤', E: 'E 突破回测' }
const rules = {
  control: ['5 分钟对照', '按原有 5 分钟形态生成候选，不叠加实验条件。'],
  trend: ['强趋势顺势', '形成时 15 分钟 ADX14 ≥ 25，且本币 1H、4H 均与形态同向。'],
  range: ['弱趋势环境', '形成时 15 分钟 ADX14 < 20。低 ADX 仅表示趋势较弱，不能确认价格一定在区间内。'],
  level: ['缩量测试高低点', '多头测试前 48 根 5 分钟线的最低点，空头测试最高点。距离不超过 0.5 ATR，收盘回到区间一侧，成交量低于此前 20 根均量。'],
  btc: ['BTC 同向', '按形态形成时同一交易所 BTC 的已收盘 1H 和 4H 判断，两者必须与形态方向一致。'],
  quarter: ['15 分钟主形态', '把形态、均线、波幅和成交量改用完整 15 分钟线计算，1H、4H 方向保持原周期。收盘后再等最多 3 根 5 分钟线确认。']
}
const statuses = { stop: '止损', target: '触及目标', timeout: '到时退出' }
const group = ref('ABC')
const choice = ref('trend')
const reports = computed(() => props.result.entry_study[group.value])
const rows = computed(() => {
  const base = reports.value.control.total.mean_pct
  return Object.entries(rules).filter(([key]) => reports.value[key]).map(([key, [label, description]]) => {
    const { candidates, total } = reports.value[key]
    const delta = base == null || total.mean_pct == null ? null : total.mean_pct - base
    return { key, label, description, candidates, delta, ...total }
  })
})
const selected = computed(() => rows.value.find(row => row.key === choice.value))
const select = row => { choice.value = row.key }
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
.rule { padding: 10px 14px; background: #edf5ff; color: #31557b; border-radius: 7px; }
.gain { color: #008569; }
.loss { color: #c03c4d; }
.entry-study :deep(.el-table__row) { cursor: pointer; }
</style>
