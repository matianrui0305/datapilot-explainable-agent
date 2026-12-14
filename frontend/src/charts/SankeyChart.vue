<script setup>
/**
 * 桑基图（纯 SVG，零依赖）
 * 数据由后端给出：nodes[{id,label,level}] + links[{source,target,value}]。
 * 组件只负责布局，不改变任何数值。
 */
import { computed, ref } from 'vue'

const props = defineProps({
  nodes: { type: Array, default: () => [] },
  links: { type: Array, default: () => [] },
  sourceLabel: { type: String, default: '' },
  targetLabel: { type: String, default: '' },
  unit: { type: String, default: '' },
  note: { type: String, default: '' },
})

const W = 660
const NODE_W = 13
const LEFT = 104
const RIGHT = 128
const TOP = 26
const BOTTOM = 14
const ROW_GAP = 9
const PALETTE = ['var(--chart-1a)', 'var(--chart-2a)', 'var(--chart-3a)',
  'var(--chart-4a)', 'var(--chart-5a)', 'var(--chart-1b)',
  'var(--chart-2b)', 'var(--chart-3b)', 'var(--chart-4b)', 'var(--chart-5b)']

const activeLink = ref(-1)
const activeNode = ref('')

const totals = computed(() => {
  const map = {}
  for (const node of props.nodes) map[node.id] = { in: 0, out: 0 }
  for (const link of props.links) {
    if (map[link.source]) map[link.source].out += Number(link.value) || 0
    if (map[link.target]) map[link.target].in += Number(link.value) || 0
  }
  return map
})

const levels = computed(() => {
  const grouped = new Map()
  for (const node of props.nodes) {
    const level = Number(node.level) || 0
    if (!grouped.has(level)) grouped.set(level, [])
    grouped.get(level).push(node)
  }
  return [...grouped.entries()].sort((a, b) => a[0] - b[0]).map(([, items]) => items)
})

const height = computed(() => {
  const rows = Math.max(...levels.value.map((items) => items.length), 2)
  return Math.max(320, Math.min(760, rows * 40 + 64))
})

/** 节点高度与流带粗细共用同一尺度，保证流带不会溢出节点 */
const geometry = computed(() => {
  const cols = levels.value
  const maxRows = Math.max(...cols.map((c) => c.length), 1)
  const usable = height.value - TOP - BOTTOM - (maxRows - 1) * ROW_GAP
  const columnTotal = Math.max(1, props.links.reduce((sum, l) => sum + (Number(l.value) || 0), 0))
  const scale = usable / columnTotal

  const xOf = (index) => {
    if (cols.length === 1) return LEFT
    const span = W - LEFT - RIGHT - NODE_W
    return LEFT + (span * index) / (cols.length - 1)
  }

  const boxes = {}
  cols.forEach((items, columnIndex) => {
    const sizes = items.map((node) => {
      const t = totals.value[node.id] || { in: 0, out: 0 }
      return Math.max(7, Math.max(t.in, t.out, 0) * scale)
    })
    const totalHeight = sizes.reduce((a, b) => a + b, 0) + (items.length - 1) * ROW_GAP
    let cursor = TOP + Math.max(0, (height.value - TOP - BOTTOM - totalHeight) / 2)
    items.forEach((node, rowIndex) => {
      boxes[node.id] = {
        ...node,
        x: xOf(columnIndex),
        y: cursor,
        h: sizes[rowIndex],
        center: cursor + sizes[rowIndex] / 2,
        column: columnIndex,
        last: columnIndex === cols.length - 1,
      }
      cursor += sizes[rowIndex] + ROW_GAP
    })
  })

  // 标签避让：小节点并排时文字会叠在一起，按最小行距向下推，再回推防越界
  for (const items of cols) {
    const ordered = items.map((node) => boxes[node.id]).sort((a, b) => a.center - b.center)
    const minGap = 14
    for (let i = 0; i < ordered.length; i += 1) {
      const floor = i === 0 ? TOP : ordered[i - 1].labelY + minGap
      ordered[i].labelY = Math.max(ordered[i].center, floor)
    }
    const overflow = ordered[ordered.length - 1].labelY - (height.value - 8)
    if (overflow > 0) {
      ordered[ordered.length - 1].labelY -= overflow
      for (let i = ordered.length - 2; i >= 0; i -= 1) {
        ordered[i].labelY = Math.min(ordered[i].labelY, ordered[i + 1].labelY - minGap)
      }
    }
  }

  return { boxes, scale }
})

const layout = computed(() => geometry.value.boxes)

const nodeBoxes = computed(() => Object.values(layout.value))

function colorOf(id) {
  const node = props.nodes.find((item) => item.id === id)
  if (!node) return 'var(--muted-2)'
  const level = Number(node.level) || 0
  const peers = props.nodes.filter((item) => (Number(item.level) || 0) === level)
  const index = peers.findIndex((item) => item.id === id)
  return PALETTE[(index + (level ? 3 : 0)) % PALETTE.length]
}

