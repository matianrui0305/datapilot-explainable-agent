<script setup>
/**
 * 环图 + 图例（纯 SVG，零依赖）：用于占比/构成类结果。
 */
import { computed } from 'vue'

const props = defineProps({
  segments: { type: Array, default: () => [] },
  unit: { type: String, default: '' },
})

const W = 620
const H = 260
const CX = 130
const CY = 130
const R = 78
const STROKE = 26
const GAP = 1.6
const PALETTE = ['var(--chart-1a)', 'var(--chart-2a)', 'var(--chart-3a)',
  'var(--chart-4a)', 'var(--chart-5a)', 'var(--chart-1b)',
  'var(--chart-2b)', 'var(--chart-3b)', 'var(--chart-4b)', 'var(--chart-5b)']

const total = computed(() => props.segments.reduce((sum, item) => sum + (Number(item.value) || 0), 0))
const circumference = 2 * Math.PI * R

const arcs = computed(() => {
  let cursor = 0
  return props.segments.map((item, index) => {
    const value = Number(item.value) || 0
    const share = total.value ? value / total.value : 0
    const length = Math.max(0, share * circumference - GAP)
    const arc = {
      index,
      label: item.label,
      value,
      share,
      color: PALETTE[index % PALETTE.length],
      dasharray: `${length} ${circumference - length}`,
      dashoffset: -cursor,
    }
    cursor += share * circumference
    return arc
  })
})

function percent(share) {
  return `${(share * 100).toFixed(1)}%`
}

function format(value) {
  const v = Number(value)
  if (!Number.isFinite(v)) return '—'
  return v >= 1000 ? v.toLocaleString('zh-CN', { maximumFractionDigits: 0 }) : v.toFixed(2)
}
</script>

<template>
  <figure class="dn">
    <svg :viewBox="`0 0 ${W} ${H}`" class="dn-svg" role="img" aria-label="占比环图">
      <circle :cx="CX" :cy="CY" :r="R" fill="none" stroke="var(--border)" :stroke-width="STROKE" />
      <circle v-for="arc in arcs" :key="arc.index"
              :cx="CX" :cy="CY" :r="R" fill="none"
              :stroke="arc.color" :stroke-width="STROKE"
              :stroke-dasharray="arc.dasharray" :stroke-dashoffset="arc.dashoffset"
              transform="rotate(-90 130 130)" class="dn-arc">
        <title>{{ arc.label }}：{{ format(arc.value) }}{{ unit }}（{{ percent(arc.share) }}）</title>
      </circle>
      <text :x="CX" :y="CY - 4" text-anchor="middle" class="dn-total">{{ format(total) }}</text>
      <text :x="CX" :y="CY + 14" text-anchor="middle" class="dn-unit">合计{{ unit }}</text>

      <g class="dn-legend">
        <g v-for="(arc, index) in arcs" :key="arc.index" :transform="`translate(262, ${28 + index * 23})`">
          <rect x="0" y="0" width="9" height="9" rx="2" :fill="arc.color" />
          <text x="16" y="8.5" class="dn-name">{{ arc.label }}</text>
          <text x="290" y="8.5" class="dn-value" text-anchor="end">{{ percent(arc.share) }}</text>
        </g>
      </g>
    </svg>
  </figure>
</template>

<style scoped>
.dn { margin: 12px 0 0; }
.dn-svg { width: 100%; height: auto; display: block; }
.dn-arc { transition: opacity .15s ease; cursor: pointer; }
.dn-arc:hover { opacity: .75; }
.dn-total { font-size: 19px; fill: var(--ink); font-weight: 600; }
.dn-unit { font-size: 10.5px; fill: var(--muted-2); }
.dn-name { font-size: 11.5px; fill: var(--ink-2); }
.dn-value { font-size: 11.5px; fill: var(--muted); font-variant-numeric: tabular-nums; }
</style>
