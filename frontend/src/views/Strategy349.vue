<template>
  <section class="monitor strategy-349">
    <header class="toolbar">
      <div>
        <h1>349 战法监控</h1>
        <p v-if="tab === 'paper'">币安 USDT 永续 · 我的模拟盘 · 仅使用公开行情</p>
        <p v-else>{{ sourceLabel }} · USDT 永续合约 · 5 分钟收盘确认 · 仅供观察，不自动交易</p>
      </div>
      <div class="actions">
        <el-button v-if="tab !== 'paper'" text @click="showRules = true">判定规则</el-button>
        <el-radio-group v-model="tab">
          <el-radio-button value="scan">机会监控</el-radio-button>
          <el-radio-button value="paper">模拟实盘</el-radio-button>
          <el-radio-button value="test">历史回测</el-radio-button>
          <el-radio-button value="study">入场研究</el-radio-button>
        </el-radio-group>
      </div>
    </header>
    <strategy349-paper v-if="tab === 'paper'" :zone="zone" />
    <div v-if="tab !== 'paper'" class="actions">
      <strong>交易方向</strong>
      <el-radio-group v-model="side" :disabled="testing || loading" size="small" aria-label="交易方向">
        <el-radio-button v-for="(name, key) in sideNames" :key="key" :value="key">{{ name }}</el-radio-button>
      </el-radio-group>
      <p>{{ side === 'both' ? '多空共用组内持仓名额，先确认者优先。' : '仅保留所选方向的候选，再独立判断确认和持仓冲突。' }}</p>
    </div>
    <div v-if="tab !== 'paper'" class="actions">
      <strong>持仓上限</strong>
      <el-radio-group v-model="periodKey" size="small" aria-label="持仓上限">
        <el-radio-button v-for="(label, key) in periodNames" :key="key" :value="key"
          :disabled="key !== '60' && !supportsPeriod(key)">{{ label }}</el-radio-button>
      </el-radio-group>
      <p>形态有效 {{ timing.waitMinutes }} 分钟（{{ timing.waitBars }} 根） · 确认后下一根开盘模拟入场 · 固定退出最多持有 {{ timing.holdBars }} 根</p>
    </div>
    <div v-if="tab === 'scan' || tab === 'test'" class="actions">
      <el-radio-group v-model="mode" size="small" aria-label="入场过滤">
        <el-radio-button v-for="(name, key) in modes" :key="key" :value="key">{{ name }}</el-radio-button>
      </el-radio-group>
      <p>{{ modeHints[mode] }}</p>
    </div>

    <template v-if="tab === 'scan'">
      <div class="toolbar">
        <p><span v-if="current?.source === 'binance'">24 小时成交额 &gt; 1 亿 USDT · 每 5 分钟更新合约池 · </span>{{ current ? '最近收盘 ' + stamp(current.end) : '暂无有效收盘快照' }} · 每分钟检查更新</p>
        <el-button size="small" :loading="loading" @click="refresh">刷新行情</el-button>
      </div>
      <el-alert v-if="scanError || stale" type="error" :closable="false"
        :title="scanError || '已进入新的收盘周期，旧信号已隐藏，正在等待最新行情'" />
      <el-alert v-if="current?.failed.length" type="warning" :closable="false"
        :title="'以下合约行情不可用，未参与本轮判断：' + current.failed.map(base).join('、')" />
      <p v-if="current?.breadth">当前合约池方向 · {{ current.breadth.direction > 0 ? '上涨' : current.breadth.direction < 0 ? '下跌' : '' }}{{ current.breadth.phase }}
        · 1H / 4H 同涨 {{ current.breadth.up }}，同跌 {{ current.breadth.down }}，共 {{ current.breadth.total }} 个合约。入场研究和模拟盘另用固定 16 合约判断大盘方向。</p>
      <strategy349-trend v-if="available" class="panel" :markets="current.markets" :zone="zone"
        :signals="rows" :mode-name="sideNames[side] + ' · ' + modes[mode]" :timing="timing" :end="current.end" @choose="focusMarket" />
      <div class="stats">
        <div><span>已扫描合约</span><b>{{ current ? current.markets.length + ' / ' + current.symbols.length : '—' }}</b></div>
        <div><span>本根新确认</span><b class="positive">{{ count('confirmed') }}</b></div>
        <div><span>等待突破</span><b>{{ count('waiting') }}</b></div>
        <div><span>模拟跟踪中</span><b>{{ count('tracking') }}</b></div>
      </div>
      <div v-if="available && !count('confirmed')" class="notice">
        {{ modes[mode] }} · 本次收盘没有新确认信号。待确认形态仍需收盘突破，跟踪中的模拟交易已过入场时点。
      </div>
      <article class="panel">
        <div class="toolbar">
          <div class="actions">
            <h2>形态列表 <small>{{ filtered.length }}</small></h2>
            <el-button v-if="mode !== 'base' && available" size="small" text type="primary"
              @click="toggleFiltered">{{ scope === 'filtered' ? '返回当前观察' : '24h 已过滤 ' + count('filtered') + ' 个' }}</el-button>
          </div>
          <div class="actions">
            <el-select v-model="scope" aria-label="信号状态" style="width: 148px">
              <el-option v-if="mode !== 'base'" label="已过滤 · 24h" value="filtered" />
              <el-option label="当前观察" value="active" />
              <el-option label="新确认" value="confirmed" />
              <el-option label="待确认" value="waiting" />
              <el-option label="跟踪中" value="tracking" />
              <el-option label="已结束 · 24h" value="ended" />
            </el-select>
            <el-select v-model="kind" placeholder="全部战法" aria-label="筛选战法" style="width: 144px">
              <el-option label="全部战法" value="all" />
              <el-option v-for="(name, code) in kinds" :key="code" :label="code + ' · ' + name" :value="code" />
            </el-select>
            <el-select v-model="symbol" clearable filterable placeholder="全部合约" aria-label="筛选合约" style="width: 130px">
              <el-option v-for="s in symbols" :key="s" :label="base(s)" :value="s" />
            </el-select>
          </div>
        </div>
        <div class="actions">
          <el-radio-group v-model="alignmentFilter" size="small" aria-label="筛选形成时的趋势">
            <el-radio-button value="all">全部方向</el-radio-button>
            <el-radio-button v-for="name in ['顺势', '逆势', '未同向']" :key="name" :value="name">{{ name }}</el-radio-button>
            <el-radio-button value="B">背离反转 B</el-radio-button>
          </el-radio-group>
          <p>顺逆势按形态形成时的 1H、4H 判定。D、E 为独立实验，可能与原版重叠。</p>
        </div>
        <el-table :data="filtered" max-height="350" highlight-current-row @row-click="select"
          :empty-text="!available ? (loading ? '正在核对收盘行情…' : '行情不可用') : '该条件下没有形态，可切换至已结束查看历史'">
          <el-table-column label="合约 / 方向" width="130">
            <template #default="{ row }"><strong>{{ base(row.symbol) }}</strong> <span :class="row.side">{{ direction(row) }}</span></template>
          </el-table-column>
          <el-table-column label="战法" min-width="138"><template #default="{ row }">{{ row.kind }} · {{ kinds[row.kind] }}</template></el-table-column>
          <el-table-column label="形成时" width="90"><template #default="{ row }">{{ relation(row) }}</template></el-table-column>
          <el-table-column label="状态" min-width="116">
            <template #default="{ row }"><el-tag :type="tag(row)">{{ outcome(row) }}</el-tag></template>
          </el-table-column>
          <el-table-column label="形成时间" width="132"><template #default="{ row }">{{ shortTime(row.formed_at) }}</template></el-table-column>
          <el-table-column label="最新收盘" min-width="104"><template #default="{ row }">{{ price(row.close) }}</template></el-table-column>
          <el-table-column label="突破位" min-width="104"><template #default="{ row }">{{ price(row.trigger) }}</template></el-table-column>
          <el-table-column label="目标净空间" width="108">
            <template #default="{ row }"><span :class="tone(row.reward_pct)">{{ precise(row.reward_pct) }}</span></template>
          </el-table-column>
          <el-table-column label="净盈亏比" width="96"><template #default="{ row }">{{ row.net_rr.toFixed(2) }}</template></el-table-column>
          <el-table-column width="85" fixed="right"><template #default="{ row }"><el-button link type="primary" :disabled="testing" @click.stop="openTest(row.symbol, row.kind)">回测</el-button></template></el-table-column>
        </el-table>
      </article>

      <article v-if="market" class="panel detail">
        <div>
          <div class="toolbar">
            <h2>{{ base(market.symbol) }} / USDT <small>5 分钟 · MA20 / 60 / 99</small></h2>
            <el-select v-if="!selected" :model-value="market.symbol" @update:model-value="focusMarket" aria-label="查看行情" style="width: 115px">
              <el-option v-for="m in current.markets" :key="m.symbol" :label="base(m.symbol)" :value="m.symbol" />
            </el-select>
          </div>
          <strategy349-chart :market="market" :signal="selected" :zone="zone" />
        </div>
        <aside>
          <p v-if="market.trend">当前{{ market.trend.label }} · {{ market.trend.stage }} · 综合 {{ market.trend.score }} 分</p>
          <template v-if="selected">
            <h2>{{ kinds[selected.kind] }} · {{ direction(selected) }} <small>{{ outcome(selected) }}</small></h2>
            <p>形成时{{ relation(selected) }} · {{ selected.reason }}</p>
            <p v-if="selected.blocked" class="negative">{{ stages[selected.checked_stage] }} {{ price(selected.checked_price) }} · {{ reasons[selected.blocked] }}，已跳过模拟入场。</p>
            <div class="levels">
              <div><span>结构止损</span><strong>{{ price(selected.stop) }}</strong></div>
              <div><span>参考目标</span><strong>{{ price(selected.target) }}</strong></div>
              <div><span>{{ selected.entry ? '模拟成交' : '测算参考' }}</span><strong>{{ price(selected.reference) }}</strong></div>
              <div><span>目标净空间</span><strong :class="tone(selected.reward_pct)">{{ precise(selected.reward_pct) }}</strong></div>
              <div><span>止损风险</span><strong>{{ precise(selected.risk_pct) }}</strong></div>
              <div><span>保本退出价</span><strong>{{ price(selected.breakeven) }}</strong></div>
              <div><span>扣费后盈亏比</span><strong>{{ selected.net_rr.toFixed(2) }} : 1</strong></div>
            </div>
            <div v-if="selected.status === 'tracking' && selected.close_net_pct != null" class="holding">
              <div class="toolbar">
                <span>收盘净浮盈亏</span><strong :class="tone(selected.close_net_pct)">{{ precise(selected.close_net_pct) }}</strong>
              </div>
              <p>持仓后最高收盘净收益 {{ precise(selected.best_close_pct) }}，触及止损或目标提前退出。</p>
            </div>
            <strategy349-window :signal="selected" :timing="timing" :end="current.end" :zone="zone" />
            <div v-if="selected.evidence" class="holding evidence">
              <strong>形态形成时 · 仅供复核</strong>
              <p>15m ADX14 {{ selected.evidence.adx?.toFixed(2) ?? '—' }} · {{ regime }}</p>
              <p v-if="base(selected.symbol) !== 'BTC'">BTC 1H / 4H · {{ btcEvidence }}</p>
              <p>前 4 小时{{ selected.side === 'long' ? '低点' : '高点' }} {{ price(selected.evidence.level) }} · 距离 {{ selected.evidence.distance?.toFixed(2) ?? '—' }} ATR</p>
              <p>相对前 20 根均量 {{ selected.evidence.volume_ratio?.toFixed(2) ?? '—' }} 倍 · {{ selected.evidence.level_match ? '符合缩量测试' : '未满足缩量测试' }}</p>
            </div>
            <p v-if="selected.confirmed_at">确认于 {{ stamp(selected.confirmed_at) }}</p>
            <p v-if="selected.net_pct != null">模拟净收益 {{ precise(selected.net_pct) }} · 持有 {{ selected.held * timing.minutes }} 分钟 · {{ shortTime(selected.exit_at) }} 结束</p>
            <p v-else-if="!selected.blocked && selected.net_rr < 1" class="negative">目标净空间低于止损风险。</p>
          </template>
          <template v-else>
            <h2>观察行情</h2>
            <p>没有匹配的形态。可选择合约查看最近走势，或在“已结束”中复盘。</p>
          </template>
          <el-button plain type="primary" :disabled="testing" @click="openTest(market.symbol, selected?.kind)">回测 {{ base(market.symbol) }}</el-button>
        </aside>
      </article>
    </template>

    <template v-else-if="tab !== 'paper'">
      <article class="panel">
        <div class="toolbar">
          <h2>{{ tab === 'study' ? '单合约入场研究' : '单合约回测' }}</h2>
          <div class="actions">
            <el-select v-model="testSymbol" filterable :disabled="testing" aria-label="回测合约" style="width: 150px">
              <el-option v-for="s in symbols" :key="s" :label="base(s) + ' / USDT'" :value="s" />
            </el-select>
            <el-radio-group v-model="days" :disabled="testing">
              <el-radio-button :value="7">近 7 天</el-radio-button><el-radio-button :value="30">近 30 天</el-radio-button>
            </el-radio-group>
            <el-button type="primary" :disabled="!testSymbol" :loading="testing" @click="runTest">{{ testing ? '校验历史行情中' : '开始回测' }}</el-button>
          </div>
        </div>
        <p v-if="tab === 'study'">以“覆盖成本”为对照。组合实验另设净空间与盈亏比门槛，动态退出实验可延至 {{ timing.holdMinutes * 2 }} 分钟。实验不改变监控条件。</p>
        <p>按 1 倍名义敞口复利模拟，各组内同币种不叠仓。单边手续费 0.05% + 滑点 0.02%，未计资金费。仅统计已结束交易。</p>
        <p>三档用同一段 5 分钟行情独立回放，确认时限和持仓上限同时变化。同根双触按止损。历史回测的四种退出方式对比仅适用于原版 60 分钟。</p>
        <el-alert v-if="testError" :title="testError" type="error" :closable="false" />
      </article>
      <p v-if="scan?.source === 'binance'">当前成交额仅用于选择合约。单合约历史回测未按过去每一刻的成交额筛选。</p>
      <template v-if="tab === 'study'">
        <strategy349-entry-study v-if="result?.entry_study" :key="periodKey" :result="result" :zone="zone"
          v-model:group="studyGroup" v-model:choice="studyChoice" />
        <el-alert v-else-if="result" type="warning" title="当前接口尚未提供入场研究，请确认后端版本" :closable="false" />
        <p v-else-if="!testing && !testError" class="notice">选择合约和区间，点击“开始回测”比较趋势强弱、关键价位、BTC 同向和 15 分钟主形态。</p>
      </template>
      <template v-else-if="result">
        <article v-if="periodComparison.length > 1" class="panel">
          <h2>持仓周期对比 <small>{{ strategyNames[experiment] }} · {{ modes[mode] }} · 固定退出</small></h2>
          <el-table :data="periodComparison" row-key="code" highlight-current-row :current-row-key="periodKey"
            @row-click="selectPeriod">
            <el-table-column label="持仓上限" width="146" fixed>
              <template #default="{ row }"><el-button link type="primary" @click.stop="selectPeriod(row)">{{ row.name }}</el-button></template>
            </el-table-column>
            <el-table-column label="确认时限" width="92"><template #default="{ row }">{{ row.wait }} 分钟</template></el-table-column>
            <el-table-column prop="count" label="已结束" width="80" />
            <el-table-column label="平均持有" width="104"><template #default="{ row }">{{ row.avg_minutes == null ? '—' : row.avg_minutes.toFixed(1) + ' 分' }}</template></el-table-column>
            <el-table-column v-for="(name, key) in metrics" :key="key" :label="name" min-width="120">
              <template #default="{ row }">{{ key === 'mean_pct' ? precise(row[key]) : percent(row[key]) }}</template>
            </el-table-column>
          </el-table>
          <p>点击行切换监控和下方回测明细。各档独立判断入场及持仓冲突，未结束交易不计收益。</p>
        </article>
        <article class="panel">
          <h2>独立回测对比 <small>{{ modes[mode] }} · {{ exitNames[exitRule] }}</small></h2>
          <p>原版 A/B/C、实验 D、实验 E 分别模拟，可能同时持仓，收益不可直接相加。点击行查看对应明细。</p>
          <el-table :data="comparison" row-key="code" highlight-current-row :current-row-key="experiment" @row-click="row => experiment = row.code">
            <el-table-column prop="name" label="策略" min-width="155" />
            <el-table-column prop="count" label="笔数" width="80" />
            <el-table-column v-for="(name, key) in metrics" :key="key" :label="name" min-width="126">
              <template #default="{ row }"><span :class="key === 'mean_pct' ? tone(row[key]) : ''">{{ key === 'mean_pct' ? precise(row[key]) : percent(row[key]) }}</span></template>
            </el-table-column>
          </el-table>
        </article>
        <article v-if="periodKey === '60'" class="panel exit-panel">
          <h2>退出方式对比 <small>{{ strategyNames[experiment] }} · {{ modes[mode] }}</small></h2>
          <el-table :data="exitComparison" row-key="code" highlight-current-row :current-row-key="exitRule"
            @row-click="row => exitRule = row.code">
            <el-table-column label="退出方式" width="146" fixed>
              <template #default="{ row }">
                <el-button link :type="row.code === exitRule ? 'primary' : 'default'" @click.stop="exitRule = row.code">{{ row.name }}</el-button>
              </template>
            </el-table-column>
            <el-table-column prop="count" label="笔数" width="72" />
            <el-table-column label="每笔净收益" min-width="108">
              <template #default="{ row }"><strong :class="tone(row.mean_pct)">{{ precise(row.mean_pct) }}</strong></template>
            </el-table-column>
            <el-table-column label="净胜率" min-width="88"><template #default="{ row }">{{ percent(row.win_pct) }}</template></el-table-column>
            <el-table-column label="平均盈利" min-width="96"><template #default="{ row }">{{ precise(row.avg_win_pct) }}</template></el-table-column>
            <el-table-column label="平均亏损" min-width="96"><template #default="{ row }">{{ precise(row.avg_loss_pct) }}</template></el-table-column>
            <el-table-column label="平均持有" min-width="100"><template #default="{ row }">{{ row.avg_minutes == null ? '—' : row.avg_minutes.toFixed(1) + ' 分' }}</template></el-table-column>
            <el-table-column label="最大回撤" min-width="96"><template #default="{ row }">{{ percent(row.drawdown_pct) }}</template></el-table-column>
            <el-table-column label="同笔净差" min-width="116">
              <template #default="{ row }">
                <span v-if="row.code === 'fixed'">基准</span>
                <span v-else-if="row.paired" :class="tone(row.delta)">{{ signedDelta(row.delta) }}</span>
                <span v-else>—</span>
              </template>
            </el-table-column>
          </el-table>
          <div class="notice">
            <strong>{{ exitNames[exitRule] }}</strong> · {{ exitHints[exitRule] }}
            <p v-if="exitRule !== 'fixed'">实际超过 60 分钟 {{ report.total.extended_count }} 笔，移动止损退出 {{ report.total.trailing_count }} 笔。与原版有 {{ currentExit.paired }} 笔相同入场且均已结束。</p>
          </div>
          <p>点击退出方式联动下方明细。各方案独立处理持仓冲突，交易笔数可能不同。同笔净差仅比较两边完全相同入场的每笔净收益，单位为百分点。</p>
        </article>
        <article class="panel">
          <h2>{{ strategyNames[experiment] }} <small>{{ exitNames[exitRule] }} · 入场过滤对比</small></h2>
          <div class="modes">
            <button v-for="item in modeComparison" :key="item.key" :aria-pressed="item.key === mode"
              class="mode-card" @click="mode = item.key">
              <span>{{ modes[item.key] }} · {{ item.total.count }} 笔</span>
              <strong :class="tone(item.total.mean_pct)">{{ precise(item.total.mean_pct) }} <small>每笔净收益</small></strong>
              <span>平均毛收益 {{ precise(item.total.gross_pct) }} · 成本 {{ precise(item.total.cost_pct) }}</span>
              <span v-if="exitRule === 'runner'">移动止损退出 {{ item.total.trailing_count }} 笔 · 超过 60 分钟 {{ item.total.extended_count }} 笔</span>
              <span v-else>触及目标 {{ item.total.target_count }} 笔，扣费后未盈利 {{ item.total.target_nonpositive }} 笔</span>
            </button>
          </div>
          <p v-if="mode !== 'base'">{{ rejectionText }}。按候选首次未通过的原因计数，含尚未确认的形态。各档独立判断持仓冲突。</p>
          <p v-if="report.total.count > 0 && report.total.count < 30">本档仅 {{ report.total.count }} 笔，少量交易就可能明显改变均值和胜率。</p>
          <p v-if="report.total.mean_pct < 0" class="negative">本档平均净收益为负。降低交易频率可以减少成本，不能保证盈利。</p>
        </article>
        <p>{{ sources[result.source] }} · {{ result.symbol }} · {{ stamp(result.start) }} 至 {{ stamp(result.end) }} · {{ report.pending }} 个待确认或未结束形态不计入收益</p>
        <div class="stats">
          <div><span>已结束交易</span><b>{{ report.total.count }}</b></div>
          <div><span>净胜率</span><b>{{ percent(report.total.win_pct) }}</b></div>
          <div><span>累计净收益</span><b :class="tone(report.total.return_pct)">{{ percent(report.total.return_pct) }}</b></div>
          <div><span>平仓权益最大回撤</span><b>{{ percent(report.total.drawdown_pct) }}</b></div>
        </div>
        <article v-if="experiment === 'ABC'" class="panel">
          <h2>各战法表现</h2>
          <p>按实际入选交易分组，不单独重跑。样本少时胜率波动大，历史表现不代表未来。</p>
          <el-table :data="groups">
            <el-table-column prop="name" label="战法" min-width="146" />
            <el-table-column prop="count" label="笔数" width="80" />
            <el-table-column v-for="(name, key) in metrics" :key="key" :label="name" min-width="126">
              <template #default="{ row }"><span :class="key === 'mean_pct' ? tone(row[key]) : ''">{{ key === 'mean_pct' ? precise(row[key]) : percent(row[key]) }}</span></template>
            </el-table-column>
          </el-table>
        </article>
        <article class="panel">
          <h2>交易明细 <small>{{ strategyNames[experiment] }} · {{ modes[mode] }} · {{ exitNames[exitRule] }}</small></h2>
          <el-table :data="report.trades" max-height="420" empty-text="区间内无已结束交易">
            <el-table-column type="expand"><template #default="{ row }"><p>{{ stamp(row.formed_at) }} · {{ row.reason }} · 初始止损 {{ price(row.stop) }}<span v-if="row.trailing_stop != null"> · 最后移动止损 {{ price(row.trailing_stop) }}</span> · {{ exitRule === 'runner' ? '入场参考目标' : '目标' }} {{ price(row.target) }} · 毛收益 {{ precise(row.gross_pct) }} · 成本 {{ precise(row.cost_pct) }}</p></template></el-table-column>
            <el-table-column label="确认 / 入场" min-width="130"><template #default="{ row }">{{ shortTime(row.confirmed_at) }}</template></el-table-column>
            <el-table-column label="战法" min-width="130"><template #default="{ row }">{{ kinds[row.kind] }} · {{ direction(row) }}</template></el-table-column>
            <el-table-column label="形成时" min-width="88"><template #default="{ row }">{{ relation(row) }}</template></el-table-column>
            <el-table-column label="入场价"><template #default="{ row }">{{ price(row.entry) }}</template></el-table-column>
            <el-table-column label="结束时间" min-width="130"><template #default="{ row }">{{ shortTime(row.exit_at) }}</template></el-table-column>
            <el-table-column label="持有时间" width="96"><template #default="{ row }">{{ row.held * 5 }} 分</template></el-table-column>
            <el-table-column label="退出价"><template #default="{ row }">{{ price(row.exit_price) }}</template></el-table-column>
            <el-table-column label="原因" min-width="116"><template #default="{ row }">{{ outcome(row) }}</template></el-table-column>
            <el-table-column label="净收益" min-width="100"><template #default="{ row }"><span :class="tone(row.net_pct)">{{ precise(row.net_pct) }}</span></template></el-table-column>
          </el-table>
        </article>
      </template>
    </template>

    <el-drawer v-model="showRules" title="349 战法 · 量化口径" size="min(460px, 100%)">
      <div class="rules">
        <p>阈值是对课程的量化假设。全程只用已收盘 K 线，以 5 分钟代替主观的 1 分钟择时。当前观察及已结束列表仅展示近 24 小时形成的形态。</p>
        <h3>综合趋势 · 独立于形态</h3>
        <p>日线（UTC）、4H、1H、15m、5m 权重依次为 15%、30%、30%、15%、10%。每周期看收盘与三条均线的相对位置、MA20/60/99 的排列、MA20 和 MA60 三根斜率、最近两组各六根的高低点变化、MACD 的 DIF 正负。十项各记 ±1 或 0，ADX14 低于 20、20 至不足 25、达到 25 时分别乘 6、8、10。</p>
        <p>综合分绝对值不足 25 为震荡，达到 60 为强趋势。15m 与 5m 同向 MACD 柱同时缩短时标记衰竭观察，仍计入原方向，不代表已反转。</p>
        <h3>顺势与逆势</h3>
        <p>1H、4H 的收盘都低于各自 MA20，且两条 MA20 都低于三根前，记为同跌。同涨相反。以形态形成时已收盘的数据标注顺逆势，不过滤原版。背离反转筛选仅展示 B 形态。</p>
        <h3>A、B、C 共同条件</h3><p>信号 K 线振幅至少为此前 14 根平均真实波幅（ATR）的 0.35 倍。对应影线占比至少 45% 且达到实体 1.5 倍，或实体不超过 15% 且两侧影线各至少 25%。</p>
        <h3>A · 均线回踩</h3><p>5 分钟 MA99 相比 6 根前同向，前后收盘同侧，极值距均线不超过 0.5 ATR。近 12 根 5 分钟收盘反复穿越 MA99 达 3 次时排除。15 分钟收盘在 MA99 同向一侧，最近 1 小时或 4 小时收盘变化同向。</p>
        <h3>B · 背离反转</h3><p>与此前 4 至 24 根中的极值比较，价格创新低或新高，MACD（12、26、9）的 DIF 和柱体反向变化，成交量减少。目标为形态形成时的 MA99。</p>
        <h3>C · 二次回踩</h3><p>测试同一极值，未突破且距离不超过 0.65 ATR，成交量减少。B、C 均要求两次测试之间反向移动至少 1 ATR，期间未破前极值。</p>
        <h3>实验 D · 缩量回撤</h3>
        <p>D、E 仅在 1H、4H 同向时顺势观察。信号 K 线须顺势收阳或收阴，收盘位于顺势一端的 40% 内。D 要求此前三根净逆向移动，均量低于再前十二根。从趋势一侧回测同向倾斜的 5m MA20 或 MA60，极值距线不超过 0.5 ATR，收回趋势侧。目标取此前 24 根极值。</p>
        <h3>实验 E · 突破回测</h3>
        <p>前 12 根区间高度不超过 3.5 ATR，突破收盘越过边界且成交量达到区间均量 1.5 倍。随后六根内首次回测，极值距边界不超过突破时的 0.35 ATR，收盘守住突破侧。目标为边界顺势延伸一个区间高度。</p>
        <h3>入场研究</h3>
        <p>仅做多和仅做空分别在形态确认前分流。双向保留原组内去重，两侧独立回测的收益不能相加。</p>
        <p>入场研究和模拟盘按形态形成时最近完整小时统计 16 个基准合约，至少 8 个 1H、4H 同涨且至多 4 个同跌视为上涨，下跌反之，其余为震荡。首次满足方向条件为启动，同向数量比上个小时少至少 2 个为减弱，其余为延续。</p>
        <p>仅用于比较。取形态形成时最近 150 根已收盘 15 分钟线计算 ADX14。强趋势顺势要求 ADX 至少为 25 且本币 1H、4H 同向，弱趋势要求 ADX 低于 20。BTC 联动仅用于其他合约，以同源 BTC 的 1H、4H 同向为准。</p>
        <p>缩量测试比较前 48 根 5 分钟线极值，距离不超过 0.5 ATR。做多收回前低之上，做空收回前高之下，成交量低于此前 20 根均量。15 分钟主形态只在完整 15 分钟线收盘后启动 5 分钟确认。</p>
        <h3>入场过滤</h3>
        <p>原始对照保留旧版。默认“覆盖成本”要求目标收益扣除入场和退出两端的手续费、滑点后大于零。依次检查形态突破位、确认收盘价和模拟入场开盘价，任一不满足就跳过，已过滤形态可单独复盘。</p>
        <p>“顺势 + 净盈亏比 ≥ 1”还要求形成时的 1H、4H 与形态方向一致，且目标净空间至少等于含成本的止损风险。各档独立模拟，过滤不占用持仓。触及目标按价格判断，胜负以扣费后收益判断。</p>
        <h3>形态有效期与持仓周期</h3>
        <p>15 分钟实验档等 1 根、持有最多 3 根。原版 60 分钟等 3 根、持有最多 12 根。4 小时实验档等 6 根、持有最多 48 根。均按 5 分钟线计时。各档趋势评分、形态、止损和目标规则相同。</p>
        <p>A、C 目标取此前 24 根最高或最低价。止损放在信号极值外 0.1 ATR。有效期内收盘突破才确认，最后一根也可确认。先触及止损或目标则取消。仅下一根开盘模拟入场，越过止损或目标则跳过。成交当根开始计时，到期按收盘价退出，同币种组内按确认顺序保留首笔。</p>
        <h3>退出实验 · 仅限原版 60 分钟回测</h3>
        <p>延长盈利仓在持有第 11 根收盘后检查扣费浮盈，若为正，持仓上限延至 36 根，否则第 12 根按收盘退出。止损和目标仍有效。</p>
        <p>移动止损保留 12 根上限和原目标。收盘净浮盈达到初始止损风险后，止损跟随最有利的收盘价，距离为入场价与初始止损价之差。止损至少移至扣费保本价，只收紧，下一根开始生效。跳空穿过止损按不利开盘价模拟。</p>
        <p>趋势跟踪同时使用延长和移动止损，成交后取消固定目标。原目标仍参与形态确认、跳空和入场过滤。四种方式独立回放，仅统计区间内已结束的交易。</p>
        <p>净盈亏比按待确认突破价、新确认收盘价或模拟成交价计算，含双边手续费和滑点。页面不读取账户，不下单。</p>
      </div>
    </el-drawer>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { useStore } from 'vuex'
