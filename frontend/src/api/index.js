import axios from 'axios'

const ACCESS_TOKEN_KEY = 'token'
const REFRESH_TOKEN_KEY = 'refresh_token'
const TOKEN_EXPIRES_AT_KEY = 'token_expires_at'
const AUTH_STORAGE_EVENT = 'auth-storage-changed'
const REFRESH_THRESHOLD_MS = 90 * 1000
let authSessionVersion = 0

export function getAuthSessionVersion() {
  return authSessionVersion
}


function notifyAuthChanged(detail) {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(AUTH_STORAGE_EVENT, { detail }))
  }
}


export function getStoredAuthState() {
  const tokenExpiresAt = Number(localStorage.getItem(TOKEN_EXPIRES_AT_KEY) || 0)
  return {
    token: localStorage.getItem(ACCESS_TOKEN_KEY) || null,
    refreshToken: localStorage.getItem(REFRESH_TOKEN_KEY) || null,
    tokenExpiresAt: Number.isFinite(tokenExpiresAt) && tokenExpiresAt > 0 ? tokenExpiresAt : null
  }
}


export function saveAuthTokens(authPayload) {
  const tokenExpiresAt = Date.now() + (authPayload.expires_in * 1000)
  localStorage.setItem(ACCESS_TOKEN_KEY, authPayload.access_token)
  localStorage.setItem(REFRESH_TOKEN_KEY, authPayload.refresh_token)
  localStorage.setItem(TOKEN_EXPIRES_AT_KEY, String(tokenExpiresAt))

  const authState = {
    token: authPayload.access_token,
    refreshToken: authPayload.refresh_token,
    tokenExpiresAt
  }
  notifyAuthChanged(authState)
  return authState
}


export function clearAuthStorage() {
  authSessionVersion += 1
  refreshPromise = null
  localStorage.removeItem(ACCESS_TOKEN_KEY)
  localStorage.removeItem(REFRESH_TOKEN_KEY)
  localStorage.removeItem(TOKEN_EXPIRES_AT_KEY)
  notifyAuthChanged({ token: null, refreshToken: null, tokenExpiresAt: null })
}


export function getAuthStorageEventName() {
  return AUTH_STORAGE_EVENT
}


function shouldSkipRefresh(config) {
  const requestUrl = config?.url || ''
  return Boolean(
    config?.skipAuthRefresh ||
    requestUrl.includes('/auth/token') ||
    requestUrl.includes('/auth/register') ||
    requestUrl.includes('/auth/refresh')
  )
}


function shouldRefreshBeforeRequest() {
  const { token, refreshToken, tokenExpiresAt } = getStoredAuthState()
  if (!refreshToken) {
    return false
  }
  if (!token || !tokenExpiresAt) {
    return true
  }
  return tokenExpiresAt - Date.now() <= REFRESH_THRESHOLD_MS
}

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '/api/v1',
  timeout: 10000,
  headers: {
    'Content-Type': 'application/json'
  }
})

let refreshPromise = null

function tokenSubject(token) {
  if (!token) return null
  try {
    return JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))).sub || token
  } catch (_) {
    return token
  }
}

if (typeof window !== 'undefined') {
  window.addEventListener('storage', event => {
    if (event.key !== ACCESS_TOKEN_KEY && event.key !== null) return
    authSessionVersion += 1
    refreshPromise = null
    if (event.key === null || tokenSubject(event.oldValue) !== tokenSubject(event.newValue)) {
      // 其他标签页切换用户时，连同页面自己的局部数据一起清理。
      notifyAuthChanged({ token: null, refreshToken: null, tokenExpiresAt: null })
      window.location.reload()
    } else {
      notifyAuthChanged(getStoredAuthState())
    }
  })
}


async function performTokenRefresh() {
  const sessionVersion = authSessionVersion
  const { refreshToken } = getStoredAuthState()
  if (!refreshToken) {
    throw new Error('Missing refresh token')
  }

  const data = await api.post(
    '/auth/refresh',
    { refresh_token: refreshToken },
    { skipAuthRefresh: true, skipAuthHeader: true }
  )
  if (sessionVersion !== authSessionVersion) throw new Error('登录用户已切换')
  saveAuthTokens(data)
  return data
}


