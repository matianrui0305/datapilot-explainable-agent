<script setup>
import { onMounted, ref, computed } from 'vue'
import { highlightText } from './evidence-highlight.mjs'
import BarChart from './charts/BarChart.vue'
import CompositionBar from './charts/CompositionBar.vue'
import SchemaGraph from './charts/SchemaGraph.vue'
import SankeyChart from './charts/SankeyChart.vue'
import LineChart from './charts/LineChart.vue'
import DonutChart from './charts/DonutChart.vue'

// Empty means same-origin. Vite proxies /api to the dynamically selected
// backend port, so copied projects do not depend on a fixed machine or port.
const API_BASE = import.meta.env.VITE_API_BASE_URL || ''
const question = ref('华东区 2024 年销售额是多少？')
const result = ref(null), loading = ref(false), error = ref('')

/* ---------------- 可拖拽三栏宽度（记住用户的选择） ---------------- */
const SIDE_MIN = 160, SIDE_MAX = 420, DRAWER_MIN = 260, DRAWER_MAX = 720
const clampNum = (v, lo, hi) => Math.min(hi, Math.max(lo, v))
const sideWidth = ref(clampNum(Number(localStorage.getItem('dp.sideW')) || 212, SIDE_MIN, SIDE_MAX))
const drawerWidth = ref(clampNum(Number(localStorage.getItem('dp.drawerW')) || 288, DRAWER_MIN, DRAWER_MAX))
const shellStyle = computed(() => ({
  gridTemplateColumns: drawOpen.value
    ? `${sideWidth.value}px minmax(0,1fr) ${drawerWidth.value}px`
    : `${sideWidth.value}px minmax(0,1fr)`,
}))
let dragState = null
function beginDrag(which, event) {
  dragState = { which, startX: event.clientX, start: which === 'side' ? sideWidth.value : drawerWidth.value }
  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'
  window.addEventListener('pointermove', onDragMove)
  window.addEventListener('pointerup', endDrag)
  event.preventDefault()
}
function onDragMove(event) {
  if (!dragState) return
  const dx = event.clientX - dragState.startX
  if (dragState.which === 'side') {
    sideWidth.value = clampNum(dragState.start + dx, SIDE_MIN, SIDE_MAX)
    localStorage.setItem('dp.sideW', String(sideWidth.value))
  } else {
    drawerWidth.value = clampNum(dragState.start - dx, DRAWER_MIN, DRAWER_MAX)
    localStorage.setItem('dp.drawerW', String(drawerWidth.value))
  }
}
function endDrag() {
  dragState = null
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
  window.removeEventListener('pointermove', onDragMove)
  window.removeEventListener('pointerup', endDrag)
}
function resetWidths() {
  sideWidth.value = 212
  drawerWidth.value = 288
  localStorage.setItem('dp.sideW', '212')
  localStorage.setItem('dp.drawerW', '288')
}
const conversationId = ref('')
const knowledgeDocuments = ref([]), sourceId = ref(''), documentListError = ref('')
const quoteEvidence = ref(null), quoteNeedle = ref(''), quoteError = ref('')
const quoteHighlights = computed(() => highlightText(quoteEvidence.value?.text || '', quoteNeedle.value))
async function loadKnowledgeDocuments() {
  try {
    const response = await fetch(`${API_BASE}/api/knowledge-documents`)
    if (!response.ok) throw new Error('可检索文档列表加载失败')
    knowledgeDocuments.value = (await response.json()).documents || []; documentListError.value = ''
  } catch(e) { documentListError.value = `${e.message}，可点击刷新重试。` }
}
function resetDocumentScope() { conversationId.value = ''; result.value = null; error.value = ''; quoteEvidence.value = null; quoteError.value = '' }
async function viewQuote(source) {
  quoteEvidence.value = null; quoteError.value = ''
  try {
    const response = await fetch(`${API_BASE}/api/evidence/${encodeURIComponent(source.evidence_id)}`)
    const body = await response.json(); if (!response.ok) throw new Error(body.detail)
    quoteNeedle.value = source.snippet.replace(/^…|…$/g, '')
    quoteEvidence.value = body
  } catch(e) { quoteError.value = e.message }
}
const datasets = ref(null), evaluation = ref(null), capabilities = ref(null), schema = ref(null), modelStatus = ref(null)
const uploadStatus = ref(''), uploading = ref(false), contractImport = ref(false)
const terms = ref([]), adminToken = ref(''), reviewer = ref('管理员'), reviewStatus = ref('')
const formulaList = ref([]), formulaId = ref(''), formulaInputs = ref({}), formulaResult = ref(null), formulaError = ref(''), formulaLoading = ref(false)
const selectedFormula = computed(() => formulaList.value.find(item => item.id === formulaId.value))
const formulaMetrics = ref([]), formulaBindings = ref({}), workflowRegion = ref('华东')
const uploadedDocuments = ref([]), evidenceDocumentId = ref(''), evidencePageNumber = ref(1), evidencePage = ref(null), evidenceError = ref(''), evidenceNeedle = ref('')
async function loadDocuments() {
  try {
    const response = await fetch(`${API_BASE}/api/documents`)
    if (!response.ok) throw new Error('文档列表加载失败')
    uploadedDocuments.value = (await response.json()).documents || []
  } catch(e) { evidenceError.value = e.message }
}
async function viewEvidencePage() {
  evidenceError.value = ''; evidencePage.value = null
  if (!evidenceDocumentId.value) return
  try {
    const response = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(evidenceDocumentId.value)}/pages/${evidencePageNumber.value}`)
    const body = await response.json(); if (!response.ok) throw new Error(body.detail)
    evidencePage.value = body
  } catch(e) { evidenceError.value = e.message }
}
const highlightedEvidence = computed(() => {
  const text = evidencePage.value?.text || '', needle = evidenceNeedle.value.trim().slice(0,120)
  if (!needle) return [{text,hit:false}]
  const chunks = []; let cursor = 0, next
  while (chunks.length < 200 && (next = text.indexOf(needle, cursor)) >= 0) {
    chunks.push({text:text.slice(cursor,next),hit:false},{text:needle,hit:true}); cursor = next + needle.length
  }
  chunks.push({text:text.slice(cursor),hit:false}); return chunks
})
const resultColumns = computed(() => Object.keys(result.value?.explanation?.rows?.[0] || {}))
const clarificationOptions = computed(() => result.value?.explanation?.pending_task?.options || [])
async function loadFormulas() {
  try {
    const response = await fetch(`${API_BASE}/api/formulas`)
    if (!response.ok) throw new Error('公式列表加载失败')
    formulaList.value = (await response.json()).formulas || []
    const metricsResponse = await fetch(`${API_BASE}/api/workflows/formula-metrics`)
    if (!metricsResponse.ok) throw new Error('数据库指标列表加载失败')
    formulaMetrics.value = (await metricsResponse.json()).metrics || []
  } catch (e) { formulaError.value = e.message }
}
function resetFormula() { formulaInputs.value = {}; formulaBindings.value = {}; formulaResult.value = null; formulaError.value = '' }
async function calculateFromDatabase() {
  if (!selectedFormula.value || formulaLoading.value) return
  formulaLoading.value = true; formulaError.value = ''; formulaResult.value = null
  try {
    const bindings = {}, manual = {}
    for (const name of selectedFormula.value.parameters) {
      if (formulaBindings.value[name]) bindings[name] = formulaBindings.value[name]
      else manual[name] = formulaInputs.value[name] ?? ''
    }
    const response = await fetch(`${API_BASE}/api/workflows/sql-formula`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({formula_id:formulaId.value,bindings,manual_inputs:manual,year:2024,region:workflowRegion.value || null})})
    const body = await response.json(); if (!response.ok) throw new Error(body.detail)
    formulaResult.value = body
  } catch (e) { formulaError.value = e.message }
  finally { formulaLoading.value = false }
}
async function calculateFormula() {
  if (!selectedFormula.value || formulaLoading.value) return
  formulaLoading.value = true; formulaError.value = ''; formulaResult.value = null
  try {
    const response = await fetch(`${API_BASE}/api/formulas/calculate`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({formula_id:formulaId.value,inputs:formulaInputs.value})})
    const body = await response.json(); if (!response.ok) throw new Error(body.detail)
    formulaResult.value = body
  } catch (e) { formulaError.value = e.message }
  finally { formulaLoading.value = false }
}
onMounted(async () => {
  loadKnowledgeDocuments()
  loadDatasets()
  try {
    const [sqlData, docData, evalData, capabilityData, schemaData, modelData] = await Promise.all([
      fetch(`${API_BASE}/api/dataset`).then(r => r.json()),
      fetch(`${API_BASE}/api/document-dataset`).then(r => r.json()),
      fetch(`${API_BASE}/api/evaluation`).then(r => r.json()),
      fetch(`${API_BASE}/api/capabilities`).then(r => r.json()),
      fetch(`${API_BASE}/api/schema`).then(r => r.json()),
      fetch(`${API_BASE}/api/model-status`).then(r => r.json()),
    ])
    datasets.value = { sql: sqlData, document: docData }; evaluation.value = evalData; capabilities.value = capabilityData; schema.value = schemaData; modelStatus.value = modelData
  } catch { /* 提问接口会单独显示连接错误，状态卡保持可选。 */ }
})
async function loadTerms() {
  try { terms.value = (await fetch(`${API_BASE}/api/terminology`).then(r => r.json())).terms || [] }
  catch { reviewStatus.value = '术语列表加载失败，请确认后端已启动。' }
}
async function reviewTerm(item, decision) {
  reviewStatus.value = '正在提交审核…'
  try {
    const target = decision === 'approved' ? (item.target || item.candidates?.[0] || '') : null
    const response = await fetch(`${API_BASE}/api/terminology/${item.id}/review`, {method:'POST',headers:{'Content-Type':'application/json','X-Admin-Token':adminToken.value},body:JSON.stringify({decision,target,reviewer:reviewer.value})})
    const body = await response.json(); if (!response.ok) throw new Error(body.detail)
    reviewStatus.value = `已${decision === 'approved' ? '批准' : decision === 'rejected' ? '拒绝' : '标记需澄清'}：${item.term}`
    await loadTerms()
  } catch (e) { reviewStatus.value = `审核失败：${e.message}` }
}
async function ask(q = question.value) {
  if (loading.value) return
  if (q.trim().length < 2 || q.length > 300) { error.value = '请输入2至300个字符的问题。'; return }
  question.value = q; loading.value = true; error.value = ''; result.value = null; quoteEvidence.value = null; quoteError.value = ''; selectedChartLabel.value = ''
  const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 90000)
  try {
    result.value = await fetch(`${API_BASE}/api/ask`, {method:'POST',signal:controller.signal,headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q,...(conversationId.value?{conversation_id:conversationId.value}:{}),...(sourceId.value?{source_id:sourceId.value}:{}),...(datasetId.value?{dataset_id:datasetId.value}:{})})}).then(async r => { if (!r.ok) throw new Error((await r.json()).detail); return r.json() })
    conversationId.value = result.value.conversation_id || ''
    trackClarification(q)
  }
  catch (e) { error.value = e.name === 'AbortError' ? '请求超过90秒，请检查后端状态后重试。' : `提问失败：${e.message}` } finally { clearTimeout(timeout); loading.value = false }
}

/* ---- 澄清死循环保护 ----
   后端 merge_pending_reply 只是把回复拼到原问题后面，歧义词仍在，
   导致点选项往往返回"一模一样的澄清"。这里检测重复，阻止用户被无限点击。 */
const lastClarifySig = ref('')
const clarifyRepeats = ref(0)
const clarifyStuck = computed(() => clarifyRepeats.value >= 1 && answerShape.value === 'clarify')
function clarificationSignature(res) {
  const pt = res?.explanation?.pending_task
  if (!pt) return ''
  const opts = (pt.options || []).map((o) => (typeof o === 'string' ? o : (o.value || o.label)))
  return `${pt.slot || ''}|${opts.join(',')}`
}
function trackClarification(asked) {
  const sig = clarificationSignature(result.value)
  if (!sig) { lastClarifySig.value = ''; clarifyRepeats.value = 0; return }
  if (sig === lastClarifySig.value && String(asked).length <= 40) clarifyRepeats.value += 1
  else clarifyRepeats.value = 0
  lastClarifySig.value = sig
}
function clearConversation() {
  conversationId.value = ''
  result.value = null
  error.value = ''
  lastClarifySig.value = ''
  clarifyRepeats.value = 0
}
async function upload(event) {
  const file = event.target.files?.[0]
  if (!file || uploading.value) return
  uploading.value = true; uploadStatus.value = '正在解析并建立索引…'
  try {
    const content = await new Promise((resolve, reject) => {
      const reader = new FileReader(); reader.onerror = reject
      reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.readAsDataURL(file)
    })
    const response = await fetch(`${API_BASE}/api/documents/import`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({filename:file.name,content_base64:content,semantic_contract_enabled:contractImport.value})})
    const body = await response.json()
    if (!response.ok) throw new Error(body.detail)
    const quality = body.quality.status === 'good' ? '质量检查通过' : `质量告警 ${body.quality.warnings.length} 项`
    const outline = body.outline.entry_count ? `识别目录/标题 ${body.outline.entry_count} 项${body.outline.irregular ? '（含不标准结构）' : ''}` : '未识别到目录'
    const tables = body.extraction?.table_candidates ? ` / ${body.extraction.table_candidates} 个表格候选` : ''
    const charts = body.extraction?.chart_candidates ? ` / ${body.extraction.chart_candidates} 个图表候选` : ''
    const extraction = body.extraction?.ocr_pages ? `OCR ${body.extraction.ocr_pages} 页 / ${body.extraction.regions} 个文本区域${tables}${charts}` : '原生文字层'
    const contract = body.semantic_contract_enabled ? ' · 已确认作为业务口径' : ' · 仅用于知识检索'
    uploadStatus.value = `已索引：${body.filename}（${body.pages} 页 · ${extraction} · ${body.complexity.level} · ${quality} · ${outline}${contract}）`
    await loadFormulas()
    await loadDocuments()
    await loadKnowledgeDocuments()
  } catch (e) { uploadStatus.value = `导入失败：${e.message}` }
  finally { uploading.value = false; event.target.value = '' }
}

/* ============================================================
   新增：答案形态判定 + 图表数据（全部从既有响应字段推导，不新增请求）
   ============================================================ */
const activeTool = ref('')          // '' | formula | evidence | terms | upload | selfcheck
const drawOpen = ref(true)
const TOOL_LOADERS = { formula: loadFormulas, evidence: loadDocuments, terms: loadTerms, datasets: loadDatasets }
function toggleTool(name) {
  activeTool.value = activeTool.value === name ? '' : name
  const loader = TOOL_LOADERS[activeTool.value]
  if (loader) loader()
}

const explanation = computed(() => result.value?.explanation || {})
const rows = computed(() => explanation.value.rows || [])

/** 后端给出的图表规格（sankey / line / donut / bar），没有则退回条形图 */
const chart = computed(() => explanation.value.chart || null)
const chartTitle = computed(() => {
  const spec = chart.value
  if (!spec) return ''
  if (spec.type === 'sankey') return `流向：${spec.source_label} → ${spec.target_label}`
  if (spec.type === 'line') return `趋势（按${spec.axis_label}）`
  if (spec.type === 'donut') return '构成占比'
  return '可视化（条形）'
})

const answerShape = computed(() => {
  const r = result.value
  if (!r) return ''
  if (r.mode === 'clarification') return 'clarify'
  if (r.mode === 'calculation') return 'calc'
  if (r.mode === 'hybrid') return 'hybrid'
  if (r.mode === 'document') return 'document'
  if (r.mode === 'unsupported') return 'unsupported'
  if (r.mode === 'data') {
    if (!rows.value.length) return 'boundary'
    return Object.keys(rows.value[0]).length === 1 ? 'scalar' : 'ranking'
  }
  return 'boundary'
})

/** 标量值（rows 只有一列时） */
const scalar = computed(() => {
  if (!rows.value.length) return null
  const cols = Object.keys(rows.value[0])
  if (cols.length !== 1) return null
  const v = rows.value[0][cols[0]]
  const n = Number(v)
  return { raw: v, num: Number.isFinite(n) ? n.toFixed(2) : String(v) }
})

/** 排名/对比图的 {label, value} */
const barRows = computed(() => {
  if (!rows.value.length) return []
  const cols = Object.keys(rows.value[0])
  const numeric = [...cols].reverse().find((c) => rows.value[0][c] !== null
    && rows.value[0][c] !== '' && Number.isFinite(Number(rows.value[0][c])))
  if (!numeric) return []
  const labelCol = cols.find((c) => c !== numeric)
  return rows.value.map((r) => ({
    label: labelCol ? String(r[labelCol] ?? '—') : '—',
    value: Number(r[numeric]) || 0,
  }))
})
const selectedChartLabel = ref('')
function selectChartLabel(label) {
  selectedChartLabel.value = selectedChartLabel.value === label ? '' : label
}

/** 计算模式的构成段：证明 各部分相加 = 总数 */
const composition = computed(() => {
  const f = explanation.value.formula
  if (!f || !f.inputs) return null
  const entries = Object.entries(f.inputs)
    .map(([k, v]) => ({ label: k, value: Number(v) }))
    .filter((e) => Number.isFinite(e.value))
  if (entries.length < 2) return null
  const net = Number(f.result)
  const gross = Math.max(...entries.map((e) => e.value))
  const deductions = entries.filter((e) => e.value !== gross)
  const segments = [{ label: '净额', value: Number.isFinite(net) ? net : 0, color: 'linear-gradient(90deg, var(--chart-1a), var(--chart-1b))' }]
  for (const d of deductions) segments.push({ ...d, color: 'linear-gradient(90deg, var(--chart-3a), var(--chart-3b))' })
  return { segments, total: gross, unit: f.unit || '' }
})

/** 本次 SQL 真正用到的表（按出现顺序），用于"表定位路径"只画真实路径 */
const sqlTables = computed(() => {
  const sql = String(explanation.value.sql || '')
  if (!sql) return []
  const found = []
  const pattern = /\b(?:from|join)\s+"?([A-Za-z_][\w]*)"?/gi
  let match
  while ((match = pattern.exec(sql)) !== null) {
    const name = match[1]
    if (name && !found.includes(name)) found.push(name)
  }
  return found
})

/** Schema 表定位图：同时支持「规则路径（schema_links）」与「开放路径（schema_retrieval）」 */
const schemaTables = computed(() => {
  const links = explanation.value.schema_links || []
  const sr = explanation.value.schema_retrieval
  const hitMap = new Map()          // 表名 -> Set(字段名)
  const addHit = (table, column) => {
    if (!table) return
    if (!hitMap.has(table)) hitMap.set(table, new Set())
    if (column) hitMap.get(table).add(column)
  }
  for (const link of links) {
    const hits = String(link.field || '').match(/[A-Za-z_][\w]*\.[A-Za-z_][\w]*/g) || []
    for (const h of hits) {
      const [t, c] = h.split('.')
      addHit(t, c)
    }
  }
  const candidates = (sr?.candidates || []).map((c) => c.table || c.name).filter(Boolean)
  const catalog = new Map((schema.value?.tables || []).map((t) => [t.name, t]))
  // 关键：优先只画本次 SQL 真正用到的表，避免把两套数据源（Chinook + 本地样例）混在一张图里。
  const actual = sqlTables.value
  const ordered = actual.length
    ? actual.slice(0, 6)
    : [...new Set([...hitMap.keys(), ...candidates])].slice(0, 6)
  return ordered.map((name) => {
    const meta = catalog.get(name)
    const hitCols = [...(hitMap.get(name) || [])]
    const colNames = (hitCols.length ? hitCols : (meta?.columns || []).map((c) => c.name)).slice(0, 2)
    return {
      name,
      columns: colNames.map((cn) => {
        const col = (meta?.columns || []).find((c) => c.name === cn)
        return { name: cn, meaning: col?.meaning, hit: true }
      }),
    }
  })
})
const schemaEdges = computed(() => {
  const rels = schema?.value?.relationships || []
  const names = new Set(schemaTables.value.map((t) => t.name))
  const out = []
  for (const rel of rels) {
    const from = String(rel.from || '').split('.')[0]
    const to = String(rel.to || '').split('.')[0]
    if (names.has(from) && names.has(to)) {
      out.push({ from, to, label: String(rel.from || '').split('.')[1] || '' })
    }
  }
  return out
})
const schemaPath = computed(() => schemaTables.value.map((t) => t.name))

const sources = computed(() => explanation.value.sources || [])
/** 跨源检索带入的实体（原「查询结果带入检索」） */
const crossEntities = computed(() => explanation.value.cross_source_retrieval?.entities || [])
/** 带章节路径的来源（原「引用章节」） */
const sectionPaths = computed(() =>
  (explanation.value.sources || []).filter((s) => s.section_path?.length))
/** 带证据角色风险提示的来源 */
const qualificationWarnings = computed(() =>
  (explanation.value.sources || []).filter((s) => s.evidence_qualification?.warnings?.length))
const traceLine = computed(() => {
  const t = explanation.value.trace
  if (!t) return ''
  return `追踪号 ${t.trace_id} · 总耗时 ${t.stages_ms?.total ?? '—'} ms`
})
const EXAMPLES = ['客户数量是多少？', '各国家销售额排名', '音乐商店总销售额是多少？',
  '加拿大客户数量是多少？', '那第二名呢？', '销售额的统计口径是什么？']

/* ============================================================
   答案来源（evidence_bundle）—— 赛题要求的原始数据与位置、计算过程、引用原文
   ============================================================ */
const evidenceBundle = computed(() => explanation.value.evidence_bundle || null)
const dataEvidence = computed(() => evidenceBundle.value?.data_evidence || null)
const sourceRecords = computed(() => dataEvidence.value?.source_records || null)
const sourceRecordColumns = computed(() =>
  Object.keys(sourceRecords.value?.records?.[0] || {}))
/** 聚合类答案没有 source_records，但会有 result_rows —— 也要展示 */
const resultRows = computed(() => {
  if (sourceRecords.value) return []
  return (dataEvidence.value?.result_rows || []).slice(0, 50)
})
const resultRowColumns = computed(() => Object.keys(resultRows.value[0] || {}))
const documentEvidence = computed(() => evidenceBundle.value?.document_evidence || [])
const calcEvidence = computed(() => evidenceBundle.value?.calculation || null)
const limitations = computed(() => evidenceBundle.value?.limitations || [])

/** 后端 evidence_bundle 缺失时只展示真实执行记录；候选 Schema 不能冒充证据。 */
const fallbackProvenance = computed(() => {
  const ex = explanation.value
  const rawRows = ex.rows || []
  const hasSomething = rawRows.length || ex.sql || ex.data_source
    || (ex.sources || []).length
  if (!hasSomething) return null
  return {
    dataSource: ex.data_source || '当前查询数据库',
    tables: ex.used_tables || [],
    fields: ex.used_fields || [],
    sql: ex.sql || '',
    params: ex.params || {},
    rows: rawRows.slice(0, 20),
    columns: Object.keys(rawRows[0] || {}),
    rowCount: rawRows.length,
    sources: (ex.sources || []).slice(0, 3),
    limitations: ex.limitations || [],
  }
})
const hasProvenance = computed(() =>
  !!(dataEvidence.value || documentEvidence.value.length || calcEvidence.value))
/** 真正渲染的条件：证据包有内容，或用原始字段兜底 */
const showProvenance = computed(() =>
  !!(hasProvenance.value || fallbackProvenance.value))
const usingFallback = computed(() =>
  !hasProvenance.value && !!fallbackProvenance.value)
/** 后端未返回任何可追溯信息时的告警（通常是旧服务仍在运行） */
const provenanceMissing = computed(() =>
  !!result.value && result.value.mode !== 'clarification' && !showProvenance.value)

/** 语义拆解（question_understanding） */
const SEMANTIC_LABELS = {
  metric: '指标', dimension: '维度', filter: '筛选', time: '时间',
  operation: '操作', entity: '对象', limit: '数量', comparison: '对比',
}
const semanticSlots = computed(() =>
  Object.entries(explanation.value.question_understanding || {})
    .filter(([, v]) => v !== null && v !== undefined && v !== '' &&
      !(Array.isArray(v) && v.length === 0))
    .map(([key, value]) => ({
      key,
      label: SEMANTIC_LABELS[key] || key,
      value: Array.isArray(value) ? value.join(' / ') : String(value),
    })))

/** 主界面展示的“系统已理解条件”，包含多轮澄清中已绑定的槽位。 */
const understoodConditions = computed(() => {
  const out = semanticSlots.value.map(item => ({ ...item, source: '解析' }))
  const resolved = explanation.value.context?.pending_task_resolved?.resolved_slots
    || explanation.value.pending_task?.resolved_slots || {}
  for (const [key, item] of Object.entries(resolved)) {
    if (!out.some(existing => existing.key === key)) {
      out.push({ key, label: SEMANTIC_LABELS[key] || '已确认', value: item.label || item.value, source: '用户确认' })
    }
  }
  return out
})

const linkedSourceRecords = computed(() => {
  const records = sourceRecords.value?.records || []
  if (!selectedChartLabel.value) return records
  const matched = records.filter(row => Object.values(row).some(value => String(value) === selectedChartLabel.value))
  return matched.length ? matched : records
})
const linkedRecordColumns = computed(() => Object.keys(linkedSourceRecords.value[0] || {}))

/** 语义校验逐项明细 */
const semanticChecks = computed(() => explanation.value.semantic_validation?.checks || [])

/* ============================================================
   数据集导入（/api/datasets）—— 与主库隔离，只读挂载
   ============================================================ */
const datasetsList = ref([])
const datasetStatus = ref('')
const datasetUploading = ref(false)
const datasetTableName = ref('')
const datasetId = ref('')
const datasetError = ref('')
async function loadDatasets() {
  datasetError.value = ''
  try {
    const response = await fetch(`${API_BASE}/api/datasets`)
    if (!response.ok) throw new Error('数据源列表加载失败')
    const body = await response.json()
    datasetsList.value = body.datasets || []
  } catch (e) {
    datasetError.value = e.message
  }
}
async function importDataset(event) {
  const file = event.target.files?.[0]
  if (!file || datasetUploading.value) return
  datasetUploading.value = true
  datasetStatus.value = '正在校验并写入独立只读数据源…'
  try {
    const content = await new Promise((resolve, reject) => {
      const reader = new FileReader()
      reader.onerror = reject
      reader.onload = () => resolve(String(reader.result).split(',')[1])
      reader.readAsDataURL(file)
    })
    const response = await fetch(`${API_BASE}/api/datasets/import`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        filename: file.name,
        content_base64: content,
        ...(datasetTableName.value.trim() ? { table_name: datasetTableName.value.trim() } : {}),
      }),
    })
    const body = await response.json()
    if (!response.ok) throw new Error(body.detail)
    datasetStatus.value = `已导入 ${body.filename} → 表 ${body.table}（${body.rows} 行 · ${(body.columns || []).length} 列）· 主数据库未被修改`
    datasetId.value = body.id
    await loadDatasets()
  } catch (e) {
    datasetStatus.value = `导入失败：${e.message}`
  } finally {
    datasetUploading.value = false
    event.target.value = ''
  }
}
async function removeDataset(item) {
  if (!window.confirm(`确定删除数据源「${item.filename}」？`)) return
  try {
    const response = await fetch(`${API_BASE}/api/datasets/${item.id}`, { method: 'DELETE' })
    const body = await response.json()
    if (!response.ok) throw new Error(body.detail)
    if (datasetId.value === item.id) datasetId.value = ''
    datasetStatus.value = `已删除数据源：${item.filename}`
    await loadDatasets()
  } catch (e) {
    datasetStatus.value = `删除失败：${e.message}`
  }
}
/** 顶栏「刷新」：同时刷新知识文档与数据集列表 */
function refreshSources() {
  loadKnowledgeDocuments()
  loadDatasets()
}
</script>

<template>
<div class="shell" :class="{ 'no-drawer': !drawOpen }" :style="shellStyle">
  <!-- ================= 顶栏 ================= -->
  <header class="topbar">
    <div class="brand">DataPilot<small>可解释精准问数</small></div>
    <div class="scope">
      <label for="qsrc">提问范围</label>
      <select id="qsrc" v-model="sourceId" @change="resetDocumentScope" :disabled="loading">
        <option value="">自动路由：数据或全部文档</option>
        <option v-for="doc in knowledgeDocuments" :key="doc.id" :value="doc.id">
          {{ doc.document }} · {{ doc.dataset }}
        </option>
      </select>
      <label for="qds" style="margin-left:6px">数据集</label>
      <select id="qds" v-model="datasetId" :disabled="loading" :title="datasetsList.length ? '' : '尚未导入数据集'">
        <option value="">不使用上传数据</option>
        <option v-for="item in datasetsList" :key="item.id" :value="item.id">
          {{ item.filename }} → {{ item.table }}
        </option>
      </select>
      <button class="linkbtn" @click="refreshSources" :disabled="loading">刷新</button>
    </div>
    <div class="modelchip" v-if="modelStatus">
      <span class="dot" :class="{ off: !modelStatus.ready }"></span>
      {{ modelStatus.ready ? modelStatus.model : '离线受控模式' }}
    </div>
    <button class="linkbtn" @click="drawOpen = !drawOpen">{{ drawOpen ? '隐藏详情 ›' : '‹ 显示详情' }}</button>
  </header>

  <!-- ================= 左栏 ================= -->
  <div class="splitter" :style="{ left: (sideWidth - 3) + 'px' }"
           title="拖动调整侧栏宽度，双击复位"
           @pointerdown="beginDrag('side', $event)" @dblclick="resetWidths"></div>
    <aside class="side">
    <p class="side-h">数据源</p>
    <div class="side-item sel">
      结构化 · Chinook
      <small v-if="datasets">{{ datasets.sql?.counts?.Invoice }} 订单 · {{ datasets.sql?.counts?.Track }} 曲目</small>
    </div>
    <div class="side-item">
      文档 · OHR-Bench
      <small v-if="datasets">{{ datasets.document?.sample_rows }} 页样本 · {{ datasets.document?.domains?.length }} 领域</small>
    </div>

    <p class="side-h" style="margin-top:16px">工具</p>
    <button class="side-btn" :class="{ on: activeTool === 'upload' }" @click="toggleTool('upload')">上传知识文档</button>
    <button class="side-btn" :class="{ on: activeTool === 'datasets' }" @click="toggleTool('datasets')">导入可查询数据源</button>
    <button class="side-btn" :class="{ on: activeTool === 'formula' }" @click="toggleTool('formula')">按文档公式计算</button>
    <button class="side-btn" :class="{ on: activeTool === 'evidence' }" @click="toggleTool('evidence')">核对上传原文</button>
    <button class="side-btn" :class="{ on: activeTool === 'terms' }" @click="toggleTool('terms')">术语审核</button>
    <button class="side-btn" :class="{ on: activeTool === 'selfcheck' }" @click="toggleTool('selfcheck')">系统自检</button>
    <button v-if="conversationId" class="side-btn reset" @click="conversationId='';result=null;error=''">开始新会话</button>
  </aside>

  <!-- ================= 主区 ================= -->
  <main class="main">
    <!-- 工具面板（点开才出现，替代原来挡在首屏的三个 admin panel） -->
    <section v-if="activeTool" class="card toolpanel">
      <div class="tp-head">
        <h3>{{ { upload:'上传知识文档', datasets:'导入可查询数据源', formula:'按文档公式计算', evidence:'核对上传原文', terms:'术语审核', selfcheck:'系统自检' }[activeTool] }}</h3>
        <button class="linkbtn" @click="activeTool = ''">收起</button>
      </div>

      <!-- 上传 -->
      <template v-if="activeTool === 'upload'">
        <p class="hint">支持文本、扫描/文本型 PDF、PNG/JPG 图片；最大 10 MB / 100 页。只有勾选「可信业务口径文档」才会改变指标定义。</p>
        <div class="row">
          <label class="check"><input type="checkbox" v-model="contractImport" :disabled="uploading" />这是可信业务口径文档</label>
          <label class="btn ghost filebtn">
            {{ uploading ? '处理中…' : '选择文件' }}
            <input type="file" accept=".txt,.md,.csv,.json,.html,.pdf,.png,.jpg,.jpeg,.bmp,.tif,.tiff,.webp" @change="upload" :disabled="uploading" />
          </label>
        </div>
        <p v-if="uploadStatus" class="hint">{{ uploadStatus }}</p>
      </template>

      <!-- 数据集导入 -->
      <template v-if="activeTool === 'datasets'">
        <p class="hint">
          上传 CSV / XLSX / JSON / TSV，写入<b>独立 SQLite 文件并以只读方式挂载</b>，主数据库不受影响。
          最多 10 MB、5 万行。导入后在上方「数据集」下拉里选中，即可与官方库联动提问。
        </p>
        <div class="row">
          <label class="hint">目标表名（可选）
            <input v-model="datasetTableName" placeholder="留空则按文件名生成" maxlength="64" style="width:180px;margin-left:8px" />
          </label>
          <label class="btn ghost filebtn">
            {{ datasetUploading ? '处理中…' : '选择数据文件' }}
            <input type="file" accept=".csv,.tsv,.txt,.json,.xlsx,.xls" @change="importDataset" :disabled="datasetUploading" />
          </label>
        </div>
        <p v-if="datasetStatus" class="hint"><b>{{ datasetStatus }}</b></p>
        <p v-if="datasetError" class="errline">{{ datasetError }}</p>

        <div class="divider"></div>
        <p class="hint">当前已导入数据源（{{ datasetsList.length }}）</p>
        <div v-for="item in datasetsList" :key="item.id" class="dsitem">
          <div class="dsmeta">
            <b>{{ item.filename }}</b>
            <small>
              表 {{ item.table }} · {{ item.rows }} 行 · {{ (item.columns || []).length }} 列
              <template v-if="item.isolation"> · {{ item.isolation }}</template>
            </small>
            <small class="dshash">SHA256 {{ item.sha256 }}</small>
          </div>
          <button class="btn ghost" @click="datasetId = item.id" :disabled="datasetId === item.id">
            {{ datasetId === item.id ? '本次已启用' : '本次使用' }}
          </button>
          <button class="btn bad" @click="removeDataset(item)">删除</button>
        </div>
        <p v-if="!datasetsList.length" class="hint">还没有导入任何数据源。</p>
        <p class="note">主数据库不会被修改；删除只影响上传副本。</p>
      </template>

      <!-- 公式 -->
      <template v-if="activeTool === 'formula'">
        <p class="hint">选择从文档明确等式识别的公式，核对原文与单位后填写参数。</p>
        <select v-model="formulaId" @change="resetFormula" aria-label="选择文档公式">
          <option value="">请选择公式</option>
          <option v-for="item in formulaList" :key="item.id" :value="item.id">{{ item.name }} · {{ item.document }} · 第 {{ item.page }} 页</option>
        </select>
        <template v-if="selectedFormula">
          <p class="hint">{{ selectedFormula.original_text }}</p>
          <div class="fields">
            <label v-for="name in selectedFormula.parameters" :key="name">
              {{ name }}<input v-model="formulaInputs[name]" inputmode="decimal" :aria-label="name" placeholder="输入数值" />
            </label>
          </div>
          <button class="btn" @click="calculateFormula" :disabled="formulaLoading">{{ formulaLoading ? '计算中…' : '代入计算' }}</button>
          <p v-if="formulaResult" class="hint">结果：{{ formulaResult.result }} · 来源：{{ formulaResult.formula.document }} 第 {{ formulaResult.formula.page }} 页。{{ formulaResult.explanation }}</p>

          <div class="divider"></div>
          <p class="hint"><b>从数据库取数后按原文计算</b>：确认每个参数对应的指标；未映射参数使用上方手工值。</p>
          <label class="hint">2024 年范围
            <select v-model="workflowRegion" aria-label="公式取数区域">
              <option value="">全部区域</option>
              <option v-for="region in ['华东','华南','华北']" :key="region">{{ region }}</option>
            </select>
          </label>
          <div class="fields">
            <label v-for="name in selectedFormula.parameters" :key="`b-${name}`">
              {{ name }}
              <select v-model="formulaBindings[name]" :aria-label="`${name}数据库指标`">
                <option value="">使用手工值</option>
                <option v-for="metric in formulaMetrics" :key="metric.id" :value="metric.id">{{ metric.label }}（{{ metric.unit }}）</option>
              </select>
            </label>
          </div>
          <button class="btn" @click="calculateFromDatabase" :disabled="formulaLoading">确认映射并取数计算</button>
          <details v-if="formulaResult?.workflow" class="fold">
            <summary>查看取数、参数绑定和计算链路</summary>
            <p class="hint">数据来源：{{ formulaResult.source }}</p>
            <pre>{{ formulaResult.sql }}</pre>
          </details>
        </template>
        <p v-if="formulaError" class="errline">{{ formulaError }}</p>
      </template>

      <!-- 核对原文 -->
      <template v-if="activeTool === 'evidence'">
        <p class="hint">查看文字与 OCR 坐标，下载已校验哈希的原文件。</p>
        <select v-model="evidenceDocumentId" @change="evidencePageNumber=1;evidencePage=null" aria-label="选择待核对文档">
          <option value="">请选择上传文档</option>
          <option v-for="doc in uploadedDocuments.filter(i => i.page_count)" :key="doc.id" :value="doc.id">{{ doc.filename }} · {{ doc.page_count }}页</option>
        </select>
        <div class="row">
          <label class="hint">页码<input v-model.number="evidencePageNumber" type="number" min="1" max="100" aria-label="证据页码" style="width:74px;margin-left:8px" /></label>
          <button class="btn ghost" @click="viewEvidencePage">查看本页</button>
        </div>
        <template v-if="evidencePage">
          <p class="hint">{{ evidencePage.filename }} · 第{{ evidencePage.page }}页 / {{ evidencePage.total_pages }}页 · {{ evidencePage.ocr ? 'OCR识别文字' : '原生文字' }}</p>
          <a :href="`${API_BASE}/api/documents/${evidenceDocumentId}/original`" download class="linkbtn">下载原文件核对</a>
          <p class="hint">原文 SHA256：{{ evidencePage.sha256 }}</p>
          <input v-model="evidenceNeedle" maxlength="120" placeholder="输入引用文字以高亮核对" aria-label="原文高亮文字" />
          <pre><template v-for="(segment,index) in highlightedEvidence" :key="index"><mark v-if="segment.hit">{{ segment.text }}</mark><template v-else>{{ segment.text }}</template></template></pre>
        </template>
        <p v-if="evidenceError" class="errline">{{ evidenceError }}</p>
      </template>

      <!-- 术语审核 -->
      <template v-if="activeTool === 'terms'">
        <p class="hint">待审核术语只有批准后才参与 Schema Linking。令牌只保存在当前页面内存中。</p>
        <div class="row">
          <input v-model="adminToken" type="password" placeholder="DATAPILOT_ADMIN_TOKEN" />
          <input v-model="reviewer" placeholder="审核人" style="max-width:120px" />
        </div>
        <div v-for="item in terms.filter(x => x.status === 'pending')" :key="item.id" class="term">
          <div>
            <b>{{ item.term }}</b>
            <small>{{ item.context }} · 候选：{{ item.candidates?.join(' / ') }}</small>
          </div>
          <input v-model="item.target" placeholder="映射目标" />
          <button class="btn ok" @click="reviewTerm(item,'approved')">批准</button>
          <button class="btn bad" @click="reviewTerm(item,'rejected')">拒绝</button>
          <button class="btn warn" @click="reviewTerm(item,'clarify')">需澄清</button>
        </div>
        <p v-if="!terms.some(x => x.status === 'pending')" class="hint">当前没有待审核术语。</p>
        <p v-if="reviewStatus" class="hint"><b>{{ reviewStatus }}</b></p>
      </template>

      <!-- 自检 -->
      <template v-if="activeTool === 'selfcheck'">
        <div class="selfgrid" v-if="datasets">
          <div><b>结构化数据</b><span>{{ datasets.sql?.source }}</span></div>
          <div><b>文档样本</b><span>{{ datasets.document?.sample_rows }} 页 · {{ datasets.document?.domains?.length }} 领域</span></div>
          <div v-if="evaluation"><b>固定案例回归</b><span>SQL {{ evaluation.nl2sql?.passed }}/{{ evaluation.nl2sql?.total }} · 文档 {{ evaluation.rag?.passed }}/{{ evaluation.rag?.total }}</span></div>
        </div>
        <p class="hint">以上是公开固定案例的回归结果，**不代表**未知问题准确率或回答忠实度。</p>
        <details v-if="capabilities" class="fold">
          <summary>查看当前能力边界（已实现 / 尚未实现）</summary>
          <div class="caps">
            <section><b>已稳定实现</b><ul><li v-for="i in capabilities.stable" :key="i">{{ i }}</li></ul></section>
            <section><b>尚未实现</b><ul><li v-for="i in capabilities.not_implemented" :key="i">{{ i }}</li></ul></section>
          </div>
        </details>
      </template>
    </section>

    <!-- 提问区 -->
    <div class="askrow">
      <input
        v-model="question"
        @keyup.enter="ask()"
        aria-label="问题" minlength="2" maxlength="300"
        placeholder="用一句话问数据或文档，例如：各国家销售额排名"
      />
      <button class="btn" @click="ask()" :disabled="loading">{{ loading ? '分析中…' : '提问' }}</button>
    </div>
    <details class="examples">
      <summary>试试这样问</summary>
      <div class="chips">
        <button v-for="q in EXAMPLES" :key="q" class="chip-btn" @click="ask(q)">{{ q }}</button>
      </div>
    </details>
    <p v-if="documentListError" class="errline">{{ documentListError }}</p>

    <p v-if="error" class="error">{{ error }}</p>

    <!-- ============ 空态引导卡（暖色玻璃风格） ============ -->
    <section v-if="!result && !loading && !error" class="card empty-hero">
      <p class="kicker">开始提问</p>
      <h2 class="hero-title">直接用业务话问，<br />结论、SQL 与来源一起给你</h2>
      <p class="hero-sub">支持结构化问数、文档问答、扫描件表格识别；答不了会说清楚为什么。</p>
      <div class="hero-chips">
        <button v-for="q in EXAMPLES.slice(0, 5)" :key="'hero-' + q" class="chip-btn" @click="ask(q)">{{ q }}</button>
      </div>
      <div class="hero-meta">
        <span class="hero-dot"></span>离线可运行 · 规则路径 p50 12~41ms · 369 项自动化测试
      </div>
    </section>

    <!-- ================= 结果卡 ================= -->
    <section v-if="result" class="card result">
      <div v-if="understoodConditions.length" class="understanding-strip">
        <div>
          <p class="understanding-title">系统已理解</p>
          <p class="understanding-note">这些条件共同决定本次查询；“用户确认”来自上一轮澄清选择。</p>
        </div>
        <div class="understanding-tags">
          <span v-for="item in understoodConditions" :key="`${item.key}-${item.value}`" class="understanding-tag">
            <small>{{ item.label }}</small>{{ item.value }}<em v-if="item.source === '用户确认'">已确认</em>
          </span>
        </div>
      </div>

      <!-- ① 澄清：向导式点选 -->
      <template v-if="answerShape === 'clarify'">
        <p class="kicker">{{ explanation.pending_task?.slot === 'preference_metric' ? '需要你确认口径' : '需要补充条件' }}</p>
        <h2 class="headline">{{ result.answer }}</h2>
        <div v-if="clarifyStuck" class="stuckbox">
          <p class="stuck-t">点选无法消解这个歧义（已重复 {{ clarifyRepeats }} 次）</p>
          <p class="stuck-d">
            后端只是把你的选择拼回原问题，原来的歧义词（如「听众」）仍在句子里，所以每次都会问同样的问题。
            请换一种完整的问法，例如「客户数量是多少」「订单数量是多少」，或直接提供明确的指标名。
          </p>
        </div>
        <div v-else-if="clarificationOptions.length" class="wiz-options">
          <button
            v-for="option in clarificationOptions"
            :key="typeof option === 'string' ? option : option.value"
            class="opt"
            @click="ask(typeof option === 'string' ? option : option.label)"
            :disabled="loading"
          >
            {{ typeof option === 'string' ? option : option.label }}
          </button>
        </div>
        <div class="wiz-actions">
          <button class="btn ghost" @click="ask('取消')" :disabled="loading">取消本次查询</button>
          <button v-if="clarifyStuck" class="btn ghost" @click="clearConversation">开始新会话</button>
        </div>
        <p v-if="explanation.reason" class="note">澄清原因：{{ explanation.reason }}</p>
        <p v-if="explanation.pending_task?.status || explanation.pending_task?.slot" class="note">
          任务状态：{{ explanation.pending_task.status || 'waiting_for_clarification' }}
          <template v-if="explanation.pending_task.slot"> · 待补字段 {{ explanation.pending_task.slot }}</template>
          <template v-if="explanation.pending_task.requested_history_distance">
            · 需要回看 {{ explanation.pending_task.requested_history_distance }} 轮
          </template>
        </p>
        <p v-if="explanation.pending_task?.original_question" class="note">
          已悬挂原问题：{{ explanation.pending_task.original_question }}
        </p>
        <p class="note">选一个即可继续；也可以直接在输入框补充条件，系统会保留原问题。</p>
      </template>

      <!-- ② 边界：中性卡片，不用红色报错 -->
      <template v-else-if="answerShape === 'unsupported'">
        <p class="kicker">能力边界</p>
        <div class="warnbox">
          <p class="warn-t">{{ result.answer }}</p>
        </div>
        <p class="note">这是刻意保留的能力边界，不是故障：系统不会用不确定的内容充数。</p>
      </template>

      <!-- ② 边界：中性卡片，不用红色报错 -->
      <template v-else-if="answerShape === 'boundary'">
        <p class="kicker">数据边界</p>
        <div class="warnbox">
          <p class="warn-t">{{ result.answer }}</p>
        </div>
        <p class="note">这不是报错，是当前数据范围内没有这项内容。</p>
      </template>

      <!-- ③ 计算结果 -->
      <template v-else-if="answerShape === 'calc'">
        <p class="kicker">结论</p>
        <p class="kpi">
          {{ explanation.formula?.result ?? '—' }}<small>{{ explanation.formula?.unit || '' }}</small>
        </p>
        <p class="sub">{{ result.answer }}</p>
        <div class="divider"></div>
        <div class="kv"><span>公式</span><b class="soft">{{ explanation.formula?.formula?.expression || '—' }}</b></div>
        <div class="kv"><span>代入</span><b class="soft">{{ JSON.stringify(explanation.formula?.inputs || {}) }}</b></div>
        <div class="kv" v-if="explanation.formula?.precision"><span>精度</span><b class="soft">{{ explanation.formula.precision }}</b></div>
        <template v-if="composition">
          <p class="chart-title">计算构成</p>
          <CompositionBar :segments="composition.segments" :total="composition.total" :unit="composition.unit" />
        </template>
      </template>

      <!-- ④ 混合回答 -->
      <template v-else-if="answerShape === 'hybrid'">
        <p class="kicker">结论</p>
        <p class="kpi">{{ scalar?.num ?? '—' }}<small>{{ explanation.data_source || '' }}</small></p>
        <p class="sub">{{ result.answer }}</p>
        <div class="divider"></div>
        <div class="twocol">
          <div class="srcbox">
            <p class="src-h data">数据来源</p>
            <p class="src-v">{{ explanation.data_source || '未知' }}</p>
            <div class="kv" v-for="col in resultColumns" :key="col">
              <span>{{ col }}</span><b>{{ rows[0]?.[col] }}</b>
            </div>
            <details class="fold" v-if="explanation.sql"><summary>查看 SQL</summary><pre>{{ explanation.sql }}</pre></details>
          </div>
          <div class="srcbox">
            <p class="src-h doc">依据文档</p>
            <template v-for="s in sources.slice(0, 2)" :key="`${s.document}-${s.page}-${s.chunk}`">
              <p class="src-v">{{ s.document }}<template v-if="s.page"> · 第 {{ s.page }} 页</template></p>
              <p class="quote-text">{{ s.snippet }}</p>
            </template>
            <p v-if="!sources.length" class="src-v">本次未引用文档</p>
          </div>
        </div>
      </template>

      <!-- ⑤ 文档问答：文字为主 -->
      <template v-else-if="answerShape === 'document'">
        <p class="kicker">结论</p>
        <h2 class="headline">{{ result.answer }}</h2>
        <div v-if="sources.length" class="quotes">
          <div v-for="s in sources.slice(0, 3)" :key="`${s.document}-${s.page}-${s.chunk}`" class="quote">
            <p class="quote-where">
              {{ s.document }}<template v-if="s.dataset"> · {{ s.dataset }}</template>
              <template v-if="s.page"> · 第 {{ s.page }} 页</template>
              <template v-if="s.chunk"> · 文本块 {{ s.chunk }}</template>
            </p>
            <p class="quote-text">{{ s.snippet }}</p>
          </div>
        </div>
        <p v-if="explanation.generation?.insufficient" class="warnbox">模型判断证据不足，请补充文档或调整问题。</p>
      </template>

      <!-- ⑥ 标量 -->
      <template v-else-if="answerShape === 'scalar'">
        <p class="kicker">结论</p>
        <p class="kpi">{{ scalar?.num }}<small>{{ explanation.data_source || '' }}</small></p>
        <p class="sub">{{ result.answer }}</p>
      </template>

      <!-- ⑦ 排名 / 对比 -->
      <template v-else>
        <p class="kicker">结论</p>
        <h2 class="headline">{{ result.answer }}</h2>
        <p class="sub">{{ explanation.data_source || '' }} · 返回 {{ rows.length }} 条</p>
        <template v-if="chart || barRows.length">
          <p class="chart-title">{{ chartTitle || '可视化（条形）' }}</p>
          <SankeyChart
            v-if="chart && chart.type === 'sankey'"
            :nodes="chart.nodes"
            :links="chart.links"
            :source-label="chart.source_label"
            :target-label="chart.target_label"
            :unit="chart.unit"
            :note="chart.note"
          />
          <LineChart
            v-else-if="chart && chart.type === 'line'"
            :points="chart.points"
            :unit="chart.unit"
            :axis-label="chart.axis_label"
            :value-label="chart.value_label"
          />
          <DonutChart
            v-else-if="chart && chart.type === 'donut'"
            :segments="chart.segments"
            :unit="chart.unit"
          />
          <BarChart
            v-else
            :rows="(chart && chart.rows) || barRows"
            :max-rows="12"
            :unit="(chart && chart.unit) || ''"
            :selected-label="selectedChartLabel"
            @select="selectChartLabel"
          />
          <p v-if="chart && chart.note && chart.type !== 'bar'" class="chart-help">{{ chart.note }}</p>
          <p v-else-if="!chart || chart.type === 'bar'" class="chart-help">
            点击条目可联动查看相关原始记录
            <template v-if="selectedChartLabel"> · 当前选择：<b>{{ selectedChartLabel }}</b></template>
          </p>
        </template>
        <div v-if="resultColumns.length" class="tablewrap">
          <table>
            <thead><tr><th v-for="col in resultColumns" :key="col">{{ col }}</th></tr></thead>
            <tbody>
              <tr v-for="(row, index) in rows.slice(0, 20)" :key="index">
                <td v-for="col in resultColumns" :key="col">{{ row[col] }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>

      <!-- ===== 答案来源（赛题要求：原始数据及在表中的位置 / 计算过程 / 引用原文） ===== -->
      <p v-if="provenanceMissing" class="provmissing">
        当前后端没有返回任何可追溯信息，通常是旧服务仍在运行。请用桌面「启动DataPilot-v3」重新启动后再提问。
      </p>
      <section v-if="showProvenance" class="provenance">
        <h3 class="prov-title">
          答案来源
          <small v-if="evidenceBundle?.version && !usingFallback">证据包 v{{ evidenceBundle.version }}</small>
          <small v-else-if="usingFallback">由执行记录整理</small>
        </h3>

        <div v-if="(dataEvidence || fallbackProvenance) && (documentEvidence.length || sources.length)" class="evidence-bridge">
          <div class="bridge-side data-side">
            <p class="bridge-label">数据事实</p>
            <b>{{ dataEvidence?.data_source || fallbackProvenance?.dataSource }}</b>
            <span>{{ (dataEvidence?.result_row_count ?? fallbackProvenance?.rowCount ?? 0) }} 条结果用于回答</span>
          </div>
          <div class="bridge-arrow"><span>业务口径指导计算</span>→</div>
          <div class="bridge-side doc-side">
            <p class="bridge-label">业务文档原文</p>
            <b>{{ documentEvidence[0]?.document || sources[0]?.document }}</b>
            <span>{{ documentEvidence[0]?.quote || sources[0]?.snippet }}</span>
          </div>
        </div>

        <!-- 数据证据 -->
        <div v-if="dataEvidence" class="prov-block">
          <p class="prov-head">
            数据来源：{{ dataEvidence.data_source || '当前查询数据库' }}
            <template v-if="dataEvidence.tables?.length"> · 表：{{ dataEvidence.tables.join('、') }}</template>
          </p>
          <p v-if="dataEvidence.record_disclosure" class="prov-line">{{ dataEvidence.record_disclosure }}</p>
          <p v-if="dataEvidence.fields?.length" class="prov-line">
            涉及字段：<span v-for="f in dataEvidence.fields" :key="f" class="pill">{{ f }}</span>
          </p>
          <template v-if="sourceRecords">
            <p class="prov-line">
              实际命中 <b>{{ sourceRecords.total_matching_records }}</b> 条原始记录，显示
              <b>{{ sourceRecords.shown_records }}</b> 条；主键
              <code>{{ sourceRecords.primary_key }}</code>
              <template v-if="sourceRecords.table"> · 表 <code>{{ sourceRecords.table }}</code></template>
            </p>
            <p v-if="sourceRecords.summary_text" class="prov-line"><b>复算：</b>{{ sourceRecords.summary_text }}</p>
            <p v-if="selectedChartLabel" class="prov-line linked-hint">
              图表联动：正在核对“{{ selectedChartLabel }}”相关记录；若当前证据未包含维度字段，则保留完整样本。
            </p>
            <div v-if="linkedRecordColumns.length" class="prov-table">
              <table>
                <thead><tr><th v-for="col in linkedRecordColumns" :key="col">{{ col }}</th></tr></thead>
                <tbody>
                  <tr v-for="(row, index) in linkedSourceRecords" :key="index">
                    <td v-for="col in linkedRecordColumns" :key="col">{{ row[col] }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
          <!-- 聚合类答案：没有原始记录，但必须展示结果行 -->
          <template v-else-if="resultRows.length">
            <p class="prov-line">
              结果行（共 <b>{{ dataEvidence.result_row_count ?? resultRows.length }}</b> 行，展示前
              {{ resultRows.length }} 行）
            </p>
            <div class="prov-table">
              <table>
                <thead><tr><th v-for="col in resultRowColumns" :key="col">{{ col }}</th></tr></thead>
                <tbody>
                  <tr v-for="(row, index) in resultRows" :key="index">
                    <td v-for="col in resultRowColumns" :key="col">{{ row[col] }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </div>

        <!-- 兜底：证据包没内容，用执行记录补 -->
        <div v-if="usingFallback && fallbackProvenance" class="prov-block">
          <p class="prov-head">
            数据来源：{{ fallbackProvenance.dataSource }}
            <template v-if="fallbackProvenance.tables.length"> · 表：{{ fallbackProvenance.tables.join('、') }}</template>
          </p>
          <p v-if="fallbackProvenance.fields.length" class="prov-line">
            涉及字段：<span v-for="f in fallbackProvenance.fields" :key="f" class="pill">{{ f }}</span>
          </p>
          <p v-if="fallbackProvenance.sql" class="prov-line">执行语句：</p>
          <pre v-if="fallbackProvenance.sql">{{ fallbackProvenance.sql }}</pre>
          <p v-if="Object.keys(fallbackProvenance.params).length" class="prov-line">
            查询参数：<code>{{ JSON.stringify(fallbackProvenance.params) }}</code>
          </p>
          <template v-if="fallbackProvenance.rows.length">
            <p class="prov-line">
              返回记录：共 <b>{{ fallbackProvenance.rowCount }}</b> 行，展示前
              {{ fallbackProvenance.rows.length }} 行
            </p>
            <div class="prov-table">
              <table>
                <thead><tr><th v-for="col in fallbackProvenance.columns" :key="col">{{ col }}</th></tr></thead>
                <tbody>
                  <tr v-for="(row, index) in fallbackProvenance.rows" :key="index">
                    <td v-for="col in fallbackProvenance.columns" :key="col">{{ row[col] }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
          <template v-if="fallbackProvenance.sources.length">
            <p class="prov-head" style="margin-top:10px">引用文档</p>
            <blockquote v-for="s in fallbackProvenance.sources" :key="`${s.document}-${s.page}-${s.chunk}`" class="prov-quote">
              <p class="prov-q">“{{ s.snippet }}”</p>
              <footer>{{ s.document }}<template v-if="s.page"> · 第 {{ s.page }} 页</template>
                <template v-if="s.chunk"> · 文本块 {{ s.chunk }}</template>
              </footer>
            </blockquote>
          </template>
        </div>

        <!-- 文档证据 -->
        <div v-if="documentEvidence.length" class="prov-block">
          <p class="prov-head">原文引用（{{ documentEvidence.length }} 处）</p>
          <blockquote v-for="item in documentEvidence" :key="item.citation_id || item.evidence_id" class="prov-quote">
            <p class="prov-q">“{{ item.quote }}”</p>
            <footer>
              <span class="prov-cite">{{ item.citation_id }}</span>
              {{ item.document }}
              <template v-if="item.section_path?.length"> · {{ item.section_path.join(' > ') }}</template>
              <template v-if="item.page"> · 第 {{ item.page }} 页</template>
              <template v-if="item.chunk"> · 文本块 {{ item.chunk }}</template>
              <template v-if="item.sha256"> · SHA256 {{ item.sha256 }}</template>
            </footer>
          </blockquote>
        </div>

        <!-- 计算过程 -->
        <div v-if="calcEvidence" class="prov-block">
          <p class="prov-head">计算过程<template v-if="calcEvidence.name"> · {{ calcEvidence.name }}</template></p>
          <p class="prov-line"><b>{{ calcEvidence.substituted }} = {{ calcEvidence.result }} {{ calcEvidence.unit || '' }}</b></p>
          <p v-if="calcEvidence.document" class="prov-line">
            依据：{{ calcEvidence.document }}<template v-if="calcEvidence.page"> · 第 {{ calcEvidence.page }} 页</template>
            <template v-if="calcEvidence.sha256"> · SHA256 {{ calcEvidence.sha256 }}</template>
          </p>
        </div>

        <!-- 可信边界 -->
        <div v-if="limitations.length" class="prov-block">
          <p class="prov-head">可信边界</p>
          <p v-for="item in limitations" :key="item" class="prov-limit">· {{ item }}</p>
        </div>
      </section>

      <!-- 公共：假设 / 阈值 / 截断 / 追踪 -->
      <p v-if="explanation.assumptions?.length" class="note">
        本次统计假设：<span v-for="a in explanation.assumptions" :key="a" class="pill warn">{{ a }}</span>
      </p>
      <p v-if="explanation.threshold !== undefined" class="note">
        比较阈值：{{ explanation.threshold ?? '没有可比较的数据' }} · {{ explanation.scope }}
      </p>
      <p v-if="explanation.truncated" class="note warn">结果超过 100 条，当前仅展示前 100 条。</p>

      <div class="footline">
        <span>{{ explanation.route }}<template v-if="explanation.intent"> · {{ explanation.intent }}</template></span>
        <span v-if="traceLine">{{ traceLine }}</span>
      </div>
    </section>
  </main>

  <!-- ================= 右栏：技术详情 ================= -->
  <div class="splitter" v-if="drawOpen" :style="{ right: (drawerWidth - 3) + 'px' }"
           title="拖动调整「技术详情」宽度，双击复位"
           @pointerdown="beginDrag('drawer', $event)" @dblclick="resetWidths"></div>
      <aside class="drawer" v-if="drawOpen">
    <h3>技术详情</h3>
    <template v-if="result">
      <div class="mini" v-if="schemaTables.length">
        <p class="mini-h">表定位路径</p>
        <SchemaGraph :tables="schemaTables" :edges="schemaEdges" :path="schemaPath" />
      </div>
      <div class="mini" v-if="explanation.sql">
        <p class="mini-h">执行 SQL（只读校验通过）</p>
        <pre>{{ explanation.sql }}</pre>
      </div>
      <div class="mini" v-if="explanation.sql_validation">
        <p class="mini-h">SQL 校验</p>
        <p class="mini-v">只读通过<template v-if="explanation.sql_validation.dialect"> · {{ explanation.sql_validation.dialect }}</template><template v-if="explanation.sql_validation.repaired"> · 已自动修复（{{ explanation.sql_validation.repair_reason || explanation.sql_validation.repairs?.join('、') || '方言兼容' }}）</template><template v-if="explanation.sql_validation.attempts"> · {{ explanation.sql_validation.attempts }} 次尝试</template></p>
      </div>
      <div class="mini" v-if="explanation.params && Object.keys(explanation.params).length">
        <p class="mini-h">查询参数</p>
        <pre>{{ JSON.stringify(explanation.params, null, 2) }}</pre>
      </div>
      <div class="mini" v-if="explanation.schema_links?.length">
        <p class="mini-h">字段匹配（已识别字段）</p>
        <p class="mini-v"><span v-for="l in explanation.schema_links" :key="l.field" class="pill">{{ l.term }} → {{ l.field }}</span></p>
      </div>
      <div class="mini" v-if="semanticSlots.length">
        <p class="mini-h">语义拆解</p>
        <p class="mini-v"><span v-for="s in semanticSlots" :key="s.key" class="pill">{{ s.label }}：{{ s.value }}</span></p>
      </div>
      <div class="mini" v-if="explanation.elements?.length">
        <p class="mini-h">识别要素</p>
        <p class="mini-v"><span v-for="e in explanation.elements" :key="`${e.kind}-${e.value}`" class="pill">{{ e.surface }} → {{ e.kind }} / {{ e.value }}</span></p>
      </div>
      <div class="mini" v-if="explanation.normalization?.length">
        <p class="mini-h">问题纠正</p>
        <p class="mini-v"><span v-for="n in explanation.normalization" :key="n.original" class="pill">{{ n.original }} → {{ n.replacement }}（{{ n.reason }}）</span></p>
      </div>
      <div class="mini" v-if="explanation.semantic_validation">
        <p class="mini-h">语义校验</p>
        <p class="mini-v">{{ explanation.semantic_validation.status === 'passed' ? '问题条件与 SQL 计划一致' : '未通过' }} · {{ semanticChecks.length }} 项检查</p>
        <p v-for="c in semanticChecks" :key="`${c.name}-${c.detail}`" class="mini-check" :class="c.status">
          {{ c.status === 'passed' ? '✓' : '✗' }} {{ c.name }}<template v-if="c.detail"> · {{ c.detail }}</template>
        </p>
      </div>
      <div class="mini" v-if="explanation.semantic_resolution?.metric_candidates?.length">
        <p class="mini-h">候选指标映射</p>
        <p class="mini-v"><span v-for="m in explanation.semantic_resolution.metric_candidates" :key="m.id" class="pill">{{ m.id }}<template v-if="m.evidence"> · {{ m.evidence }}</template></span></p>
      </div>
      <div class="mini" v-if="explanation.semantic_resolution?.entity_candidates?.length">
        <p class="mini-h">候选对象映射</p>
        <p class="mini-v"><span v-for="e in explanation.semantic_resolution.entity_candidates" :key="e.id" class="pill">{{ e.id }}<template v-if="e.evidence"> · {{ e.evidence }}</template></span></p>
      </div>
      <div class="mini" v-if="explanation.schema_retrieval">
        <p class="mini-h">Schema 召回</p>
        <p class="mini-v">{{ explanation.schema_retrieval.method }} · {{ explanation.schema_retrieval.scope === 'expanded' ? '首次候选不足，已扩大范围' : '聚焦范围' }}</p>
        <p class="mini-v"><span v-for="c in explanation.schema_retrieval.candidates" :key="c.table" class="pill">{{ c.table }} {{ Math.round((c.score || 0) * 100) }}%</span></p>
      </div>
      <div class="mini" v-if="explanation.retrieval">
        <p class="mini-h">检索过程</p>
        <p class="mini-v">{{ explanation.retrieval }}</p>
      </div>
      <div class="mini" v-if="crossEntities.length">
        <p class="mini-h">查询结果带入检索</p>
        <p class="mini-v"><span v-for="item in crossEntities" :key="`${item.field}-${item.value}`" class="pill">{{ item.field }} → {{ item.value }}</span></p>
      </div>
      <div class="mini" v-if="sectionPaths.length">
        <p class="mini-h">引用章节</p>
        <p class="mini-v" v-for="s in sectionPaths" :key="`sp-${s.document}-${s.page}`">
          {{ s.document }} · {{ (s.section_path || []).join(' > ') }}
        </p>
      </div>
      <div class="mini" v-if="qualificationWarnings.length">
        <p class="mini-h">证据角色风险提示</p>
        <div v-for="s in qualificationWarnings" :key="`q-${s.document}-${s.page}-${s.chunk}`" class="mini-warn">
          <p class="mini-v"><b>{{ s.document }}<template v-if="s.page"> · 第 {{ s.page }} 页</template></b></p>
          <p class="mini-v" v-for="w in s.evidence_qualification.warnings" :key="w">· {{ w }}</p>
        </div>
        <p class="mini-h">规则提示，不是事实判定；具体数值仍须核对原文。</p>
      </div>
      <div class="mini" v-if="explanation.generation?.citations?.length">
        <p class="mini-h">回答引用</p>
        <p class="mini-v">{{ explanation.generation.citations.join('、') }}</p>
      </div>
      <div class="mini" v-if="sources.length">
        <p class="mini-h">引用来源（{{ sources.length }}）</p>
        <p class="mini-v" v-for="s in sources.slice(0, 4)" :key="`${s.document}-${s.page}`">
          {{ s.document }}<template v-if="s.page"> · 第{{ s.page }}页</template>
        </p>
      </div>

      <details class="fold">
        <summary>查看原始响应（调试用）</summary>
        <pre>{{ JSON.stringify(explanation, null, 2) }}</pre>
      </details>

      <details class="fold" v-if="sources.some(s => s.evidence_id)">
        <summary>核对引用原文</summary>
        <div class="chips">
          <button v-for="s in sources.filter(i => i.evidence_id)" :key="s.evidence_id" class="chip-btn" @click="viewQuote(s)">
            核对 · {{ s.document }}
          </button>
        </div>
        <section v-if="quoteEvidence" class="quote" style="margin-top:8px">
          <p class="quote-where">{{ quoteEvidence.document }}<template v-if="quoteEvidence.page"> · 第{{ quoteEvidence.page }}页</template></p>
          <pre><template v-for="(seg, i) in quoteHighlights" :key="i"><mark v-if="seg.hit">{{ seg.text }}</mark><template v-else>{{ seg.text }}</template></template></pre>
          <p class="note">只高亮索引文本，不是原 PDF 上的框选。</p>
        </section>
        <p v-if="quoteError" class="errline">{{ quoteError }}</p>
      </details>
    </template>
    <p v-else class="mini-v">提问后这里会显示 SQL、字段匹配、表定位路径与引用来源。</p>
  </aside>
</div>
</template>

<style>
:root{
  /* ---- 中性色阶（对比度全部实测，正文均在 7:1 以上） ---- */
  --ink:#0b1220;            /* 正文，18.9:1 */
  --ink-2:#334155;          /* 次级文字，9.9:1 */
  --muted:#475567;          /* 辅助文字，7.4:1（上一版 5.2，这版更实） */
  --muted-2:#7c8a9c;        /* 仅装饰/占位 */
  --border:#dde3ec;
  --border-strong:#c3ccd9;  /* 边框加深一档，轮廓更清楚 */
  --bg:#f7f9fc;
  --card:#ffffff;
  --radius:8px;

  /* ---- 品牌主色：藏蓝（沉稳，不做高饱和霓虹） ---- */
  --primary:#1a46b8;        /* 按钮填充，白字 7.7:1 */
  --primary-strong:#16307a; /* 强调文字/边框 11.8:1 */
  --primary-soft:#eef3fc;
  --primary-border:#b9cdf6;
  --ring:#8fb2f5;

  /* ---- 语义色（文字色 + 浅底） ---- */
  --green:#046b4a;  --green-bg:#ecfdf5;
  --amber:#a24a06;  --amber-bg:#fff8ec;  --amber-fill:#c2660a;
  --red:#a81b1b;    --red-bg:#fef2f2;    --red-border:#f3c6c6;

  /* ---- 数据可视化：每个色相同色系"浅→深"两档，用于同块渐变 ---- */
  --chart-1a:#2557c7;  --chart-1b:#16307a;   /* 藏蓝 */
  --chart-2a:#0f7a6c;  --chart-2b:#0a4f46;   /* 青墨 */
  --chart-3a:#b4610d;  --chart-3b:#8a4408;   /* 橄榄棕 */
  --chart-4a:#54657c;  --chart-4b:#37455a;   /* 石板灰 */
  --chart-5a:#a4232c;  --chart-5b:#7d141c;   /* 砖红 */
  /* 兼容旧引用 */
  --chart-1:var(--chart-1a); --chart-2:var(--chart-2a); --chart-3:var(--chart-3a);
  --chart-4:var(--chart-4a); --chart-5:var(--chart-5a);

  --highlight:#ffe9a8;
}
*{box-sizing:border-box}
html,body,#app{margin:0;height:100%}
body{
  font:14px/1.55 "Microsoft YaHei","PingFang SC",system-ui,sans-serif;
  color:var(--ink); background:var(--bg);
}
.shell{
  position:relative; display:grid; height:100vh;
  grid-template-columns:212px minmax(0,1fr) 288px;
  grid-template-rows:52px minmax(0,1fr);
}
.shell > .topbar{grid-column:1/-1}
.shell.no-drawer{grid-template-columns:212px minmax(0,1fr)}
/* 拖拽条：绝对定位覆盖在列边界上，不占用网格单元（否则会挤乱三栏布局） */
.splitter{
  position:absolute; top:52px; bottom:0; width:7px; z-index:8;
  cursor:col-resize; background:transparent;
}
.splitter::after{
  content:''; position:absolute; top:0; bottom:0; left:50%; width:2px;
  transform:translateX(-50%); background:transparent; transition:background .15s;
}
.splitter:hover::after{background:var(--ring)}
/* 技术详情里每个小块都能上下拉伸，长内容不再互相挤压 */
.drawer .mini{resize:vertical; overflow:auto; min-height:56px}

/* ---------- 顶栏 ---------- */
.topbar{
  display:flex; align-items:center; gap:16px; padding:0 18px;
  background:linear-gradient(180deg, #ffffff, #fbfcfe); border-bottom:1px solid var(--border);
}
.brand{font-weight:700; font-size:15px}
.brand small{font-weight:400; color:var(--muted); margin-left:8px; font-size:11.5px}
.scope{display:flex; align-items:center; gap:8px; font-size:12px; color:var(--muted); margin-left:8px}
.scope select{max-width:260px; padding:5px 8px; border:1px solid var(--border-strong); border-radius:6px; font:inherit; font-size:12px; color:var(--ink); background:#fff}
.modelchip{margin-left:auto; display:flex; align-items:center; gap:6px; font-size:12px; color:var(--muted)}
.dot{width:7px; height:7px; border-radius:50%; background:var(--green); display:inline-block}
.dot.off{background:var(--border-strong)}
.linkbtn{border:0; background:transparent; color:var(--ink-2); font:inherit; font-size:12px; cursor:pointer; padding:4px 6px; border-radius:5px}
.linkbtn:hover{background:var(--bg)}

/* ---------- 左栏 ---------- */
.side{background:var(--card); border-right:1px solid var(--border); padding:14px 0; overflow-y:auto}
.side-h{font-size:11px; color:var(--muted); padding:0 16px 6px; margin:0; letter-spacing:.4px}
.side-item{padding:8px 16px; font-size:13px; color:var(--ink-2); display:flex; flex-direction:column; gap:2px}
.side-item small{font-size:11px; color:var(--muted)}
.side-item.sel{background:var(--primary-soft); color:var(--primary)}
.side-item.sel small{color:#4b5b76}
.side-btn{
  display:block; width:calc(100% - 20px); margin:2px 10px; text-align:left;
  border:1px solid transparent; background:transparent; color:var(--ink-2);
  font:inherit; font-size:12.5px; padding:8px 10px; border-radius:6px; cursor:pointer;
}
.side-btn:hover{background:var(--bg)}
.side-btn.on{background:linear-gradient(180deg, #f4f8ff, var(--primary-soft)); border-color:var(--primary-border); color:var(--primary); font-weight:700}
.side-btn.reset{margin-top:14px; color:var(--amber)}

/* ---------- 主区 ---------- */
.main{overflow-y:auto; padding:18px 20px 36px}
.askrow{display:flex; gap:10px; margin-bottom:10px}
.askrow input{
  flex:1; padding:12px 14px; border:1px solid var(--border-strong); border-radius:var(--radius);
  font:inherit; color:var(--ink); background:var(--card);
}
.askrow input::placeholder{color:var(--muted-2)}
.btn{
  border:0; border-radius:var(--radius); padding:11px 18px; font:inherit;
  font-weight:700; cursor:pointer; background:var(--primary); color:#fff;
}
.btn:disabled{opacity:.55; cursor:wait}
.btn.ghost{background:var(--card); color:var(--ink); border:1px solid var(--border-strong); font-weight:400}
.btn.ok{background:var(--green)} .btn.bad{background:var(--red)} .btn.warn{background:var(--amber-fill)}
.examples{margin-bottom:14px}
.examples summary{font-size:12px; color:var(--muted); cursor:pointer; user-select:none}
.chips{display:flex; flex-wrap:wrap; gap:6px; margin-top:8px}
.chip-btn{
  border:1px solid var(--border); background:var(--card); color:var(--ink-2);
  border-radius:999px; padding:5px 12px; font:inherit; font-size:12px; cursor:pointer;
}
.chip-btn:hover{background:var(--primary-soft); border-color:var(--primary-border); color:var(--primary)}
.card{background:var(--card); border:1px solid var(--border); border-radius:var(--radius); padding:18px 20px; margin-bottom:14px}
.toolpanel{border-left:3px solid var(--primary)}
.tp-head{display:flex; align-items:center; justify-content:space-between; margin-bottom:8px}
.tp-head h3{margin:0; font-size:14px}
.hint{font-size:12.5px; color:var(--muted); margin:6px 0}
.row{display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin:8px 0}
.check{display:inline-flex; align-items:center; gap:6px; font-size:12.5px; color:var(--ink-2)}
.filebtn{position:relative; overflow:hidden; display:inline-block; padding:8px 14px; font-size:12.5px}
.filebtn input[type=file]{position:absolute; inset:0; opacity:0; cursor:pointer}
.fields{display:flex; flex-wrap:wrap; gap:12px; margin:10px 0; font-size:12.5px; color:var(--ink-2)}
.fields label{display:flex; flex-direction:column; gap:4px}
input,select{padding:8px 10px; border:1px solid var(--border-strong); border-radius:6px; font:inherit; font-size:13px; color:var(--ink); background:#fff; max-width:100%}
pre{margin:8px 0 0; padding:10px 12px; background:var(--bg); border:1px solid var(--border); border-radius:6px; font:11.5px/1.55 Consolas,monospace; color:var(--ink-2); white-space:pre-wrap; word-break:break-word; overflow-x:auto}
mark{background:var(--highlight); color:var(--ink)}
.term{display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin:10px 0; padding:10px; border:1px solid var(--border); border-radius:6px}
.term > div{flex:1; min-width:180px; display:flex; flex-direction:column}
.term small{font-size:11.5px; color:var(--muted)}
.selfgrid{display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:10px; margin:8px 0}
.selfgrid > div{background:var(--bg); border:1px solid var(--border); border-radius:6px; padding:10px 12px; display:flex; flex-direction:column; gap:3px}
.selfgrid b{font-size:11px; color:var(--muted); font-weight:400}
.caps{display:grid; grid-template-columns:1fr 1fr; gap:18px; margin-top:8px}
.caps b{font-size:12px}
.caps ul{margin:6px 0 0; padding-left:18px; font-size:12px; color:var(--ink-2); line-height:1.7}
.error{background:var(--red-bg); border:1px solid var(--red-border); color:var(--red); border-radius:var(--radius); padding:12px 16px; margin:0 0 14px; font-size:13px}
.errline{color:var(--red); font-size:12.5px; margin:8px 0}

/* ---------- 结果卡 ---------- */
.understanding-strip{display:flex; align-items:flex-start; justify-content:space-between; gap:18px; padding:11px 13px; margin:-4px 0 16px; background:#f6f8ff; border:1px solid #dce4ff; border-radius:8px}
.understanding-title{margin:0; color:var(--primary); font-size:12px; font-weight:700; white-space:nowrap}
.understanding-note{margin:2px 0 0; color:var(--muted); font-size:10.5px; max-width:280px}
.understanding-tags{display:flex; justify-content:flex-end; flex-wrap:wrap; gap:6px}
.understanding-tag{display:inline-flex; align-items:center; gap:6px; padding:5px 9px; color:#263c75; background:#fff; border:1px solid #cfd9f6; border-radius:999px; font-size:12px}
.understanding-tag small{color:var(--muted); font-size:10px}
.understanding-tag em{font-style:normal; font-size:9px; color:var(--green); background:var(--green-bg); padding:1px 5px; border-radius:999px}
.kicker{font-size:11px; color:var(--muted); letter-spacing:.4px; margin:0 0 4px}
.headline{font-size:19px; font-weight:700; margin:0 0 2px; line-height:1.45; overflow-wrap:anywhere}
.kpi{font-size:38px; font-weight:700; letter-spacing:-1px; overflow-wrap:anywhere; margin:2px 0 0; font-variant-numeric:tabular-nums}
.kpi small{font-size:14px; font-weight:400; color:var(--muted); margin-left:8px; letter-spacing:0}
.sub{color:var(--muted); font-size:12.5px; margin:4px 0 0}
.divider{height:1px; background:var(--border); margin:14px 0}
.kv{display:flex; justify-content:space-between; gap:16px; font-size:12.5px; color:var(--muted); padding:3px 0}
.kv b{color:var(--ink); font-variant-numeric:tabular-nums}
.kv b.soft{font-weight:400; color:var(--ink-2); text-align:right}
.chart-title{font-size:11.5px; color:var(--muted); margin:16px 0 8px}
.chart-help{margin:7px 0 0; color:var(--muted); font-size:11px}
.warnbox{border:1px solid #fde3c4; background:#fff8ef; border-radius:var(--radius); padding:12px 14px; margin:8px 0}
.warn-t{margin:0; font-weight:700; color:#7a2e0e; font-size:13.5px}
.wiz-options{display:flex; flex-wrap:wrap; gap:8px; margin:14px 0}
.opt{
  border:1px solid var(--border); background:var(--card); color:var(--ink);
  border-radius:999px; padding:7px 16px; font:inherit; font-size:13px; cursor:pointer;
}
.opt:hover{background:var(--primary-soft); border-color:var(--primary-border); color:var(--primary)}
.wiz-actions{display:flex; gap:10px; flex-wrap:wrap}
.stuckbox{border:1px solid #fde3c4; background:#fff8ef; border-radius:var(--radius); padding:12px 14px; margin:14px 0}
.stuck-t{margin:0 0 6px; font-weight:700; color:#7a2e0e; font-size:13.5px}
.stuck-d{margin:0; font-size:12.5px; color:#8a4b1e; line-height:1.7}
.twocol{display:grid; grid-template-columns:1fr 1fr; gap:12px}
.srcbox{background:var(--bg); border-radius:6px; padding:12px 14px}
.src-h{font-size:11px; margin:0 0 8px; color:var(--muted)}
.src-h.data{color:var(--primary)} .src-h.doc{color:var(--green)}
.src-v{font-size:12.5px; color:var(--ink-2); margin:0 0 4px}
.quotes{margin-top:6px}
.quote{border-left:3px solid var(--green); background:#fafafa; padding:10px 14px; margin:12px 0; border-radius:0 6px 6px 0}
.quote-where{font-size:11px; color:var(--green); margin:0 0 6px}
.quote-text{margin:0; font-size:13px; color:var(--ink-2); line-height:1.6; max-width:34em}
.tablewrap{overflow-x:auto; margin-top:14px}
table{width:100%; border-collapse:collapse; font-size:13px}
th,td{text-align:left; padding:7px 9px; border-bottom:1px solid #f2f4f7}
th{font-size:11px; color:var(--muted); font-weight:400}
.note{font-size:11.5px; color:var(--muted); margin:10px 0 0; line-height:1.7}
.note.warn{color:var(--amber)}
.pill{display:inline-block; max-width:100%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; vertical-align:bottom; background:var(--bg); border:1px solid var(--border); border-radius:999px; padding:2px 9px; margin:2px 4px 2px 0; font-size:11px; color:var(--ink-2)}
.pill.warn{background:#fff8ef; border-color:#fde3c4; color:var(--amber)}
.evidence-bridge{display:grid; grid-template-columns:1fr auto 1fr; align-items:stretch; gap:12px; margin:12px 0 15px}
.bridge-side{padding:12px 14px; border:1px solid var(--border); border-radius:8px; display:flex; flex-direction:column; gap:4px; min-width:0}
.bridge-side.data-side{background:#f6f8ff; border-color:#dce4ff}
.bridge-side.doc-side{background:#f1fbf8; border-color:#cfece4}
.bridge-label{margin:0; font-size:10.5px; color:var(--muted)}
.bridge-side b{font-size:12.5px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap}
.bridge-side span{font-size:11.5px; color:var(--ink-2); display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden}
.bridge-arrow{align-self:center; color:var(--primary); font-size:20px; text-align:center}
.bridge-arrow span{display:block; font-size:9.5px; color:var(--muted); white-space:nowrap}
.linked-hint{color:var(--primary); background:#f6f8ff; padding:7px 9px; border-radius:6px}
.footline{display:flex; justify-content:space-between; gap:16px; flex-wrap:wrap; margin-top:14px; padding-top:12px; border-top:1px solid var(--border); font-size:11px; color:var(--muted)}

/* ---------- 右栏 ---------- */
.drawer{background:var(--card); border-left:1px solid var(--border); padding:14px 16px; overflow-y:auto}
.drawer h3{font-size:13px; margin:0 0 10px}
.mini{background:var(--bg); border:1px solid var(--border); border-radius:6px; padding:9px 11px; margin-bottom:8px}
.mini-h{font-size:10.5px; color:var(--muted); margin:0 0 5px}
.mini-warn{background:#fff8ef; border:1px solid #fde3c4; border-radius:5px; padding:7px 9px; margin-bottom:6px}
.mini-check{font-size:10.5px; margin:2px 0 0; color:var(--ink-2)}
.mini-check.failed{color:var(--red)}
/* 数据集导入 */
.dsitem{display:flex; gap:10px; align-items:center; flex-wrap:wrap; padding:10px; margin:8px 0; border:1px solid var(--border); border-radius:6px; background:var(--bg)}
.dsmeta{flex:1; min-width:200px; display:flex; flex-direction:column; gap:2px}
.dsmeta small{font-size:11px; color:var(--muted)}
.dshash{font-family:Consolas,monospace; font-size:10px}
/* 答案来源 */
.provmissing{background:#fff8ef; border:1px solid #fde3c4; color:var(--amber); border-radius:var(--radius); padding:10px 14px; margin:14px 0 0; font-size:12.5px}
.provenance{margin:16px 0 0; border-top:1px solid var(--border); padding-top:14px}
.prov-title{font-size:13px; margin:0 0 10px; display:flex; align-items:baseline; gap:8px}
.prov-title small{font-size:10.5px; color:var(--muted); font-weight:400}
.prov-block{background:var(--bg); border:1px solid var(--border); border-radius:6px; padding:11px 13px; margin-bottom:10px}
.prov-head{font-size:11.5px; color:var(--muted); margin:0 0 6px}
.prov-line{font-size:12.5px; color:var(--ink-2); margin:0 0 4px; line-height:1.65}
.prov-line code{background:#fff; border:1px solid var(--border); border-radius:4px; padding:0 4px; font:11.5px Consolas,monospace}
.prov-table{max-height:220px; overflow:auto; margin-top:8px; border:1px solid var(--border); border-radius:5px; background:#fff}
.prov-table table{font-size:11.5px}
.prov-table th{position:sticky; top:0; background:#f8fafc}
.prov-quote{margin:0 0 8px; padding:9px 12px; background:#fff; border-left:3px solid var(--green); border-radius:0 5px 5px 0}
.prov-q{margin:0 0 5px; font-size:12.5px; color:var(--ink-2); line-height:1.6}
.prov-quote footer{font-size:10.5px; color:var(--muted); line-height:1.6}
.prov-cite{display:inline-block; background:var(--primary-soft); color:var(--primary); border-radius:4px; padding:0 5px; margin-right:6px; font-weight:700}
.prov-limit{font-size:11.5px; color:var(--amber); margin:0 0 3px}
.mini-v{font-size:11.5px; color:var(--ink-2); margin:0 0 3px}
.fold{margin-top:10px; font-size:12px; color:var(--ink-2)}
.fold summary{cursor:pointer; user-select:none}

/* 窄屏：右栏不隐藏，改为挪到主区下方（可滚动），避免"技术详情不见了" */
@media (max-width:1200px){
  .shell{grid-template-columns:190px minmax(0,1fr); grid-template-rows:52px minmax(0,1fr) minmax(0,38vh)}
  .drawer{grid-column:1/-1; border-left:0; border-top:1px solid var(--border)}
}
@media (max-width:980px){
  .shell{grid-template-columns:minmax(0,1fr); grid-template-rows:52px auto minmax(0,1fr) minmax(0,40vh)}
  .side{border-right:0; border-bottom:1px solid var(--border)}
  .side-btn{display:inline-block; width:auto; margin:2px 4px}
  .twocol,.evidence-bridge{grid-template-columns:1fr}
  .bridge-arrow{transform:rotate(90deg)}
  .understanding-strip{flex-direction:column}
  .understanding-tags{justify-content:flex-start}
  .caps{grid-template-columns:1fr}
}

/* ---------- 空态引导卡 ---------- */
.empty-hero{
  padding:34px 34px 28px;
  background:linear-gradient(158deg, rgba(255,255,255,.9), rgba(255,251,246,.78));
  border:1px solid rgba(255,255,255,.7);
  border-radius:26px;
  box-shadow:var(--glass-shadow);
}
.hero-title{
  margin:6px 0 8px; font-size:30px; font-weight:600; letter-spacing:-.4px;
  line-height:1.32; color:var(--ink);
}
.hero-sub{margin:0 0 18px; color:var(--muted); font-size:14px; line-height:1.6;}
.hero-chips{display:flex; flex-wrap:wrap; gap:8px; margin-bottom:18px;}
.hero-chips .chip-btn{padding:8px 14px; font-size:13px;}
.hero-meta{display:flex; align-items:center; gap:8px; font-size:12px; color:var(--muted-2);}
.hero-dot{width:7px; height:7px; border-radius:50%; background:var(--accent); box-shadow:0 0 0 4px rgba(234,88,12,.15);}

/* ==========================================================================
   暖色玻璃主题（warm glass）— 追加覆盖，删除本段即可回到上一版配色
   ========================================================================== */
:root{
  --ink:#1c1917;            /* 近黑暖灰，17.7:1 */
  --ink-2:#3d3833;          /* 次级 11.4:1 */
  --muted:#6a6055;          /* 辅助 6.6:1 */
  --muted-2:#9b8d7b;
  --border:rgba(28,25,23,.10);
  --border-strong:rgba(28,25,23,.20);
  --bg:#f4ece2;
  --card:rgba(255,255,255,.86);
  --radius:22px;

  --primary:#171412;        /* 炭黑：主按钮/强调块 */
  --primary-strong:#0b0a09;
  --primary-soft:rgba(234,88,12,.10);
  --primary-border:rgba(234,88,12,.28);
  --ring:rgba(234,88,12,.45);

  --accent:#ea580c;         /* 橙：唯一强色 */
  --accent-soft:rgba(234,88,12,.14);

  --green:#15803d;  --green-bg:rgba(21,128,61,.10);
  --amber:#b45309;  --amber-bg:rgba(180,83,9,.10);  --amber-fill:#ea580c;
  --red:#b91c1c;    --red-bg:rgba(185,28,28,.08);   --red-border:rgba(185,28,28,.24);

  /* 图表：暖色系 + 同色相近→深 */
  --chart-1a:#f97316; --chart-1b:#c2410c;   /* 橙 */
  --chart-2a:#0f766e; --chart-2b:#0a4f46;   /* 青墨 */
  --chart-3a:#a16207; --chart-3b:#7c4a06;   /* 橄榄 */
  --chart-4a:#57534e; --chart-4b:#3f3a34;   /* 暖石 */
  --chart-5a:#9a3412; --chart-5b:#7c2d12;   /* 焦糖 */
  --chart-1:var(--chart-1a); --chart-2:var(--chart-2a); --chart-3:var(--chart-3a);
  --chart-4:var(--chart-4a); --chart-5:var(--chart-5a);

  --highlight:#ffe0b2;
  --glass-shadow:0 14px 38px rgba(74,48,22,.12);
  --glass-border:1px solid rgba(255,255,255,.55);
}

/* ---------- 整体底色 + 橙色光晕 ---------- */
body{background:var(--bg);}
.shell{
  background:
    radial-gradient(900px 620px at 82% 10%, rgba(234,88,12,.34), rgba(234,88,12,0) 64%),
    radial-gradient(760px 520px at 6% 88%, rgba(120,85,50,.18), rgba(120,85,50,0) 66%),
    linear-gradient(158deg, #faf5ee 0%, #f1e8db 52%, #f6efe5 100%);
}

/* ---------- 磨砂玻璃表面 ---------- */
.topbar{
  background:rgba(255,255,255,.62);
  backdrop-filter:blur(18px) saturate(1.15);
  -webkit-backdrop-filter:blur(18px) saturate(1.15);
  border-bottom:1px solid rgba(28,25,23,.07);
}
.side{
  background:rgba(255,255,255,.52);
  backdrop-filter:blur(20px) saturate(1.1);
  -webkit-backdrop-filter:blur(20px) saturate(1.1);
  border-right:1px solid rgba(28,25,23,.06);
  padding-left:10px; padding-right:10px;
}
.drawer{
  background:rgba(255,255,255,.66);
  backdrop-filter:blur(24px) saturate(1.1);
  -webkit-backdrop-filter:blur(24px) saturate(1.1);
  border-left:1px solid rgba(28,25,23,.06);
}
.card,.result,.caps,.toolpanel{
  background:rgba(255,255,255,.84);
  border:1px solid rgba(255,255,255,.65);
  border-radius:22px;
  box-shadow:var(--glass-shadow);
  backdrop-filter:blur(10px);
  -webkit-backdrop-filter:blur(10px);
}
.mini{
  background:rgba(255,255,255,.72);
  border:1px solid rgba(28,25,23,.06);
  border-radius:16px;
  padding:10px 12px;
}

/* ---------- 输入与按钮：胶囊 ---------- */
.askrow input{
  border-radius:999px; padding:13px 20px;
  background:rgba(255,255,255,.92);
  border:1px solid rgba(28,25,23,.10);
  box-shadow:inset 0 1px 2px rgba(28,25,23,.04);
}
.askrow input:focus{
  outline:none; border-color:rgba(234,88,12,.55);
  box-shadow:0 0 0 4px rgba(234,88,12,.14);
}
.btn{
  border-radius:999px; padding:12px 22px;
  background:var(--primary); color:#fff;
  box-shadow:0 10px 22px rgba(23,20,18,.26);
  transition:transform .12s ease, box-shadow .12s ease;
}
.btn:hover{transform:translateY(-1px); box-shadow:0 14px 26px rgba(23,20,18,.30);}
.btn.ghost{
  background:rgba(255,255,255,.86); color:var(--ink);
  border:1px solid rgba(28,25,23,.12); box-shadow:none;
}
.btn.ok{background:var(--green)} .btn.bad{background:var(--red)}
.btn.warn{background:var(--amber-fill)}
.chip-btn{
  border-radius:999px; background:rgba(255,255,255,.8);
  border:1px solid rgba(28,25,23,.10);
}
.chip-btn:hover{background:var(--accent-soft); border-color:var(--primary-border); color:var(--accent)}
select,input[type=text],input[type=number]{
  border-radius:12px; background:rgba(255,255,255,.9);
  border:1px solid rgba(28,25,23,.10);
}

/* ---------- 侧栏条目：选中态用橙色柔和底 ---------- */
.side-item{border-radius:14px; margin:2px 6px;}
.side-item.sel{
  background:linear-gradient(180deg, rgba(234,88,12,.12), rgba(234,88,12,.06));
  color:var(--ink); font-weight:700;
  box-shadow:inset 0 0 0 1px rgba(234,88,12,.22);
}
.side-btn{border-radius:14px; margin:2px 6px;}
.side-btn:hover{background:rgba(255,255,255,.7)}
.side-btn.on{
  background:linear-gradient(180deg, rgba(234,88,12,.14), rgba(234,88,12,.06));
  color:var(--ink); box-shadow:inset 0 0 0 1px rgba(234,88,12,.22);
}

/* ---------- 结论区：大字轻量 + 橙色细节 ---------- */
.kicker{color:var(--muted); letter-spacing:.06em; text-transform:none}
.headline{font-weight:600; letter-spacing:-.2px}
.kpi{
  font-weight:300; letter-spacing:-2.4px; color:var(--ink);
  font-variant-numeric:tabular-nums;
}
.kpi small{font-weight:400; letter-spacing:0}
.divider{background:linear-gradient(90deg, rgba(234,88,12,.35), rgba(28,25,23,.06))}

/* ---------- 代码/表格：玻璃内仍要清晰 ---------- */
pre{
  background:rgba(255,255,255,.78);
  border:1px solid rgba(28,25,23,.08);
  border-radius:14px;
}
table{border-radius:14px; overflow:hidden}
mark{background:var(--highlight); color:var(--ink); border-radius:4px}
.error{
  background:rgba(185,28,28,.06);
  border:1px solid rgba(185,28,28,.22);
  color:var(--red); border-radius:16px;
}
.understanding-strip{
  background:rgba(255,255,255,.7);
  border:1px solid rgba(28,25,23,.06);
  border-radius:16px;
}
.splitter::after{background:transparent}
.splitter:hover::after{background:rgba(234,88,12,.35)}

</style>