import { strategy349 } from '@/api'
import { formatDateTime } from '@/utils/datetime'
import { monitorTiming } from '@/utils/strategy349Trend.mjs'
import Strategy349EntryStudy from '@/components/Strategy349EntryStudy.vue'
import Strategy349Paper from '@/components/Strategy349Paper.vue'
import Strategy349Trend from '@/components/Strategy349Trend.vue'
import Strategy349Window from '@/components/Strategy349Window.vue'
import Strategy349Chart from '@/components/Strategy349Chart.vue'

const kinds = { A: '均线回踩', B: '背离反转', C: '二次回踩', D: '缩量回撤', E: '突破回测' }
const strategyNames = { ABC: '原版 A/B/C', D: '实验 D · 缩量回撤', E: '实验 E · 突破回测' }
function relation(s) {
  if (s.alignment == null) return '数据不足'
  if (!s.alignment) return '未同向'
  return (s.side === 'long' ? 1 : -1) === s.alignment ? '顺势' : '逆势'
}
const modes = { base: '原始对照', cost: '覆盖成本', strict: '顺势 + 净盈亏比 ≥ 1' }
const modeHints = {
  base: '保留全部原始形态，触及目标也可能净亏损。',
  cost: '目标净收益须大于零，突破位、确认收盘与模拟开盘均检查。',
  strict: '仅保留 1H、4H 同向且目标净空间不低于止损风险的形态。'
}
const reasons = { cost: '成本未覆盖', trend: '未顺势', ratio: '净盈亏比不足', missing: '趋势数据不足' }
const stages = { trigger: '突破位', close: '确认收盘价', open: '模拟开盘价' }
const mode = ref('cost')
const side = ref('both')
const studyGroup = ref('ABC')
const studyChoice = ref('selective')
const sideNames = { both: '双向', long: '仅做多', short: '仅做空' }
const periodKey = ref('60')
const periodNames = { '15': '15 分钟实验', '60': '60 分钟原版', '240': '4 小时实验' }
const exitRule = ref('fixed')
const exitNames = computed(() => ({ fixed: periodNames[periodKey.value], extend: '延长盈利仓', protect: '移动止损', runner: '趋势跟踪' }))
const exitHints = {
  fixed: '保留结构止损和固定目标，最多持有 12 根。与监控一致。',
  extend: '第 11 根收盘净浮盈为正时，最长持有 36 根。止损与目标不变。',
  protect: '收盘净浮盈达到初始止损风险后，从下一根开始收紧止损。保留原目标与 60 分钟上限。',
  runner: '取消成交后的固定止盈，使用移动止损。第 11 根收盘有净浮盈时，最长持有 36 根。'
}
const signedDelta = v => (v > 0 ? '+' : '') + v.toFixed(3)
const status = { confirmed: '新确认', waiting: '待确认', tracking: '跟踪中', invalid: '已失效', missed: '提前达标',
  expired: '已过期', gap: '跳空跳过', stop: '止损', target: '触及目标', trailing: '移动止损', timeout: '到时退出' }