/** 两端堆叠位置用索引记录，避免修改 props */
const paths = computed(() => {
  const boxes = layout.value
  const scale = geometry.value.scale
  const indices = props.links.map((_, index) => index)
  const thickness = (index) => Math.max(1, (Number(props.links[index].value) || 0) * scale)

  const outCursor = {}
  const inCursor = {}
  const y0 = {}
  const y1 = {}

  for (const index of [...indices].sort((a, b) => {
    const ay = boxes[props.links[a].source]?.y ?? 0
    const by = boxes[props.links[b].source]?.y ?? 0
    if (ay !== by) return ay - by
    return (boxes[props.links[a].target]?.y ?? 0) - (boxes[props.links[b].target]?.y ?? 0)
  })) {
    const source = props.links[index].source
    outCursor[source] = outCursor[source] || 0
    y0[index] = boxes[source].y + outCursor[source]
    outCursor[source] += thickness(index)
  }
  for (const index of [...indices].sort((a, b) => {
    const ay = boxes[props.links[a].target]?.y ?? 0
    const by = boxes[props.links[b].target]?.y ?? 0
    if (ay !== by) return ay - by
    return (boxes[props.links[a].source]?.y ?? 0) - (boxes[props.links[b].source]?.y ?? 0)
  })) {
    const target = props.links[index].target
    inCursor[target] = inCursor[target] || 0
    y1[index] = boxes[target].y + inCursor[target]
    inCursor[target] += thickness(index)
  }

  return props.links.map((link, index) => {
    const from = boxes[link.source]
    const to = boxes[link.target]
    const x0 = from.x + NODE_W
    const x1 = to.x
    const top = y0[index]
    const bottom = y1[index]
    const h = thickness(index)
    const mx = (x0 + x1) / 2
    return {
      index,
      color: colorOf(link.source),
      d: `M${x0},${top} C${mx},${top} ${mx},${bottom} ${x1},${bottom} `
        + `L${x1},${bottom + h} C${mx},${bottom + h} ${mx},${top + h} ${x0},${top + h} Z`,
    }
  })
})

function format(value) {
  const v = Number(value)
  if (!Number.isFinite(v)) return '—'
  return v >= 1000 ? v.toLocaleString('zh-CN', { maximumFractionDigits: 0 }) : v.toFixed(2)
}

function linkTitle(link) {
  const from = layout.value[link.source]?.label || ''
  const to = layout.value[link.target]?.label || ''
  return `${from} → ${to}：${format(link.value)}${props.unit}`
}
</script>

<template>
  <figure class="sk">
    <svg :viewBox="`0 0 ${W} ${height}`" class="sk-svg" role="img"
         :aria-label="`桑基图：${sourceLabel}流向${targetLabel}`">
      <text :x="LEFT - 12" :y="14" class="sk-head" text-anchor="end">{{ sourceLabel }}</text>
      <text :x="W - RIGHT - NODE_W + 12" :y="14" class="sk-head" text-anchor="start">{{ targetLabel }}</text>

      <g class="sk-ribbons">
        <path v-for="path in paths" :key="path.index" :d="path.d" :fill="path.color"
              :class="{ dim: activeLink >= 0 && activeLink !== path.index }"
              :opacity="activeLink === path.index ? 0.62 : 0.34"
              @mouseenter="activeLink = path.index" @mouseleave="activeLink = -1">
          <title>{{ linkTitle(links[path.index]) }}</title>
        </path>
      </g>

      <g class="sk-nodes">
        <g v-for="node in nodeBoxes" :key="node.id"
           :class="{ active: activeNode === node.id }"
           @mouseenter="activeNode = node.id" @mouseleave="activeNode = ''">
          <rect :x="node.x" :y="node.y" :width="NODE_W" :height="node.h" :fill="colorOf(node.id)" rx="3">
            <title>{{ node.label }}</title>
          </rect>
          <text v-if="node.column === 0" :x="node.x - 9" :y="node.labelY + 4"
                class="sk-label" text-anchor="end">{{ node.label }}</text>
          <text v-else :x="node.x + NODE_W + 9" :y="node.labelY + 4"
                class="sk-label" text-anchor="start">{{ node.label }}</text>
        </g>
      </g>
    </svg>
  </figure>
</template>

<style scoped>
.sk { margin: 12px 0 0; }
.sk-svg { width: 100%; height: auto; display: block; }
.sk-head { font-size: 11px; fill: var(--muted-2); letter-spacing: .04em; }
.sk-label { font-size: 11.5px; fill: var(--ink-2); pointer-events: none; }
.sk-nodes g { cursor: default; }
.sk-nodes g.active .sk-label { fill: var(--accent); font-weight: 600; }
.sk-ribbons path { mix-blend-mode: multiply; transition: opacity .15s ease; cursor: pointer; }
.sk-ribbons path.dim { opacity: .12; }
.sk-note { margin: 6px 0 0; color: var(--muted); font-size: 11px; }
</style>
