<template><div ref="host" class="chart" aria-label="5 分钟 K 线与 MA20、MA60、MA99 均线"></div></template>

<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { formatDateTime } from '@/utils/datetime'

const props = defineProps({ market: Object, signal: Object, zone: String })
const host = ref(null)
let chart, observer
function draw() {
  if (!chart) return
  const s = props.signal
  const data = props.market.chart
  const marker = data.findIndex(c => c[0] + 300000 === s?.formed_at)
  const end = marker < 0 ? data.length - 1 : Math.min(data.length - 1, marker + 28)
  const lines = s ? [['突破', s.trigger, '#377ade'], ['目标', s.target, '#008569'], ['止损', s.stop, '#c03c4d']] : []
  chart.setOption({
    animation: false,
    legend: { data: ['MA20', 'MA60', 'MA99'], top: 0 },
    grid: { top: 38, bottom: 54, left: 8, right: 12, containLabel: true },
    tooltip: { trigger: 'axis', confine: true },
    xAxis: { type: 'category', data: data.map(c => formatDateTime(c[0], props.zone, { year: undefined })),
      axisLabel: { formatter: text => text.slice(-5), hideOverlap: true } },
    yAxis: { type: 'value', scale: true, splitNumber: 4,
      min: range => Math.min(range.min, ...lines.map(line => line[1])) * 0.9998,
      max: range => Math.max(range.max, ...lines.map(line => line[1])) * 1.0002,
      axisLabel: { formatter: value => Number(value.toPrecision(7)).toString() },
      splitLine: { lineStyle: { color: '#eef2f7' } } },
    dataZoom: [{ type: 'inside', startValue: Math.max(0, end - 90), endValue: end }, { type: 'slider', height: 18, bottom: 6 }],
    series: [
      { type: 'candlestick', name: '5 分钟', data: data.map(c => c.slice(1, 5)),
        itemStyle: { color: '#009979', color0: '#df5368', borderColor: '#009979', borderColor0: '#df5368' },
        markLine: { silent: true, precision: 12, symbol: 'none', label: { formatter: '{b}' },
          data: [...lines.map(([name, yAxis, color], i) => ({ name, yAxis, lineStyle: { color },
            label: { position: ['insideStartTop', 'insideMiddleTop', 'insideEndTop'][i], color,
              backgroundColor: '#ffffffde', padding: 2 } })),
            ...(marker < 0 ? [] : [{ name: '形态', xAxis: marker, label: { position: 'insideEndBottom' }, lineStyle: { color: '#66768d' } }])] } },
      ...[['MA99', '#da8a10'], ['MA20', '#3276cf'], ['MA60', '#9368bf']].map(([name, color], i) => ({
        type: 'line', name, color, symbol: 'none', lineStyle: { width: 1.5 },
        data: data.map(c => c[i + 5] == null ? null : Number(c[i + 5].toPrecision(7)))
      }))
    ]
  }, true)
}
watch(() => [props.market, props.signal, props.zone], draw)
onMounted(() => {
  chart = echarts.init(host.value)
  observer = new ResizeObserver(() => chart.resize())
  observer.observe(host.value)
  draw()
})
onUnmounted(() => { observer?.disconnect(); chart?.dispose() })
</script>

<style scoped>
.chart { height: 315px; width: 100%; }
</style>
