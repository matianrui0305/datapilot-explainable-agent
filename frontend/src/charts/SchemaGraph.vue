<script setup>
/**
 * 表定位路径（HTML 卡片版）
 *
 * 为什么不用 SVG：右栏宽度只有 288px（可拖拽变宽），固定坐标的 SVG 一旦
 * 文字比框宽就会跑到框外与相邻文本重叠。改用 flex 卡片布局后，文本按容器
 * 宽度自动换行，任何宽度下都不会重叠。
 *
 * 入参仍然全部来自后端 explanation.schema_links / schema_retrieval，不自行推断。
 */
import { computed } from 'vue'

const props = defineProps({
  /** [{ name, columns: [{ name, meaning, hit }] }] */
  tables: { type: Array, default: () => [] },
  /** [{ from: 'Customer', to: 'Invoice', label: 'CustomerId' }] */
  edges: { type: Array, default: () => [] },
  /** 命中路径上的表名顺序（用于高亮） */
  path: { type: Array, default: () => [] },
})

/** 按 SQL 中表出现的顺序连线，找相邻两表之间的外键字段名 */
function edgeLabel(from, to) {
  const direct = props.edges.find((e) => e.from === from && e.to === to)
  if (direct) return direct.label || ''
  const reverse = props.edges.find((e) => e.from === to && e.to === from)
  if (reverse) return reverse.label || ''
  return ''
}

const nodes = computed(() =>
  props.tables.map((table) => ({
    name: table.name,
    onPath: props.path.includes(table.name),
    columns: (table.columns || []).slice(0, 2).map((col) => ({
      key: col.name,
      text: String(col.meaning || col.name || ''),
      hit: Boolean(col.hit),
    })),
  })),
)
</script>

<template>
  <div class="sg">
    <p v-if="!nodes.length" class="sg-empty">本次未产生表关联路径。</p>
    <div v-else class="sg-flow">
      <template v-for="(node, index) in nodes" :key="node.name">
        <div class="sg-card" :class="{ hit: node.onPath }">
          <p class="sg-name">{{ node.name }}</p>
          <p v-for="col in node.columns" :key="col.key" class="sg-col" :class="{ hit: col.hit }">
            <span v-if="col.hit" class="sg-dot" aria-hidden="true"></span>
            <span class="sg-col-text">{{ col.text }}</span>
          </p>
        </div>
        <div v-if="index < nodes.length - 1" class="sg-arrow">
          <span class="sg-edge">{{ edgeLabel(node.name, nodes[index + 1].name) }}</span>
          <span class="sg-arrow-mark">→</span>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.sg { width: 100%; }

.sg-flow {
  display: flex;
  flex-wrap: wrap;
  align-items: stretch;
  gap: 6px 4px;
}

.sg-card {
  border-radius:14px;
  flex: 1 1 132px;
  min-width: 118px;
  min-height: 54px;
  padding: 7px 9px;
  background: #fff;
  border: 1px solid var(--border, #e2e8f0);
  border-radius: 7px;
  overflow: hidden;
}

.sg-card.hit {
  background: linear-gradient(180deg, rgba(255,255,255,.95), rgba(234,88,12,.08));
  border-color: var(--primary-strong);
  border-width: 2px;
}

.sg-name {
  margin: 0 0 3px;
  font-size: 12px;
  font-weight: 700;
  color: var(--ink);
  overflow-wrap: anywhere;
}

.sg-col {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  margin: 0;
  font-size: 10.5px;
  line-height: 1.35;
  color: var(--muted);
}

.sg-col.hit { color: var(--primary-strong); font-weight: 700; }

.sg-dot {
  flex: none;
  width: 5px;
  height: 5px;
  margin-top: 5px;
  border-radius: 50%;
  background: var(--chart-1);
}

.sg-col-text { overflow-wrap: anywhere; word-break: break-word; }

.sg-arrow {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-width: 26px;
  padding: 0 2px;
}

.sg-edge {
  font-size: 9px;
  color: var(--muted-2);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 72px;
}

.sg-arrow-mark { font-size: 13px; color: var(--primary-strong); line-height: 1; }

.sg-empty { margin: 0; color: var(--muted); font-size: 12px; }
</style>
