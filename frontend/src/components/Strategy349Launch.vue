<template>
  <el-dialog v-model="opened" :title="copy ? '复制参数，新建模拟盘' : '新建模拟盘'" width="min(690px, 96vw)"
    top="5vh" :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy" append-to-body>
    <div class="launch">
      <div class="bar template">
        <span>起始配置 · {{ source }}</span>
        <div>
          <el-button v-if="lastConfig" :disabled="busy" type="primary" link @click="apply(lastConfig, '上次启动')">沿用上次</el-button>
          <el-button :disabled="busy" type="primary" link @click="apply(null, '初始参数')">恢复默认</el-button>
        </div>
      </div>
      <el-form label-position="top" :disabled="busy" @submit.prevent>
        <div class="grid">
          <el-form-item label="模拟盘名称"><el-input v-model="form.name" maxlength="48" placeholder="例如 · 短线验证 01" /></el-form-item>
          <el-form-item label="账户初始资金（USDT）">
            <el-input-number v-model="form.capital" :min="10" :max="1e9" :step="100" :precision="2" controls-position="right" />
          </el-form-item>
        </div>
        <section class="filters">
          <div class="bar">
            <b>币安 USDT 永续 · 24 小时成交额</b>
            <el-button size="small" text type="primary" :loading="previewing" @click="previewPool">
              {{ snapshot ? '刷新预览' : '预览候选' }}
            </el-button>
          </div>
          <div class="floor">
            <span>严格大于</span>
            <el-input-number v-model="form.min_quote_volume" aria-label="最低成交额 USDT" :min="0" :max="1e15"
              :step="10000000" :precision="0" controls-position="right" />
            <span>USDT</span>
            <b>{{ formatVolume(form.min_quote_volume) }}</b>
          </div>
          <div class="quick">
            <el-button v-for="(label, n) in floors" :key="n" :type="form.min_quote_volume === Number(n) ? 'primary' : 'default'"
              plain size="small" @click="form.min_quote_volume = Number(n)">{{ label }}</el-button>
          </div>
          <label for="strategy349-exclusions">排除币种 · {{ parsed.symbols.length }} 个</label>
          <el-input id="strategy349-exclusions" v-model="excludeText" placeholder="例如 BTC、ETH、1000PEPE" clearable />
          <p v-if="validation" class="invalid">{{ validation }}</p>
          <p v-else-if="!parsed.symbols.length">可粘贴币名或合约代码，用空格或逗号分隔。带倍数的合约请保留数字。</p>
          <div v-else class="tokens">
            <el-tag v-for="symbol in parsed.symbols" :key="symbol" size="small" closable @close="remove(symbol)">{{ symbol }}</el-tag>
          </div>
          <p v-if="previewError" class="invalid">{{ previewError }}</p>
          <template v-if="snapshot && !validation">
            <p>本次预览共 {{ candidates.length }} 个候选 · 点击合约可排除 · 启动后每 5 分钟重选</p>
            <div class="tokens">
              <button v-for="[symbol, value] in candidates" :key="symbol" type="button" :title="formatVolume(value)"
                @click="excludeText = [...parsed.symbols, symbol].join(', ')">{{ symbol }} ×</button>
            </div>
            <p v-if="unmatched.length">当前快照未匹配 {{ unmatched.join('、') }}，仍会保留排除设置。</p>
          </template>
        </section>
        <section class="filters">
          <b>五种战法全部启用 · 共用一个账户</b>
          <p>均线回踩、背离反转、二次回踩、缩量回撤、突破回测。每笔机会只执行一次，同币有挂单或持仓时不叠加。</p>
          <p v-if="form.entry_mode === 'auto'">自动入场时，均线回踩和缩量回撤直接挂单，背离反转和二次回踩等二次确认，突破回测用市价。</p>
        </section>
        <div class="grid">
          <el-form-item label="入场方式">
            <el-select v-model="form.entry_mode">
              <el-option v-for="(label, key) in entries" :key="key" :label="label" :value="key" />
            </el-select>
          </el-form-item>
          <el-form-item label="交易方向">
            <el-select v-model="form.side">
              <el-option v-for="(label, key) in sides" :key="key" :label="label" :value="key" />
            </el-select>
          </el-form-item>
          <el-form-item label="同时跟踪上限（个合约）">
            <el-input-number v-model="form.max_positions" :min="1" :max="50" :precision="0" controls-position="right" />
          </el-form-item>
          <el-form-item label="每单计划风险（余额 %）">
            <el-input-number v-model="form.risk_pct" :min="0.01" :max="5" :step="0.05" :precision="2" controls-position="right" />
          </el-form-item>
          <el-form-item label="每单仓位上限（余额 %）">
            <el-input-number v-model="form.size_pct" :min="0.1" :max="100" :step="1" :precision="2" controls-position="right" />
          </el-form-item>
          <el-form-item label="单笔止盈目标">
            <el-select v-model="form.target_mode" @change="changeTarget">
              <el-option v-for="(name, key) in goals" :key="key" :label="name" :value="key" />
            </el-select>
          </el-form-item>
          <el-form-item v-if="form.target_mode !== 'strategy'" :label="units[form.target_mode]">
            <el-input-number v-model="form.target" :min="0.01" :max="form.target_mode === 'usdt' ? 1e9 : 100" :step="0.1" :precision="2" controls-position="right" />
          </el-form-item>
        </div>
      </el-form>
      <div class="preview">
        <b>按初始资金估算</b>
        <p>每单计划亏损预算 {{ amount(risk) }} U · 仓位最多 {{ amount(cap) }} U</p>
        <p>{{ targetNote }}</p>
      </div>
      <p>按已结算余额、止损距离和费用计算仓位，不加杠杆。跳空可能超出预算。每次启动都会创建独立账户，原盘继续运行。</p>
      <el-alert v-if="error" type="error" :title="error" :closable="false" />
    </div>
    <template #footer>
      <el-button :disabled="busy" @click="opened = false">取消</el-button>
      <el-button type="primary" :loading="busy" :disabled="!valid" @click="launch">启动模拟盘</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref } from 'vue'