export async function refreshAccessToken() {
  if (!refreshPromise) {
    const pending = performTokenRefresh().finally(() => {
      if (refreshPromise === pending) refreshPromise = null
    })
    refreshPromise = pending
  }
  return refreshPromise
}

// Request interceptor
api.interceptors.request.use(
  async config => {
    config.authSessionVersion = authSessionVersion
    if (!shouldSkipRefresh(config) && shouldRefreshBeforeRequest()) {
      try {
        await refreshAccessToken()
      } catch (error) {
        if (config.authSessionVersion === authSessionVersion) clearAuthStorage()
        throw error
      }
    }

    if (config.authSessionVersion !== authSessionVersion) throw new Error('登录用户已切换')

    const token = getStoredAuthState().token
    if (token && !config.skipAuthHeader) {
      config.headers['Authorization'] = `Bearer ${token}`
    }
    return config
  },
  error => {
    return Promise.reject(error)
  }
)

// Response interceptor
api.interceptors.response.use(
  response => {
    if (response.config.authSessionVersion !== authSessionVersion) throw new Error('登录用户已切换')
    return response.data
  },
  async error => {
    const originalRequest = error.config || {}
    if (originalRequest.authSessionVersion !== authSessionVersion) return Promise.reject(error)
    if (error.response?.status === 401 && !shouldSkipRefresh(originalRequest) && !originalRequest._retry) {
      originalRequest._retry = true
      try {
        await refreshAccessToken()
        if (originalRequest.authSessionVersion !== authSessionVersion) throw new Error('登录用户已切换')
        const token = getStoredAuthState().token
        if (token) {
          originalRequest.headers = originalRequest.headers || {}
          originalRequest.headers['Authorization'] = `Bearer ${token}`
        }
        return api(originalRequest)
      } catch (refreshError) {
        if (originalRequest.authSessionVersion !== authSessionVersion) return Promise.reject(refreshError)
        clearAuthStorage()
        if (window.location.pathname !== '/login') {
          window.location.href = '/login'
        }
        return Promise.reject(refreshError)
      }
    }

    if (error.response?.status === 401) {
      clearAuthStorage()
      if (window.location.pathname !== '/login') {
        window.location.href = '/login'
      }
    }
    return Promise.reject(error)
  }
)

export const strategy349 = {
  paper(page = 1, runId = 0, days = 1) { return api.get('/strategy-349/paper', { params: { page, run_id: runId, days } }) },
  paperUniverse() { return api.get('/strategy-349/paper/universe', { timeout: 12000 }) },
  paperRuns() { return api.get('/strategy-349/paper/runs') },
  startPaper(params) { return api.post('/strategy-349/paper/runs', params) },
  controlPaper(id, status) { return api.patch('/strategy-349/paper/runs/' + id, { status }) },
  scan(side = 'both') { return api.get('/strategy-349/scan', { params: { side }, timeout: 115000 }) },
  backtest(symbol, days, side = 'both') {
    return api.get('/strategy-349/backtest', { params: { symbol, days, side }, timeout: 55000 })
  }
}

