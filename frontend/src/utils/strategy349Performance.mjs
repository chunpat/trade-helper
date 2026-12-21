// 同一信号的不同模式可以分别处于持仓、挂单或已平仓状态。
export function openPositions(report) {
  const delayed = new Set(report.book.delayed || [])
  return report.orders.flatMap(order => report.config.modes.flatMap(mode => {
    const leg = order[mode]
    if (leg?.status !== 'tracking') return []
    const size = leg.size ?? report.size
    const { symbol, side, target, stop } = order.signal
    return [{
      ...leg, mode, symbol, side, size, kind: order.signal.kind, entryMode: order.plans?.[mode]?.entry_mode,
      quantity: size != null && leg.entry > 0 ? size / leg.entry : null,
      stop: leg.stop ?? stop, target: leg.target ?? target,
      mark: order.mark, markAt: order.mark_at, delayed: delayed.has(symbol) || order.mark_at < report.minute
    }]
  })).sort((a, b) => b.fill - a.fill)
}

export function profitSeries(points, mode, realized, percent, capital) {
  return points.map(([time, amounts]) => {
    const value = amounts[mode]?.[realized ? 0 : 1]
    return [time, value == null ? null : percent ? 100 * value / capital : value]
  })
}