const outcome = row => {
  if (row.blocked) return reasons[row.blocked]
  if (row.status === 'target' && row.net_pct <= 0) return '达标未盈利'
  return status[row.status]
}
const precise = v => v == null ? '—' : v.toFixed(3) + '%'
const metrics = { win_pct: '净胜率', mean_pct: '每笔平均净收益', return_pct: '组内复利收益', drawdown_pct: '组内最大回撤' }
const active = ['confirmed', 'waiting', 'tracking']
const store = useStore()
const zone = computed(() => store.getters.displayTimezone)
const stamp = t => formatDateTime(t, zone.value)
const shortTime = t => formatDateTime(t, zone.value, { year: undefined })
const sources = { binance: '币安 Binance', okx: 'OKX' }
const base = s => s.replace(/(-USDT-SWAP|USDT)$/, '')
const price = p => Number(p.toPrecision(8)).toString()
const percent = v => v == null ? '—' : v.toFixed(2) + '%'
const tone = v => v > 0 ? 'positive' : v < 0 ? 'negative' : ''
const direction = row => row.side === 'long' ? '多' : '空'
const tag = row => ({ confirmed: 'success', waiting: 'warning', stop: 'danger', tracking: 'primary' }[row.status] || 'info')

const tab = ref('scan')
const showRules = ref(false)
const loading = ref(false)
const scanError = ref('')
const scan = shallowRef(null)
const history = shallowRef(null)
const periodData = (data, key) => key === '60' ? data : data?.periods?.[key]
function supportsPeriod(key) {
  if (key === '60') return true
  const live = scan.value
  const test = history.value
  if (live && (!live.timings?.[key] || live.markets.some(m => !m.periods?.[key]))) return false
  if (test && !test.periods?.[key]?.timing) return false
  return Boolean(live || test)
}
watch([scan, history], () => {
  if (!supportsPeriod(periodKey.value)) periodKey.value = '60'
}, { flush: 'sync' })
const result = computed(() => {
  const data = history.value
  if (!data || periodKey.value === '60') return data
  const { symbol, start, end, source } = data
  return { symbol, start, end, source, ...periodData(data, periodKey.value) }
})
const scope = ref('active')
const kind = ref('all')
const alignmentFilter = ref('all')
const symbol = ref('')
const chartSymbol = ref('')
const selection = ref('')
const now = ref(Date.now())
const timing = computed(() => monitorTiming(scan.value?.timings?.[periodKey.value] || result.value?.timing))
const stale = computed(() => scan.value && now.value >= scan.value.end + timing.value.step)
const current = computed(() => stale.value || (scan.value?.side || 'both') !== side.value ? null : scan.value)
const available = computed(() => Boolean(current.value?.markets.length))
const symbols = ref([])
const rows = computed(() => (current.value?.markets || []).flatMap(m => {
  const data = periodData(m, periodKey.value)
  return (mode.value === 'base' ? data.signals : data.profiles[mode.value]).map(s => ({
    ...s, close: m.close, key: [s.symbol, s.formed_at, s.side, s.kind].join('/')
  }))
}))
const count = state => available.value ? rows.value.filter(s => s.status === state).length : '—'
const filtered = computed(() => rows.value.filter(s => {
  const filter = alignmentFilter.value
  if (filter === 'B' ? s.kind !== 'B' : filter !== 'all' && relation(s) !== filter) return false
  if ((kind.value !== 'all' && s.kind !== kind.value) || (symbol.value && s.symbol !== symbol.value)) return false
  if (scope.value === 'ended') return !active.includes(s.status) && !s.blocked
  return scope.value === 'active' ? active.includes(s.status) : s.status === scope.value
}).sort((a, b) => active.indexOf(a.status) - active.indexOf(b.status) || b.formed_at - a.formed_at))
const selected = computed(() => filtered.value.find(r => r.key === selection.value) || filtered.value[0])
const regime = computed(() => {
  const adx = selected.value?.evidence?.adx
  if (adx == null) return '数据不足'
  return adx >= 25 ? '强趋势' : adx < 20 ? '弱趋势' : '过渡区间'
})
const btcEvidence = computed(() => {
  const history = current.value?.markets.find(m => base(m.symbol) === 'BTC')?.hourly_alignment
  const hour = Math.floor(selected.value.formed_at / 3600000) * 3600000
  const d = history?.[hour]
  if (d == null) return '数据不足'
  if (!d) return '未同向'
  const aligned = d === (selected.value.side === 'long' ? 1 : -1)
  return (d > 0 ? '同涨' : '同跌') + (aligned ? '，与形态同向' : '，与形态反向')
})
const market = computed(() => {
  const list = current.value?.markets || []
  return list.find(m => m.symbol === (selected.value?.symbol || chartSymbol.value)) || list[0]
})
watch(symbol, value => { chartSymbol.value = value })
function focusMarket(s) {
  symbol.value = s
  chartSymbol.value = s
  selection.value = ''
}
watch(alignmentFilter, value => { if (value === 'B') kind.value = 'all' })
watch(kind, value => { if (value !== 'all' && alignmentFilter.value === 'B') alignmentFilter.value = 'all' })
watch(mode, value => {
  if (value === 'base' && scope.value === 'filtered') scope.value = 'active'
})
function toggleFiltered() {
  if (scope.value === 'filtered') {
    scope.value = 'active'
    return
  }
  alignmentFilter.value = 'all'
  kind.value = 'all'
  symbol.value = ''
  scope.value = 'filtered'
}
function select(row) { selection.value = row.key }