export const riskControl = {
  // Account related
  getAccounts() {
    return api.get('/risk-control/accounts/')
  },
  createAccount(data) {
    return api.post('/risk-control/accounts/', data)
  },
  updateAccount(accountId, data) {
    return api.put(`/risk-control/accounts/${accountId}`, data)
  },
  deleteAccount(accountId) {
    return api.delete(`/risk-control/accounts/${accountId}`)
  },
  testAccountConnectivity(accountId) {
    return api.get(`/risk-control/accounts/${accountId}/connectivity`)
  },
  getRiskConfig(accountId) {
    return api.get(`/risk-control/accounts/${accountId}/risk-config`)
  },
  updateRiskConfig(accountId, data) {
    return api.put(`/risk-control/accounts/${accountId}/risk-config`, data)
  },

  // Position related
  getPositions(params) {
    return api.get('/risk-control/positions/', { params })
  },
  checkPositionRisk(params) {
    return api.post('/risk-control/check-position-risk', params)
  },
  createPosition(data) {
    return api.post('/risk-control/positions/', data)
  },
  updatePosition(positionId, data) {
    return api.patch(`/risk-control/positions/${positionId}`, data)
  },

  // Risk alerts
  getRiskAlerts(params) {
    return api.get('/risk-control/alerts/', { params })
  },
  createRiskAlert(data) {
    return api.post('/risk-control/alerts/', data)
  },
  resolveAlert(alertId, notes) {
    return api.put(`/risk-control/alerts/${alertId}/resolve`, { is_resolved: true, resolution_notes: notes })
  },

  // Dashboard data
  getAccountRiskSummary(accountId) {
    return api.get(`/risk-control/accounts/${accountId}/risk-summary`)
  },

  // Sync endpoints
  syncPositions() {
    return api.post('/risk-control/positions/sync')
  },
  syncAccountPositions(accountId) {
    return api.post(`/risk-control/accounts/${accountId}/positions/sync`)
  },
  
  // History
  getTransactionHistory(params) {
    return api.get('/risk-control/history/transactions', { params })
  },
  getTransactionReviewSummary(params) {
    return api.get('/risk-control/history/transactions/summary', { params })
  },
  getTransactionReviewTimeline(params) {
    return api.get('/risk-control/history/transactions/timeline', { params })
  },
  getCompletedTrades(params) {
    return api.get('/risk-control/history/completed-trades', { params })
  },
  getCompletedTradeReviewBundle(params) {
    return api.get('/risk-control/history/completed-trades/review', { params })
  },
  getCompletedTradeDetail(tradeId, params) {
    return api.get(`/risk-control/history/completed-trades/${encodeURIComponent(tradeId)}`, { params })
  },
  getOpenTrades(params) {
    return api.get('/risk-control/history/open-trades', { params })
  },
  getCompletedTradeSummary(params) {
    return api.get('/risk-control/history/completed-trades/summary', { params })
  },
  getCompletedTradeTimeline(params) {
    return api.get('/risk-control/history/completed-trades/timeline', { params })
  },
  getDailyTradeReview(params) {
    return api.get('/risk-control/history/daily-reviews', { params })
  },
  saveDailyTradeReview(data) {
    return api.put('/risk-control/history/daily-reviews', data)
  },
  listRecentDailyTradeReviews(params) {
    return api.get('/risk-control/history/daily-reviews/recent', { params })
  },
  startAccountHistorySync(accountId, days = 90) {
    return api.post(`/risk-control/accounts/${accountId}/sync-history/start`, null, { params: { days } })
  },
  getAccountHistorySyncStatus(accountId) {
    return api.get(`/risk-control/accounts/${accountId}/sync-history/status`)
  },
  syncAccountHistory(accountId, days = 90) {
    return api.post(`/risk-control/accounts/${accountId}/sync-history`, null, { params: { days } })
  },

  // Auth endpoints
  registerUser(data) {
    return api.post('/auth/register', data, { skipAuthRefresh: true, skipAuthHeader: true })
  },
  login(data) {
    return api.post('/auth/token', data, { skipAuthRefresh: true, skipAuthHeader: true })
  },
  refreshToken(data) {
    return api.post('/auth/refresh', data, { skipAuthRefresh: true, skipAuthHeader: true })
  },
  logout(data) {
    return api.post('/auth/logout', data, { skipAuthRefresh: true, skipAuthHeader: true })
  },
  getMe() {
    return api.get('/auth/me')
  },
  
  // Position analysis
  getPositionAnalysis(params) {
    return api.get('/risk-control/positions/analysis', { params })
  },

  // Order risk check
  checkOrderRisk(params) {
    return api.post('/risk-control/check-order-risk', params)
  }
}

