import assert from 'node:assert/strict'
import test from 'node:test'
import { entryDetails, monitorTiming, signalWindow, trendDetails } from '../src/utils/strategy349Trend.mjs'

function frames(day, h4, h1, m15, m5) {
  const scores = [day, h4, h1, m15, m5]
  return Object.fromEntries(['1D', '4H', '1H', '15m', '5m'].map((key, i) => [key, { score: scores[i] }]))
}

test('BTC 综合弱下跌时区分大趋势和短线反弹', () => {
  const { major, phase, observation } = trendDetails(frames(-80, -100, -20, 80, 60))
  assert.equal(major.score, -93.3)
  assert.equal(major.label, '强空头')
  assert.equal(phase.score, 72)
  assert.equal(phase.label, '强势反弹')
  assert.equal(entryDetails([], observation).label, '等待反弹结束确认')
})

test('多头回调、同向延续及强弱边界', () => {
  const pullback = trendDetails(frames(60, 60, -20, -60, -60))
  assert.equal(pullback.major.label, '强多头')
  assert.equal(pullback.phase.label, '强势回调')
  assert.equal(pullback.observation, '等待回调结束确认')
  const continuation = trendDetails(frames(-25, -25, 80, -60, -40))
  assert.equal(continuation.major.label, '弱空头')
  assert.equal(continuation.phase.label, '顺势下跌')
  assert.equal(continuation.observation, '')
})

test('数据不足、震荡及周期分歧不会推断反弹或回调', () => {
  assert.equal(trendDetails(null), null)
  assert.equal(trendDetails(frames(-80, null, 10, 60, 40)), null)
  const flat = trendDetails(frames(24, 24, 60, -60, -80))
  assert.equal(flat.major.label, '震荡')
  assert.equal(flat.observation, '')
  const split = trendDetails(frames(40, -100, 10, -80, 40))
  assert.equal(split.major.direction, 0)
  assert.equal(split.phase.label, '短周期分歧')
  assert.equal(split.observation, '')
})

test('入场优先展示新确认，再展示待突破，过滤和历史信号不产生新确认', () => {
  const signals = ['filtered', 'stop', 'expired', 'tracking'].map(status => ({ status, kind: 'A', side: 'short' }))
  const result = entryDetails(signals)
  assert.equal(result.label, '模拟持仓中')
  assert.equal(result.summary, 'A 空 已过入场时点')
  assert.equal(entryDetails(signals.slice(0, 3)).summary, '本根无新确认')
  signals.push({ status: 'waiting', kind: 'B', side: 'long' })
  assert.equal(entryDetails(signals, '等待反弹结束确认').label, '等待 5m 收盘突破')
  signals.push({ status: 'confirmed', kind: 'D', side: 'short' }, { status: 'confirmed', kind: 'C', side: 'long' })
  const confirmed = entryDetails(signals, '等待反弹结束确认')
  assert.equal(confirmed.label, '本根新确认')
  assert.equal(confirmed.summary, '新确认 D 空、C 多')
})

const timing = monitorTiming()
const start = Date.UTC(2026, 11, 17, 23, 50)
const step = 300000

test('形成后只等三根，最后一根仍可确认，跨日不重置', () => {
  const waiting = { status: 'waiting', formed_at: start }
  assert.equal(timing.waitMinutes, 15)
  assert.equal(signalWindow(waiting, start, timing).remaining, 3)
  assert.deepEqual(signalWindow(waiting, start + 2 * step, timing),
    { start, deadline: start + 3 * step, remaining: 1 })
  assert.equal(signalWindow(waiting, start + 3 * step, timing), null)
})

test('持仓从确认后的下一根开盘算起，核实成交不会延后退出时间', () => {
  const entry = start + 3 * step
  const confirmed = { status: 'confirmed', formed_at: start, confirmed_at: entry }
  const deadline = entry + 12 * step
  assert.equal(timing.holdMinutes, 60)
  assert.deepEqual(signalWindow(confirmed, entry, timing), { start: entry, checkAt: entry + step, deadline })
  assert.equal(signalWindow(confirmed, entry + step, timing), null)
  const tracking = { ...confirmed, status: 'tracking' }
  assert.deepEqual(signalWindow(tracking, entry + step, timing), { start: entry, deadline, remaining: 11 })
  assert.equal(signalWindow(tracking, deadline - step, timing).remaining, 1)
  assert.equal(signalWindow(tracking, deadline, timing), null)
  for (const status of ['gap', 'filtered', 'expired', 'stop', 'target', 'timeout']) {
    assert.equal(signalWindow({ ...tracking, status }, entry + step, timing), null)
  }
})

test('接口提供的等待和持仓参数优先于旧版默认值', () => {
  const custom = monitorTiming({ step_ms: step, wait_bars: 2, hold_bars: 6 })
  assert.equal(custom.waitMinutes, 10)
  assert.equal(custom.holdMinutes, 30)
  assert.equal(signalWindow({ status: 'tracking', confirmed_at: start }, start + step, custom).remaining, 5)
})