const testing = ref(false)
const testSymbol = ref('')
const days = ref(7)
function selectPeriod(row) {
  exitRule.value = 'fixed'
  periodKey.value = row.code
}
watch(periodKey, () => {
  exitRule.value = 'fixed'
  selection.value = ''
}, { flush: 'sync' })
const sourceLabel = computed(() => sources[scan.value?.source] || (loading.value ? '正在获取行情源' : '行情源不可用'))
const testError = ref('')
watch(side, () => {
  const rerun = tab.value !== 'scan' && Boolean(history.value)
  selection.value = ''
  history.value = null
  testError.value = ''
  refresh()
  if (rerun) runTest()
})
function profile(key, rule = exitRule.value) {
  const dataset = rule === 'fixed' ? result.value : result.value.exits[rule]
  return key === 'base' ? dataset : dataset.profiles[key]
}
const groups = computed(() => Object.entries(profile(mode.value).groups).map(([code, data]) => ({ ...data, name: code + ' · ' + kinds[code] })))
watch([days, testSymbol], () => { history.value = null; testError.value = '' }, { flush: 'sync' })
const experiment = ref('ABC')
const periodComparison = computed(() => Object.entries(periodNames)
  .filter(([code]) => code === '60' || supportsPeriod(code))
  .map(([code, name]) => {
    const data = periodData(history.value, code)
    const profile = mode.value === 'base' ? data : data.profiles[mode.value]
    const group = experiment.value === 'ABC' ? profile : profile.experiments[experiment.value]
    return { code, name, wait: monitorTiming(data.timing).waitMinutes, ...group.total }
  }))