export const marketInsight = {
  getBollingerRadar() {
    return api.get('/market-insight/bollinger-radar', { timeout: 60000 })
  },
  getRsiDivergence(preset = 'strict') {
    return api.get('/market-insight/rsi-divergence', { params: { preset }, timeout: 60000 })
  },
  getRsiDivergenceDetail(symbol, preset = 'strict') {
    return api.get('/market-insight/rsi-divergence/detail', { params: { symbol, preset }, timeout: 15000 })
  },
  getMomentumRadar(params) {
    return api.get('/market-insight/momentum-radar', { params, timeout: 8000 })
  },
  getMarketCapVolatility(params) {
    return api.get('/market-insight/market-cap-volatility', { params, timeout: 20000 })
  },
  getDashboard(params) {
    return api.get('/market-insight/dashboard', { params })
  },
  getAnomalies(params) {
    return api.get('/market-insight/anomalies', { params })
  },
  getAnomalyDetail(eventId) {
    return api.get(`/market-insight/anomalies/${eventId}`)
  },
  scanAnomalies(limit = 10) {
    return api.post('/market-insight/anomalies/scan', null, { params: { limit } })
  },
  getKlines(params) {
    return api.get('/market-insight/klines', { params })
  },
  getPatterns(params) {
    return api.get('/market-insight/patterns', { params })
  },
  scanPatterns(params) {
    return api.get('/market-insight/patterns/scan', { params })
  }
}

export const notificationSettings = {
  updateDingTalkEvent(event, enabled) {
    return api.patch(`/notifications/dingtalk/events/${event}`, { enabled })
  },
  getDingTalkConfig() {
    return api.get('/notifications/dingtalk')
  },
  updateDingTalkConfig(data) {
    return api.put('/notifications/dingtalk', data)
  },
  testDingTalk() {
    return api.post('/notifications/dingtalk/test')
  }
}

export const polymarket = {
  listTraders(params) {
    return api.get('/polymarket/traders', { params })
  },
  getTraderProfile(walletAddress, params) {
    return api.get(`/polymarket/traders/${walletAddress}`, { params })
  },
  getTraderActivity(walletAddress, params) {
    return api.get(`/polymarket/traders/${walletAddress}/activity`, { params })
  },
  getTraderFollowability(walletAddress) {
    return api.get(`/polymarket/traders/${walletAddress}/followability`)
  },
  getTraderCacheStatus() {
    return api.get('/polymarket/traders/cache/status')
  },
  refreshTraderCache(params) {
    return api.post('/polymarket/traders/cache/refresh', null, { params })
  },
  listCopyStrategies() {
    return api.get('/polymarket/strategies')
  },
  createCopyStrategy(data) {
    return api.post('/polymarket/strategies', data)
  },
  getCopyStrategy(strategyId) {
    return api.get(`/polymarket/strategies/${strategyId}`)
  },
  startCopyStrategy(strategyId) {
    return api.post(`/polymarket/strategies/${strategyId}/start`)
  },
  preflightCopyStrategy(strategyId, data) {
    return api.post(`/polymarket/strategies/${strategyId}/preflight`, data)
  },
  stopCopyStrategy(strategyId) {
    return api.post(`/polymarket/strategies/${strategyId}/stop`)
  },
  simulateCopyStrategy(strategyId, data) {
    return api.post(`/polymarket/strategies/${strategyId}/simulate`, data)
  },
  getCopyStrategyRuns(strategyId, params) {
    return api.get(`/polymarket/strategies/${strategyId}/runs`, { params })
  },
  getCopyRunnerStatus() {
    return api.get('/polymarket/copy-runner/status')
  }
}

export const dashboard = {
  getSummary() {
    return api.get('/dashboard/summary')
  },
  getPositionChart(timeRange) {
    return api.get('/dashboard/charts/position', { params: { time_range: timeRange } })
  },
  getEquityChart(timeRange) {
    return api.get('/dashboard/charts/equity', { params: { time_range: timeRange } })
  },
  getRiskChart() {
    return api.get('/dashboard/charts/risk')
  },
  getRecentAlerts() {
    return api.get('/dashboard/alerts')
  }
}

export default {
  riskControl,
  dashboard,
  marketInsight,
  polymarket,
  notificationSettings
}
