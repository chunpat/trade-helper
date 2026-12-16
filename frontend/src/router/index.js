import { createRouter, createWebHistory } from 'vue-router'
import { getStoredAuthState } from '../api'
import store from '../store'
import { POLYMARKET_ENABLED } from '../features'

const routes = [
  {
    path: '/',
    name: 'Landing',
    component: () => import('../views/Landing.vue'),
    meta: { layout: 'blank' }
  },
  {
    path: '/pricing',
    name: 'Pricing',
    component: () => import('../views/Pricing.vue'),
    meta: { layout: 'blank' }
  },
  {
    path: '/app',
    redirect: '/dashboard'
  },
  {
    path: '/dashboard',
    name: 'Dashboard',
    component: () => import('../views/Dashboard.vue'),
    meta: { requiresAuth: true }
  },
  {
    path: '/accounts',
    name: 'Accounts',
    component: () => import('../views/Accounts.vue'),
    meta: { requiresAuth: true }
  },
  {
    path: '/positions',
    name: 'Positions',
    component: () => import('../views/Positions.vue'),
    meta: { requiresAuth: true }
  },
  {
    path: '/trade-review',
    name: 'TradeReview',
    component: () => import('../views/TradeReview.vue'),
    meta: { requiresAuth: true }
  },
  {
    path: '/login',
    name: 'Login',
    component: () => import('../views/Login.vue')
  },
  {
    path: '/risk-alerts',
    name: 'RiskAlerts',
    component: () => import('../views/RiskAlerts.vue'),
    meta: { requiresAuth: true }
  },
  {
    path: '/settings',
    name: 'Settings',
    component: () => import('../views/Settings.vue'),
    meta: { requiresAuth: true }
  },
  {
    path: '/strategy-349',
    name: 'Strategy349',
    component: () => import('../views/Strategy349.vue'),
    meta: { requiresAuth: true }
  },
  {
    path: '/market-insight',
    name: 'MarketInsight',
    component: () => import('../views/MarketInsight.vue'),
    meta: { requiresAuth: true }
  },
  {
    path: '/polymarket',
    name: 'Polymarket',
    component: () => import('../views/PolymarketWorkspace.vue'),
    meta: { requiresAuth: true }
  },
  {
    path: '/polymarket-traders',
    name: 'PolymarketTraders',
    redirect: to => ({
      name: 'Polymarket',
      query: { ...to.query, tab: 'traders' }
    })
  },
  {
    path: '/polymarket-traders/:wallet',
    name: 'PolymarketTraderDetail',
    component: () => import('../views/PolymarketTraderDetail.vue'),
    meta: { requiresAuth: true, activeMenu: '/polymarket' }
  },
  {
    path: '/polymarket-copy-strategies',
    name: 'PolymarketCopyStrategies',
    redirect: to => ({
      name: 'Polymarket',
      query: { ...to.query, tab: 'strategies' }
    })
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

// Global navigation guard for auth
router.beforeEach((to, from, next) => {
  if (!POLYMARKET_ENABLED && to.path.startsWith('/polymarket')) {
    return next({ name: 'Dashboard', replace: true })
  }
  const requiresAuth = to.matched.some(record => record.meta && record.meta.requiresAuth)
  const authState = getStoredAuthState()
  const token = store.state.token || authState.token || authState.refreshToken
  if (requiresAuth && !token) {
    return next({ name: 'Login' })
  }
  // if going to login page while already authenticated, redirect to positions
  if (to.name === 'Login' && token) {
    return next({ name: 'Positions' })
  }
  next()
})

export default router
