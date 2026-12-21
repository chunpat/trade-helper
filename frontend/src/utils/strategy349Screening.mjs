const order = ['waiting', 'accepted', 'filtered', 'previous', 'failed']

export function screeningRows(book) {
  const failed = (book.failed || []).map(symbol => ({
    symbol, status: 'failed', stage: '行情', reason: book.failure_reasons?.[symbol] || 'K 线缺失或请求失败，本轮未参与筛选'
  }))
  return [...(book.screening || []), ...failed].sort((a, b) =>
    order.indexOf(a.status) - order.indexOf(b.status) || (b.formed_at || 0) - (a.formed_at || 0))
}

export function screeningSummary(rows) {
  const counts = { all: 0, waiting: 0, accepted: 0, filtered: 0, previous: 0, failed: 0 }
  const stages = {}
  for (const row of rows) {
    if (row.status !== 'failed') counts.all++
    counts[row.status]++
    if (row.status === 'filtered') stages[row.stage] = (stages[row.stage] || 0) + 1
  }
  return { counts, stages: Object.entries(stages).sort((a, b) => b[1] - a[1]) }
}

export function remainingTime(expires, now) {
  const seconds = Math.ceil((expires - now) / 1000)
  if (seconds <= 0) return '等待收盘结果'
  return Math.floor(seconds / 60) + ' 分 ' + String(seconds % 60).padStart(2, '0') + ' 秒'
}
