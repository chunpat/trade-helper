export const defaultVolume = 100_000_000

export function formatVolume(value) {
  if (!Number.isFinite(value)) return '—'
  const divisor = value >= 1e8 ? 1e8 : value >= 1e4 ? 1e4 : 1
  const unit = divisor === 1e8 ? '亿' : divisor === 1e4 ? '万' : ''
  return (value / divisor).toLocaleString('zh-CN', { maximumFractionDigits: Number.isInteger(value) ? 8 : 4 }) + ' ' + unit + ' USDT'
}

export function parseExclusions(text) {
  const symbols = new Set()
  const invalid = []
  for (const token of text.normalize('NFKC').toUpperCase().split(/[\s,;、]+/).filter(Boolean)) {
    const base = token.replace(/[-_/]?USDT$/, '')
    if (!/^[\p{L}\p{N}]{1,60}$/u.test(base)) invalid.push(token)
    else symbols.add(base + 'USDT')
  }
  return { symbols: [...symbols], invalid }
}

export function eligibleSymbols(amounts, threshold, excluded) {
  const skip = new Set(excluded)
  return Object.entries(amounts).filter(([s, n]) => n > threshold && !skip.has(s))
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
}