function groupReport(key, code, rule = exitRule.value) {
  const data = profile(key, rule)
  return code === 'ABC' ? data : data.experiments[code]
}
const entryKey = t => [t.symbol, t.kind, t.side, t.formed_at, t.confirmed_at, t.entry].join('/')
const exitComparison = computed(() => {
  const base = groupReport(mode.value, experiment.value, 'fixed')
  const netByEntry = new Map(base.trades.map(t => [entryKey(t), t.net_pct]))
  return Object.entries(exitNames.value).map(([code, name]) => {
    const data = groupReport(mode.value, experiment.value, code)
    let paired = 0
    let diff = 0
    for (const trade of data.trades) {
      const original = netByEntry.get(entryKey(trade))
      if (original == null) continue
      paired++
      diff += trade.net_pct - original
    }
    return { code, name, ...data.total, paired, delta: paired ? diff / paired : null }
  })
})
const currentExit = computed(() => exitComparison.value.find(row => row.code === exitRule.value))
const report = computed(() => groupReport(mode.value, experiment.value))
const modeComparison = computed(() => Object.keys(modes).map(key => ({ key, total: groupReport(key, experiment.value).total })))
const rejectionText = computed(() => {
  const entries = Object.entries(report.value.rejected)
  return entries.length ? '过滤原因 · ' + entries.map(([key, n]) => reasons[key] + ' ' + n + ' 个').join('、') : '本档无过滤记录'
})
const comparison = computed(() => Object.entries(strategyNames).map(([code, name]) => ({
  name, code, ...groupReport(mode.value, code).total
})))
function openTest(s, code) {
  exitRule.value = 'fixed'
  experiment.value = ['D', 'E'].includes(code) ? code : 'ABC'
  tab.value = 'test'
  testSymbol.value = s
  runTest()
}
async function runTest() {
  if (testing.value || !testSymbol.value) return
  testing.value = true
  history.value = null
  testError.value = ''
  try {
    const data = await strategy349.backtest(testSymbol.value, days.value, side.value)
    if ((data.side || 'both') !== side.value) throw new Error('回测方向不匹配')
    if (!data.exits?.extend || !data.exits?.protect || !data.exits?.runner) {
      testError.value = '当前接口尚未提供退出实验，请确认后端版本'
      return
    }
    history.value = data
  } catch (e) {
    testError.value = e.response?.data?.detail || '回测请求失败，请稍后重试'
  } finally {
    testing.value = false
  }
}