import { strategy349 } from '@/api'

import { defaultVolume, formatVolume, parseExclusions, eligibleSymbols } from '@/utils/strategy349Pool.mjs'

defineProps({ entries: Object, sides: Object, goals: Object, lastConfig: Object })
const source = ref('初始参数')
const emit = defineEmits(['started'])
const opened = ref(false)
const busy = ref(false)
const error = ref('')
const copy = ref(false)
const form = ref({})
const units = { rr: '净利润 / 计划止损金额（倍）', usdt: '每单净利润（USDT）', pct: '仓位净收益率（%）' }
const amount = n => Number.isFinite(n) ? n.toLocaleString('zh-CN', { maximumFractionDigits: 4 }) : '—'
const cap = computed(() => form.value.capital * form.value.size_pct / 100)
const risk = computed(() => form.value.capital * form.value.risk_pct / 100)
const targetNote = computed(() => {
  const { target, target_mode: mode } = form.value
  if (mode === 'rr') return '按实际计划止损金额的 ' + amount(target) + ' 倍止盈，首笔净目标最多 ' + amount(target * risk.value) + ' U'
  if (mode === 'usdt') return '每笔净目标 ' + amount(target) + ' U，按实际仓位反推止盈价。无法达到的空头目标会跳过。'
  if (mode === 'pct') return '首笔净目标最多 ' + amount(target * cap.value / 100) + ' U，按实际仓位计算。'
  return '止盈价沿用 349 原策略。修改止盈只影响退出，候选信号仍按原规则筛选。'
})
const valid = computed(() => !validation.value && Number.isSafeInteger(form.value.min_quote_volume) &&
  form.value.min_quote_volume >= 0 && form.value.name?.trim() && form.value.entry_mode &&
  ['capital', 'risk_pct', 'size_pct', 'max_positions', 'target'].every(k => Number.isFinite(form.value[k]) && form.value[k] > 0))
