<script setup>
/**
 * 折线图（纯 SVG，零依赖）：用于按月/按年等时间序列。
 */
import { computed } from 'vue'

const props = defineProps({
  points: { type: Array, default: () => [] },
  unit: { type: String, default: '' },
  axisLabel: { type: String, default: '' },
  valueLabel: { type: String, default: '' },
})

const W = 660
const H = 300
const M = { top: 18, right: 22, bottom: 38, left: 62 }

const values = computed(() => props.points.map((p) => Number(p.y) || 0))
const maxValue = computed(() => Math.max(...values.value, 1))

/** 取「好看的」刻度步长：1/2/2.5/5/10 × 10^n，避免出现 13、38 这种刻度 */
function niceStep(raw) {
  const base = Math.pow(10, Math.floor(Math.log10(raw || 1)))
  const candidates = [10, 5, 2.5, 2, 1].map((m) => m * base)
  return candidates.find((step) => step <= raw) || base
}

const step = computed(() => niceStep(maxValue.value / 4))
const peak = computed(() => Math.ceil(maxValue.value / step.value) * step.value)
const innerW = computed(() => W - M.left - M.right)
const innerH = computed(() => H - M.top - M.bottom)

const coords = computed(() => props.points.map((point, index) => {
  const x = props.points.length === 1
    ? M.left + innerW.value / 2
    : M.left + (innerW.value * index) / (props.points.length - 1)
  const y = M.top + innerH.value - ((Number(point.y) || 0) / (peak.value || 1)) * innerH.value
  return { ...point, cx: x, cy: y }
}))

const linePath = computed(() => coords.value.map((p, i) => `${i ? 'L' : 'M'}${p.cx},${p.cy}`).join(' '))
const areaPath = computed(() => {
  if (!coords.value.length) return ''
  const base = M.top + innerH.value
  return `${linePath.value} L${coords.value[coords.value.length - 1].cx},${base} L${coords.value[0].cx},${base} Z`
})

const ticks = computed(() => {
  const count = Math.max(1, Math.round(peak.value / step.value))
  return Array.from({ length: count + 1 }, (_, i) => {
    const value = step.value * i
    return { value, y: M.top + innerH.value - (innerH.value * i) / count }
  })
})

const labelStep = computed(() => Math.max(1, Math.ceil(props.points.length / 8)))

function format(value) {
  const v = Number(value)
  if (!Number.isFinite(v)) return '—'
  if (Math.abs(v) >= 10000) return `${(v / 10000).toFixed(1)}万`
  if (Math.abs(v) >= 1000) return v.toLocaleString('zh-CN', { maximumFractionDigits: 0 })
  return v.toFixed(2).replace(/\.?0+$/, '')
}

/** 刻度按量级取整，避免出现 12.50 这种没有信息量的尾巴 */
function formatTick(value) {
  const v = Number(value)
  if (!Number.isFinite(v)) return ''
  if (peak.value >= 1000) return v.toLocaleString('zh-CN', { maximumFractionDigits: 0 })
  if (peak.value >= 10) return v.toFixed(0)
  if (peak.value >= 1) return v.toFixed(1)
  return v.toFixed(2)
}
</script>

<template>
  <figure class="lc">
    <svg :viewBox="`0 0 ${W} ${H}`" class="lc-svg" role="img"
         :aria-label="`折线图：${axisLabel}与${valueLabel}`">
      <defs>
        <linearGradient id="lc-fill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="var(--chart-1a)" stop-opacity="0.18" />
          <stop offset="100%" stop-color="var(--chart-1a)" stop-opacity="0.01" />
        </linearGradient>
      </defs>

      <g class="lc-grid">
        <g v-for="tick in ticks" :key="tick.value">
          <line :x1="M.left" :x2="W - M.right" :y1="tick.y" :y2="tick.y" />
          <text :x="M.left - 10" :y="tick.y + 4" text-anchor="end">{{ formatTick(tick.value) }}</text>
        </g>
      </g>

      <path :d="areaPath" fill="url(#lc-fill)" />
      <path :d="linePath" class="lc-line" />

      <g class="lc-dots">
        <circle v-for="(point, index) in coords" :key="index" :cx="point.cx" :cy="point.cy" r="3.2">
          <title>{{ point.x }}：{{ format(point.y) }}{{ unit }}</title>
        </circle>
      </g>

      <g class="lc-x">
        <text v-for="(point, index) in coords" :key="index"
              v-show="index % labelStep === 0 || index === coords.length - 1"
              :x="point.cx" :y="H - 14" text-anchor="middle">{{ point.x }}</text>
      </g>
    </svg>
    <figcaption class="lc-note">横轴：{{ axisLabel }}　纵轴：{{ valueLabel }}{{ unit ? `（${unit}）` : '' }}</figcaption>
  </figure>
</template>

<style scoped>
.lc { margin: 12px 0 0; }
.lc-svg { width: 100%; height: auto; display: block; }
.lc-grid line { stroke: var(--border); stroke-width: 1; }
.lc-grid text, .lc-x text { font-size: 10.5px; fill: var(--muted-2); }
.lc-line { fill: none; stroke: var(--chart-1a); stroke-width: 2.2; stroke-linejoin: round; stroke-linecap: round; }
.lc-dots circle { fill: var(--card); stroke: var(--chart-1a); stroke-width: 1.8; cursor: pointer; }
.lc-dots circle:hover { fill: var(--chart-1a); }
.lc-note { margin: 4px 0 0; color: var(--muted); font-size: 11px; }
</style>