let timer
let lastAttempt = 0
async function refresh() {
  if (loading.value) return
  loading.value = true
  lastAttempt = Date.now()
  scanError.value = ''
  try {
    const data = await strategy349.scan(side.value)
    if ((data.side || 'both') !== side.value) throw new Error('监控方向不匹配')
    if (data.markets.some(m => !m.profiles?.cost || !m.profiles?.strict)) {
      scan.value = null
      scanError.value = '当前接口尚未提供入场过滤，请确认后端版本'
      return
    }
    symbols.value = data.symbols
    if (!data.symbols.includes(testSymbol.value)) testSymbol.value = data.symbols[0]
    if (!data.symbols.includes(symbol.value)) symbol.value = ''
    if (data.updated !== scan.value?.updated || data.source !== scan.value?.source || data.side !== scan.value?.side) scan.value = data
  } catch (e) {
    scan.value = null
    scanError.value = e.response?.data?.detail || '行情请求失败，请稍后刷新'
  } finally {
    now.value = Date.now()
    loading.value = false
  }
}
function tick() {
  now.value = Date.now()
  if (document.hidden || tab.value !== 'scan') return
  if (now.value - lastAttempt >= 60000 || (stale.value && now.value - lastAttempt >= 10000)) refresh()
}
watch(tab, tick)
onMounted(() => {
  refresh()
  timer = setInterval(tick, 1000)
  document.addEventListener('visibilitychange', tick)
})
onUnmounted(() => {
  clearInterval(timer)
  document.removeEventListener('visibilitychange', tick)
})
</script>

