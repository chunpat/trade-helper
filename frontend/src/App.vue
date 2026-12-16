<template>
  <div v-if="isBlankLayout" class="blank-layout">
    <router-view></router-view>
  </div>
  <el-container v-else class="app-container">
    <el-aside width="200px">
      <el-menu
        :router="true"
        :default-active="activeMenuPath"
        class="app-menu"
        background-color="#304156"
        text-color="#fff"
      >
        <el-menu-item index="/dashboard">
          <el-icon><DataLine /></el-icon>
          <span>风控仪表盘</span>
        </el-menu-item>
        <el-menu-item index="/market-insight">
          <el-icon><TrendCharts /></el-icon>
          <span>市场洞察</span>
        </el-menu-item>
        <el-menu-item index="/strategy-349">
          <el-icon><Aim /></el-icon>
          <span>349 战法监控</span>
        </el-menu-item>
        <el-menu-item v-if="polymarketEnabled" index="/polymarket">
          <el-icon><Opportunity /></el-icon>
          <span>Polymarket</span>
        </el-menu-item>
        <el-menu-item index="/accounts">
          <el-icon><Wallet /></el-icon>
          <span>账户管理</span>
        </el-menu-item>
        <el-menu-item index="/positions">
          <el-icon><Histogram /></el-icon>
          <span>持仓监控</span>
        </el-menu-item>
        <el-menu-item index="/trade-review">
          <el-icon><Document /></el-icon>
          <span>交易复盘</span>
        </el-menu-item>
        <el-menu-item index="/risk-alerts">
          <el-icon><Warning /></el-icon>
          <span>风险预警</span>
        </el-menu-item>
        <el-menu-item index="/settings">
          <el-icon><Setting /></el-icon>
          <span>风控配置</span>
        </el-menu-item>
      </el-menu>
    </el-aside>

    <el-container>
      <el-header height="60px">
        <div class="header-title">数字货币合约交易风控系统</div>
        <div class="header-right">
          <div class="display-time-panel">
            <div class="display-time-value">{{ currentTimeText }}</div>
            <div class="display-time-label">{{ displayTimezoneLabel }}</div>
          </div>
          <div class="user-actions">
            <template v-if="$store.state.currentUser">
              <el-dropdown>
                <span class="user-info">
                  {{ $store.state.currentUser.username }} <el-icon><CaretBottom /></el-icon>
                </span>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item @click.native.prevent="$router.push({ name: 'Settings' })">个人设置</el-dropdown-item>
                    <el-dropdown-item divided @click.native.prevent="doLogout">退出登录</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </template>
            <template v-else>
              <el-button type="primary" @click="$router.push({ name: 'Login' })">登录</el-button>
            </template>
          </div>
        </div>
      </el-header>

      <el-main>
        <router-view></router-view>
      </el-main>
    </el-container>
  </el-container>
</template>

<script>
import { Aim, DataLine, Wallet, TrendCharts, Histogram, Document, Warning, Setting, CaretBottom, Opportunity } from '@element-plus/icons-vue'
import { formatCurrentDateTime, getDisplayTimezoneLabel, getDisplayTimezoneOffsetLabel } from '@/utils/datetime'
import { POLYMARKET_ENABLED } from './features'

export default {
  name: 'App',
  data() {
    return {
      polymarketEnabled: POLYMARKET_ENABLED,
      currentTimeTick: Date.now(),
      currentTimeTimer: null
    }
  },
  computed: {
    isBlankLayout() {
      return this.$route.meta && this.$route.meta.layout === 'blank'
    },
    displayTimezone() {
      return this.$store.getters.displayTimezone
    },
    displayTimezoneLabel() {
      return `${getDisplayTimezoneLabel(this.displayTimezone)} · ${getDisplayTimezoneOffsetLabel(this.displayTimezone)}`
    },
    activeMenuPath() {
      return this.$route.meta?.activeMenu || this.$route.path
    },
    currentTimeText() {
      this.currentTimeTick
      return formatCurrentDateTime(this.displayTimezone)
    }
  },
  mounted() {
    this.currentTimeTimer = window.setInterval(() => {
      this.currentTimeTick = Date.now()
    }, 1000)
  },
  beforeUnmount() {
    if (this.currentTimeTimer) {
      window.clearInterval(this.currentTimeTimer)
      this.currentTimeTimer = null
    }
  },
  methods: {
    async doLogout() {
      await this.$store.dispatch('logout')
      this.$router.push({ name: 'Login' })
    }
  },
  components: {
    Aim,
    DataLine,
    Wallet,
    TrendCharts,
    Histogram,
    Document,
    Warning,
    Setting,
    CaretBottom,
    Opportunity
  }
}
</script>

<style lang="scss">
.app-container {
  height: 100vh;
  .app-menu {
    height: 100%;
    border-right: none;
  }
  .el-header {
    background: #fff;
    border-bottom: 1px solid #ddd;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 20px;
    
    .header-title {
      font-size: 18px;
      font-weight: bold;
      color: #303133;
    }
    
    .header-right {
      display: flex;
      align-items: center;
      gap: 18px;

      .display-time-panel {
        text-align: right;
        line-height: 1.2;
      }

      .display-time-value {
        font-size: 14px;
        color: #111827;
        font-variant-numeric: tabular-nums;
      }

      .display-time-label {
        font-size: 12px;
        color: #6b7280;
      }

      .user-info {
        cursor: pointer;
        color: #606266;
        display: flex;
        align-items: center;
        
        .el-icon {
          margin-left: 5px;
        }
      }

      @media (max-width: 960px) {
        .header-right {
          .display-time-panel {
            display: none;
          }
        }
      }
    }
  }
  
  .el-aside {
    background-color: #304156;
  }
  
  .el-main {
    background-color: #f0f2f5;
    padding: 20px;
  }
}

// Global styles
body {
  margin: 0;
  padding: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
}
</style>
