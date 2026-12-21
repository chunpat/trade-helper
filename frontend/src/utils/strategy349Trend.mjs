// 兼容尚未返回监控周期的旧版接口。
export function monitorTiming({ step_ms = 300000, wait_bars = 3, hold_bars = 12 } = {}) {
  const minutes = step_ms / 60000
  return {
    step: step_ms, minutes, waitBars: wait_bars, holdBars: hold_bars,
    waitMinutes: minutes * wait_bars, holdMinutes: minutes * hold_bars
  }
}

// 剩余根数以最近一次收盘为准，未收盘的 K 线仍计入剩余窗口。
export function signalWindow(signal, end, timing) {
  if (!signal || signal.blocked) return null
  const { step, waitBars, holdBars } = timing
  if (signal.status === 'waiting') {
    const start = signal.formed_at
    const deadline = start + waitBars * step
    if (!Number.isFinite(start) || start > end || end >= deadline) return null
    return { start, deadline, remaining: Math.ceil((deadline - end) / step) }
  }
  const start = signal.confirmed_at
  if (!Number.isFinite(start)) return null
  const deadline = start + holdBars * step
  if (signal.status === 'confirmed' && start === end) {
    return { start, deadline, checkAt: start + step }
  }
  if (signal.status === 'tracking' && start < end && end < deadline) {
    return { start, deadline, remaining: Math.ceil((deadline - end) / step) }
  }
  return null
}

// 仅用于详情解读。保留原综合分的组内相对权重，不参与形态过滤或回测。
function group(a, b, weightA, weightB) {
  const score = (a * weightA + b * weightB) / (weightA + weightB)
  const split = a * b < 0 && Math.abs(a) >= 25 && Math.abs(b) >= 25
  const direction = split || Math.abs(score) < 25 ? 0 : Math.sign(score)
  return { score: Number(score.toFixed(1)), direction, split, strong: Math.abs(score) >= 60 }
}

export function trendDetails(frames) {
  if (!['1D', '4H', '1H', '15m', '5m'].every(k => Number.isFinite(frames?.[k]?.score))) return null
  const major = group(frames['1D'].score, frames['4H'].score, 15, 30)
  const phase = group(frames['15m'].score, frames['5m'].score, 15, 10)
  major.label = major.split ? '日线与 4H 分歧' : '震荡'
  if (major.direction) {
    major.label = (major.strong ? '强' : '弱') + (major.direction > 0 ? '多头' : '空头')
  }
  phase.label = phase.split ? '短周期分歧' : '短线震荡'
  let observation = ''
  if (major.direction * phase.direction < 0) {
    const move = major.direction < 0 ? '反弹' : '回调'
    phase.label = (phase.strong ? '强势' : '弱势') + move
    observation = '等待' + move + '结束确认'
  } else if (phase.direction) {
    phase.label = (major.direction ? '顺势' : '短线') + (phase.direction > 0 ? '上涨' : '下跌')
  }
  return { major, phase, observation }
}

export function entryDetails(signals, observation) {
  const confirmed = signals.filter(s => s.status === 'confirmed')
  const waiting = signals.filter(s => s.status === 'waiting')
  const tracking = signals.filter(s => s.status === 'tracking')
  const describe = list => list.map(s => s.kind + (s.side === 'long' ? ' 多' : ' 空')).join('、')
  if (confirmed.length) return { label: '本根新确认', summary: '新确认 ' + describe(confirmed) }
  if (waiting.length) return { label: '等待 5m 收盘突破', summary: '待突破 ' + describe(waiting) }
  if (tracking.length) return { label: '模拟持仓中', summary: describe(tracking) + ' 已过入场时点' }
  return { label: observation || '暂无入场信号', summary: '本根无新确认' }
}