<style scoped>
.monitor { color: #183247; display: grid; gap: 16px; grid-template-columns: minmax(0, 1fr); max-width: 1600px; margin: auto; font-variant-numeric: tabular-nums; }
.toolbar,.actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.toolbar { justify-content: space-between; }
h1,h2,h3,p { margin: 0; }
h1 { font-size: 24px; }
h2 { font-size: 16px; }
small,p,.stats span,.levels span { color: #617389; font-size: 13px; line-height: 1.75; font-weight: normal; }
small { margin-left: 8px; }
.modes { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(255px,100%),1fr)); gap: 10px; }
.mode-card { cursor: pointer; display: grid; gap: 8px; text-align: left; background: white; padding: 14px; border: 1px solid #dae3ed; border-radius: 10px; color: #425871; font-size: 13px; }
.mode-card:hover,.mode-card[aria-pressed="true"] { background: #f2f8ff; border-color: #4593e8; }
.mode-card strong { font-size: 21px; }
.stats,.levels { display: grid; gap: 12px; grid-template-columns: repeat(4,minmax(0,1fr)); }
.panel,.stats > div { background: white; border: 1px solid #e0e6ed; border-radius: 12px; padding: 18px; min-width: 0; }
.panel > :not(:first-child) { margin-top: 12px; }
.stats b { display: block; margin-top: 8px; font-size: 25px; }
.notice { background: #e5eef9; border-radius: 8px; color: #31557b; padding: 12px 16px; font-size: 14px; }
.detail { display: grid; grid-template-columns: minmax(0,1fr) minmax(265px,28%); gap: 22px; }
.holding { padding: 12px; background: #f3f7fc; border-radius: 8px; display: grid; gap: 5px; font-size: 14px; }
.exit-panel .notice p { margin-top: 4px; color: inherit; }
.detail aside { display: flex; flex-direction: column; align-items: stretch; gap: 14px; }
.levels { grid-template-columns: repeat(2,minmax(0,1fr)); }
.levels strong { display: block; }
.positive,.long { color: #008569; }
.negative,.short { color: #c03c4d; }
.long,.short { margin-left: 6px; font-weight: bold; }
.rules h3 { font-size: 15px; margin: 20px 0 6px; }
.monitor :deep(.el-table__row) { cursor: pointer; }
@media(max-width: 1080px) {
  .stats { grid-template-columns: repeat(2,minmax(0,1fr)); }
  .detail { grid-template-columns: minmax(0,1fr); }
}
@media(max-width: 700px) {
  .panel,.stats > div { padding: 12px; }
  .stats b { font-size: 21px; }
  .actions { max-width: 100%; gap: 6px; }
  .monitor :deep(.el-radio-button--small .el-radio-button__inner) { padding: 7px; }
  .monitor :deep(.el-table) { font-size: 13px; }
}
</style>

<style>
/* 仅在 349 窄屏页把固定侧栏转为横向滚动菜单，保留其他页面布局。 */
@media(max-width: 700px) {
  .app-container:has(.strategy-349) { flex-direction: column; }
  .app-container:has(.strategy-349) > .el-aside { width: 100%; overflow-x: auto; }
  .app-container:has(.strategy-349) .app-menu { display: flex; width: max-content; }
  .app-container:has(.strategy-349) .el-menu-item { padding: 0 12px; height: 42px; }
  .app-container:has(.strategy-349) .header-title { display: none; }
  .app-container:has(.strategy-349) .header-right { width: 100%; justify-content: space-between; }
  .app-container:has(.strategy-349) .el-main { padding: 10px; }
}
</style>
