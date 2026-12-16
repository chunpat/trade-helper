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
      <el-table-column label="合约" width="78" fixed>
        <template #default="{ row }"><el-button link type="primary" @click.stop="choose(row)">{{ base(row.symbol) }}</el-button></template>
      </el-table-column>
      <el-table-column label="综合趋势" min-width="112">
        <template #default="{ row }"><strong :class="tone(row.trend?.direction)">{{ row.trend?.label || '数据不足' }}</strong></template>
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
    <p>点击周期分数查看依据，点击合约筛选形态。距 MA99 按下跌时的最高价、上涨时的最低价计算，超过 0.5 ATR 不满足顺势 A 的距离条件。</p>
  </article>
</template>

<script setup>
import { computed, ref } from 'vue'
import { formatDateTime } from '@/utils/datetime'
const props = defineProps({ markets: Array, zone: String })
const emit = defineEmits(['choose'])
const periods = ['1D', '4H', '1H', '15m', '5m']
const filter = ref('all')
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
.score:hover { text-decoration: underline; }
</style>