function changeTarget(mode) {
  form.value.target = ({ rr: 2, usdt: 10, pct: 1, strategy: 2 })[mode]
}
const floors = { 50000000: '5000 万', 100000000: '1 亿', 300000000: '3 亿', 500000000: '5 亿' }
const excludeText = ref('')
const parsed = computed(() => parseExclusions(excludeText.value))
const validation = computed(() => {
  if (parsed.value.invalid.length) return '请检查合约代码 ' + parsed.value.invalid.join('、')
  if (parsed.value.symbols.length > 1000) return '排除名单最多支持 1000 个合约'
  return ''
})
const snapshot = ref(null)
const previewError = ref('')
const previewing = ref(false)
const candidates = computed(() => eligibleSymbols(snapshot.value || {}, form.value.min_quote_volume, parsed.value.symbols))
const unmatched = computed(() => parsed.value.symbols.filter(s => !(s in (snapshot.value || {}))))
function remove(symbol) {
  excludeText.value = parsed.value.symbols.filter(s => s !== symbol).join(', ')
}
let sequence = 0
async function previewPool() {
  const request = ++sequence
  previewing.value = true
  previewError.value = ''
  try {
    const result = await strategy349.paperUniverse()
    if (request === sequence) snapshot.value = result.amounts
  } catch {
    if (request === sequence) {
      snapshot.value = null
      previewError.value = '暂时无法预览币安行情。仍可设置参数，后台只在行情可用时接收机会。'
    }
  } finally {
    if (request === sequence) previewing.value = false
  }
}
function apply(config, label) {
  const defaults = { capital: 10000, risk_pct: 0.1, size_pct: 10, max_positions: 3, target_mode: 'strategy', target: 2,
    side: 'both', entry_mode: 'auto', min_quote_volume: defaultVolume, excluded_symbols: [] }
  const values = { ...defaults, ...config }
  form.value = { ...values, name: form.value.name, modes: ['portfolio'] }
  excludeText.value = values.excluded_symbols.join(', ')
  source.value = label
  error.value = ''
}
function open(number, config) {
  copy.value = Boolean(config)
  sequence++
  snapshot.value = null
  previewing.value = false
  previewError.value = ''
  form.value = { name: config ? config.name.slice(0, 42) + ' · 副本' : '349 模拟盘 ' + number }
  apply(config, config ? '复制当前盘' : '初始参数')
  opened.value = true
}
async function launch() {
  if (!valid.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const run = await strategy349.startPaper({ ...form.value, name: form.value.name.trim(), excluded_symbols: parsed.value.symbols })
    opened.value = false
    emit('started', run.id)
  } catch (e) {
    const detail = e.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : '未能启动模拟盘，请检查参数和网络。'
  } finally {
    busy.value = false
  }
}
defineExpose({ open })
</script>

<style scoped>
.bar, .floor, .quick, .tokens { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.bar { justify-content: space-between; }
.template { margin-bottom: 10px; color: #667890; }
.filters { background: #f5f8fc; padding: 10px 14px; margin-bottom: 12px; border-radius: 8px; }
.filters label { display: block; font-weight: 600; margin: 10px 0 6px; }
.floor { margin: 6px 0; }
.floor b { color: #2367a7; }
.launch .floor :deep(.el-input-number) { width: 185px; }
.quick { margin: 8px 0; }
.quick :deep(.el-button) { margin: 0; }
.tokens { margin-top: 8px; max-height: 110px; overflow: auto; }
.tokens button { color: #225892; background: white; border: 1px solid #ccdbea; border-radius: 4px; cursor: pointer; padding: 4px; }
.invalid { color: #ba3343; }
.launch { max-height: min(77vh, calc(100vh - 180px)); overflow-y: auto; padding: 2px 6px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 215px), 1fr)); gap: 0 16px; }
.launch :deep(.el-form-item) { margin-bottom: 12px; }
.launch :deep(.el-input-number), .launch :deep(.el-select) { width: 100%; }
.launch :deep(.el-checkbox) { margin-right: 18px; }
.launch :deep(.el-checkbox-group) { display: flex; flex-wrap: wrap; }
.preview { background: #eef6ff; color: #16528d; padding: 12px; border-radius: 8px; }
p { margin: 5px 0; line-height: 1.6; color: #60768a; font-size: 13px; }
</style>
