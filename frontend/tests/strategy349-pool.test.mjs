import test from 'node:test'
import assert from 'node:assert/strict'
import { defaultVolume, eligibleSymbols, parseExclusions, formatVolume } from '../src/utils/strategy349Pool.mjs'

test('排除名单按完整合约归一，兼容粘贴、大小写、倍数与中文', () => {
  const { symbols, invalid } = parseExclusions(' btc，BTC/USDT、 ETH-usdt;eth\n1000PEPE 币安人生 bad! ')
  assert.deepEqual(symbols, ['BTCUSDT', 'ETHUSDT', '1000PEPEUSDT', '币安人生USDT'])
  assert.deepEqual(invalid, ['BAD!'])
})

test('预览严格过滤边界并保持成交额降序', () => {
  const quotes = { BTCUSDT: 4e8, ETHUSDT: 1e8, ALTUSDT: 5e7, NEWSUSDT: 2e8 }
  assert.deepEqual(eligibleSymbols(quotes, defaultVolume, ['BTCUSDT']), [['NEWSUSDT', 2e8]])
  assert.deepEqual(eligibleSymbols(quotes, 5e7, ['BTCUSDT']), [['NEWSUSDT', 2e8], ['ETHUSDT', 1e8]])
  assert.equal(formatVolume(defaultVolume), '1 亿 USDT')
  assert.equal(formatVolume(5e7), '5,000 万 USDT')
})
