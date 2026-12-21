import test from 'node:test'
import assert from 'node:assert/strict'
import { openPositions, profitSeries } from '../src/utils/strategy349Performance.mjs'

test('已成交的模式独立计仓，过滤同信号挂单和退出结果', () => {
  const report = {
    config: { modes: ['direct', 'retest', 'market'] }, book: { delayed: ['ETHUSDT'] }, minute: 900,
    orders: [
      { signal: { symbol: 'ETHUSDT', side: 'short', target: 90, stop: 105 }, mark: 98, mark_at: 800,
        direct: { status: 'tracking', entry: 100, size: 300, fill: 100, stop: 99, target: 85 },
        retest: { status: 'pending' }, market: { status: 'tracking', size: 200, entry: 100, fill: 200 } },
      { signal: { symbol: 'BTCUSDT' }, direct: { status: 'target' }, retest: { status: 'waiting' } }
    ]
  }
  const positions = openPositions(report)
  assert.deepEqual(positions.map(p => [p.mode, p.quantity, p.stop, p.target, p.delayed]), [
    ['market', 2, 105, 90, true], ['direct', 3, 99, 85, true]
  ])
})

test('累计净收益与收益率以初始资金为基准，缺失浮盈不补零', () => {
  const points = [[1, { market: [0, null] }], [2, { market: [6, -3] }], [3, { market: [null, null] }]]
  assert.deepEqual(profitSeries(points, 'market', true, false, 200), [[1, 0], [2, 6], [3, null]])
  assert.deepEqual(profitSeries(points, 'market', false, true, 200), [[1, null], [2, -1.5], [3, null]])
})

test('组合账户只展示一笔实际持仓及其战法、入场方式，曲线只有一个本金基准', () => {
  const report = {
    config: { modes: ['portfolio'] }, book: {}, minute: 300,
    orders: [{ signal: { symbol: 'BTCUSDT', kind: 'B', side: 'long' }, mark_at: 300, mark: 102,
      plans: { portfolio: { entry_mode: 'retest' } },
      portfolio: { status: 'tracking', entry: 100, fill: 120, size: 300 } }]
  }
  const positions = openPositions(report)
  assert.equal(positions.length, 1)
  assert.equal(positions[0].kind, 'B')
  assert.equal(positions[0].entryMode, 'retest')
  assert.deepEqual(profitSeries([[1, { portfolio: [2, 5] }]], 'portfolio', false, true, 1000), [[1, 0.5]])
})
