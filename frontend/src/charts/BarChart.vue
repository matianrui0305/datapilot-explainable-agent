<script setup>
/**
 * 横向条形图（纯 HTML/CSS，零依赖）
 * 特性：
 *  - 自动处理并列（同一名次合并显示，不静默丢弃）
 *  - 数值与标签同源于调用方传入的 rows，不自行查询
 */
import { computed } from 'vue'

const props = defineProps({
  rows: { type: Array, default: () => [] },
  labelKey: { type: String, default: 'label' },
  valueKey: { type: String, default: 'value' },
  unit: { type: String, default: '' },
  decimals: { type: Number, default: 2 },
  tieTolerance: { type: Number, default: 0.005 },
  maxRows: { type: Number, default: 12 },
  selectedLabel: { type: String, default: '' },
})
const emit = defineEmits(['select'])

const visible = computed(() => props.rows.slice(0, props.maxRows))
const hidden = computed(() => Math.max(0, props.rows.length - visible.value.length))
const peak = computed(() => {
  const vals = visible.value.map((r) => Number(r[props.valueKey]) || 0)
  const m = Math.max(...vals, 0)
  return m > 0 ? m : 1
})

/** 把连续同值的行合并为一个名次分组 */
const groups = computed(() => {
  const out = []
  let index = 0
  for (const row of visible.value) {
    const value = Number(row[props.valueKey]) || 0
    const last = out[out.length - 1]
    if (last && Math.abs(last.value - value) <= props.tieTolerance) {
      last.items.push(row)
    } else {
      out.push({ value, rank: index + 1, items: [row] })
    }
    index += 1
  }
  return out
})

function widthOf(value) {
  const v = Number(value) || 0
  return Math.max(2, Math.round((v / peak.value) * 100))
}

function format(value) {
  const v = Number(value)
  if (!Number.isFinite(v)) return String(value ?? '')
  return v.toFixed(props.decimals)
}
</script>

<template>
  <div class="bc" role="img" :aria-label="`条形图，共 ${rows.length} 项`">
    <button
      v-for="group in groups"
      :key="`${group.rank}-${group.value}`"
      type="button"
      class="bc-line"
      :class="{ selected: group.items.some(item => String(item[props.labelKey]) === selectedLabel) }"
      @click="emit('select', String(group.items[0][props.labelKey]))"
    >
      <div class="bc-rank">{{ group.items.length > 1 ? `并列` : group.rank }}</div>
      <div class="bc-body">
        <div class="bc-labels">
          <span v-for="item in group.items" :key="item[props.labelKey]" class="bc-label">
            {{ item[props.labelKey] }}
          </span>
        </div>
        <div class="bc-track">
          <div class="bc-bar" :style="{ width: widthOf(group.value) + '%' }"></div>
          <span class="bc-value">
            {{ format(group.value) }}{{ unit }}
            <em v-if="group.items.length > 1">· {{ group.items.length }} 项并列</em>
          </span>
        </div>
      </div>
    </button>
    <p v-if="hidden" class="bc-more">另有 {{ hidden }} 项未显示，点击「展开全部」查看。</p>
  </div>
</template>

<style scoped>
.bc { display: flex; flex-direction: column; gap: 8px; font-size: 13px; }
.bc-line { display: flex; width:100%; gap: 10px; align-items: flex-start; border:0; background:transparent; padding:5px 7px; border-radius:8px; text-align:left; cursor:pointer; }
.bc-line:hover,.bc-line.selected { background:linear-gradient(90deg, rgba(234,88,12,.10), rgba(234,88,12,.05)); box-shadow:inset 0 0 0 1px var(--primary-border); }
.bc-rank {
  flex: 0 0 34px; text-align: right; color: var(--muted); font-size: 11px;
  line-height: 22px; font-variant-numeric: tabular-nums;
}
.bc-body { flex: 1 1 auto; min-width: 0; }
.bc-labels { display: flex; gap: 8px; flex-wrap: wrap; color: var(--ink-2); line-height: 22px; }
.bc-label { white-space: nowrap; }
.bc-track {
  position: relative; display: flex; align-items: center; gap: 8px; height: 15px;
  border-radius: 999px; padding-right: 2px;
  background: linear-gradient(90deg, rgba(28,25,23,.05), rgba(28,25,23,.08));
}
.bc-bar {
  height: 100%; border-radius: 999px; min-width: 2px;
  background: linear-gradient(90deg, var(--chart-1a), var(--chart-1b));
}
.bc-value { color: var(--ink-2); font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.bc-value em { color: var(--amber); font-style: normal; font-size: 11px; }
.bc-more { margin: 4px 0 0 44px; color: var(--muted); font-size: 11px; }
</style>

