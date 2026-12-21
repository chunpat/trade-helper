import test from 'node:test'
import assert from 'node:assert/strict'
import { remainingTime, screeningRows, screeningSummary } from '../src/utils/strategy349Screening.mjs'

test('等待优先，缺行情不计作已过滤的形态', () => {
  const book = {
    screening: [
      { status: 'filtered', stage: '市场环境' }, { status: 'waiting' }, { status: 'accepted' },
      { status: 'filtered', stage: '趋势与区间' }, { status: 'filtered', stage: '趋势与区间' },
      { status: 'previous' }
    ], failed: ['BTCUSDT'], failure_reasons: { BTCUSDT: '行情超时' }
  }
  const rows = screeningRows(book)
  assert.equal(rows[0].status, 'waiting')
  assert.equal(rows.at(-1).reason, '行情超时')
  assert.equal(book.screening[0].status, 'filtered')
  const { counts, stages } = screeningSummary(rows)
  assert.deepEqual(counts, { all: 6, filtered: 3, waiting: 1, accepted: 1, previous: 1, failed: 1 })
  assert.deepEqual(stages, [['趋势与区间', 2], ['市场环境', 1]])
})

test('等待突破倒计时到点不推断成交或拒绝', () => {
  assert.equal(remainingTime(125000, 22000), '1 分 43 秒')
  assert.equal(remainingTime(125000, 125000), '等待收盘结果')
  assert.equal(remainingTime(125000, 126000), '等待收盘结果')
  assert.deepEqual(screeningRows({}), [])
})
