<script setup>
/**
 * 构成条：把总数拆成若干段，直观证明「各部分相加 = 总数」
 * 用于 calculation 模式（如 订单金额 1000 = 退款 80 + 净额 920）
 * 零依赖，纯 HTML/CSS。
 */
import { computed } from 'vue'

const props = defineProps({
  /** [{ label, value, color, sign?: '+'|'-' }] */
  segments: { type: Array, default: () => [] },
  total: { type: Number, default: null },
  unit: { type: String, default: '' },
  decimals: { type: Number, default: 2 },
})

const sum = computed(() =>
  props.segments.reduce((acc, s) => acc + Math.abs(Number(s.value) || 0), 0),
)
const base = computed(() => {
  const t = Number(props.total)
  return Number.isFinite(t) && t > 0 ? t : (sum.value || 1)
})
const bars = computed(() =>
  props.segments.map((s) => {
    const v = Math.abs(Number(s.value) || 0)
    return { ...s, v, width: Math.max(0, Math.round((v / base.value) * 1000) / 10) }
  }),
)
const balanced = computed(() => Math.abs(sum.value - base.value) <= 0.005)

function fmt(v) {
  const n = Number(v)
  return Number.isFinite(n) ? n.toFixed(props.decimals) : String(v ?? '')
}
</script>

<template>
  <div class="cb">
    <div class="cb-track">
      <div
        v-for="seg in bars"
        :key="seg.label"
        class="cb-seg"
        :style="{ width: seg.width + '%', background: seg.color }"
        :title="`${seg.label} ${fmt(seg.v)}${unit}`"
      >
        <span v-if="seg.width >= 14" class="cb-seg-label">{{ seg.label }}</span>
      </div>
    </div>
    <div class="cb-legend">
      <span v-for="seg in bars" :key="seg.label" class="cb-item">
        <i :style="{ background: seg.color }"></i>
        {{ seg.label }}
        <b>{{ fmt(seg.v) }}{{ unit }}</b>
      </span>
    </div>
    <p v-if="balanced" class="cb-check">
      ✓ {{ bars.map((s) => fmt(s.v)).join(' + ') }} = {{ fmt(base) }}{{ unit }}
    </p>
    <p v-else class="cb-check warn">
      各部分合计 {{ fmt(sum) }}{{ unit }}，与总数 {{ fmt(base) }}{{ unit }} 不一致，请核对口径
    </p>
  </div>
</template>

<style scoped>
.cb { display: flex; flex-direction: column; gap: 8px; }
.cb-track {
  display: flex; width: 100%; height: 26px; border-radius: 4px; overflow: hidden;
  background: linear-gradient(90deg, rgba(28,25,23,.05), rgba(28,25,23,.08));
}
.cb-seg { height: 100%; display: flex; align-items: center; justify-content: center; min-width: 0; }
.cb-seg-label {
  font-size: 10.5px; color: #fff; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  padding: 0 6px;
}
.cb-legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--ink-2); }
.cb-item { display: inline-flex; align-items: center; gap: 6px; }
.cb-item i { width: 9px; height: 9px; border-radius: 2px; display: inline-block; }
.cb-item b { font-variant-numeric: tabular-nums; color: var(--ink); }
.cb-check { margin: 2px 0 0; font-size: 11.5px; color: var(--green); }
.cb-check.warn { color: var(--amber); }
</style>

