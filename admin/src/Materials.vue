<script setup>
import { computed, onMounted, ref } from 'vue'

const props = defineProps({ request:Function, describe:Function, dateTime:Function })
const keyword = ref('')
const rows = ref([])
const onlyLow = ref(false)
const loading = ref(false)
const error = ref('')
const feedback = ref('')
const form = ref(null)
const ledger = ref(null)
const saving = ref(false)
let listRequest = 0

const directionLabel = { IN:'入库', OUT:'出库' }
const lowCount = computed(() => rows.value.filter(row => row.quantity <= row.minimumQuantity).length)
const okCount = computed(() => rows.value.length - lowCount.value)
const visibleRows = computed(() => onlyLow.value ? rows.value.filter(row => row.quantity <= row.minimumQuantity) : rows.value)

async function load() {
  const ticket = ++listRequest
  loading.value = true
  error.value = ''
  try {
    const result = await props.request('/materials?'+new URLSearchParams({keyword:keyword.value}))
    if (ticket === listRequest) rows.value = result
  } catch (e) {
    if (ticket === listRequest) error.value = props.describe(e)
  } finally {
    if (ticket === listRequest) loading.value = false
  }
}

function edit(row) {
  form.value = {
    title:row ? '编辑物料' : '新增物料', row, error:'',
    data:{code:row?.code ?? '', name:row?.name ?? '', unit:row?.unit ?? '',
      location:row?.location ?? '', minimumQuantity:row?.minimumQuantity ?? 0}
  }
}

function move(row, direction) {
  form.value = { title:'登记'+directionLabel[direction], row, direction, error:'',
    data:{ quantity:'', note:'' } }
}

function requestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2,'0')).join('')
  return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-')
}

function closeForm() {
  if (!saving.value) form.value = null
}

async function save() {
  if (saving.value) return
  const current = form.value
  const path = '/materials' + (current.row ? '/'+current.row.id : '')
  saving.value = true
  current.error = ''
  feedback.value = ''
  try {
    if (current.direction) {
      current.submission ??= {...current.data, direction:current.direction, requestId:requestId()}
      await props.request(path+'/movements',{method:'POST',body:current.submission})
    } else {
      await props.request(path,{method:current.row ? 'PUT' : 'POST',body:current.data})
    }
    form.value = null
    feedback.value = current.direction ? directionLabel[current.direction]+'已登记' : '物料已保存'
    await load()
  } catch (e) {
    if (e.status >= 400 && e.status < 500) current.submission = null
    current.error = props.describe(e)
    if (current.submission) current.error += '。提交结果待确认，请重试本次登记。'
  } finally {
    saving.value = false
  }
}

function showLedger(row) {
  ledger.value = {row, entries:[], before:null, more:true, loading:false, error:''}
  loadLedger()
}

async function loadLedger() {
  const current = ledger.value
  if (current.loading) return
  current.loading = true
  current.error = ''
  const query = current.before === null ? '' : '?before='+current.before
  try {
    const entries = await props.request('/materials/'+current.row.id+'/movements'+query)
    current.entries.push(...entries)
    current.more = entries.length === 30
    if (entries.length) current.before = entries.at(-1).id
  } catch (e) {
    current.error = props.describe(e)
  } finally {
    current.loading = false
  }
}

onMounted(load)
</script>

<template>
  <div class="kpi-strip">
    <div class="kpi-card">
      <span class="kpi-label">物料种类总数</span>
      <strong class="kpi-value">{{rows.length}}</strong>
      <span class="kpi-sub">当前检索结果</span>
    </div>
    <div class="kpi-card" :class="{warn: lowCount > 0}">
      <span class="kpi-label">低库存预警</span>
      <strong class="kpi-value">{{lowCount}}</strong>
      <span class="kpi-sub">当前库存 ≤ 预警库存</span>
    </div>
    <div class="kpi-card">
      <span class="kpi-label">库存正常</span>
      <strong class="kpi-value">{{okCount}}</strong>
      <span class="kpi-sub">余量高于预警线</span>
    </div>
  </div>

  <section class="card" aria-label="物料库存">
    <form class="toolbar" @submit.prevent="load">
      <div class="toolbar-group">
        <label>搜索物料<input v-model="keyword" maxlength="100" placeholder="输入编号、名称或位置"></label>
        <button class="secondary" :disabled="loading">{{loading ? '搜索中…' : '搜索'}}</button>
        <div class="chips">
          <button type="button" class="chip" :class="{active:!onlyLow}" @click="onlyLow=false">全部 ({{rows.length}})</button>
          <button type="button" class="chip" :class="{active:onlyLow}" @click="onlyLow=true">仅看低库存 ({{lowCount}})</button>
        </div>
      </div>
      <button class="primary" type="button" @click="edit()">+ 新增物料</button>
    </form>

    <div v-if="error" class="error" role="alert" style="margin:14px 20px;">
      <span>{{error}}</span>
      <button class="secondary" type="button" @click="load" :disabled="loading">重试</button>
    </div>
    <p v-if="feedback" class="feedback" role="status" style="margin:14px 20px;">{{feedback}}</p>

    <p v-if="loading" class="empty">正在加载物料库存…</p>
    <p v-else-if="!visibleRows.length && !error" class="empty">{{onlyLow ? '当前没有触发低库存预警的物料' : '暂无符合条件的物料'}}</p>
    <div v-else-if="visibleRows.length" class="table-wrap">
      <table>
        <thead><tr><th>编号及名称</th><th>存放位置</th><th>当前库存与状态</th><th>预警库存</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="row in visibleRows" :key="row.id">
            <td><b>{{row.name}}</b><small class="number">{{row.code}}</small></td>
            <td>{{row.location}}</td>
            <td>
              <b style="margin-right:8px;">{{row.quantity}} {{row.unit}}</b>
              <span v-if="row.quantity <= row.minimumQuantity" class="state LOW">低库存</span>
              <span v-else class="state OK">正常</span>
            </td>
            <td>{{row.minimumQuantity}} {{row.unit}}</td>
            <td>
              <div class="row-actions">
                <button class="link" @click="move(row,'IN')">入库</button>
                <button class="link" :disabled="row.quantity===0" @click="move(row,'OUT')">出库</button>
                <button class="link" @click="showLedger(row)">出入库记录</button>
                <button class="link" @click="edit(row)">编辑</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>

  <div v-if="form" class="overlay center" @click.self="closeForm">
    <form class="card edit" role="dialog" aria-modal="true" :aria-label="form.title" @submit.prevent="save" @keydown.esc="closeForm">
      <header>
        <h2>{{form.title}}</h2>
        <button type="button" class="secondary" :disabled="saving" @click="closeForm">关闭</button>
      </header>
      <template v-if="form.direction">
        <div class="note-box">
          <b>{{form.row.name}}</b>
          <p class="muted" style="margin-top:4px;">编号 {{form.row.code}} · 当前库存 {{form.row.quantity}} {{form.row.unit}}（预警 {{form.row.minimumQuantity}} {{form.row.unit}}）</p>
        </div>
        <label>数量（{{form.row.unit}}）<input v-model.number="form.data.quantity" type="number" min="1" max="2147483647" step="1" required :disabled="saving || !!form.submission"></label>
        <label>备注<textarea v-model.trim="form.data.note" maxlength="300" placeholder="填写采购单号、领用工单或用途说明" :disabled="saving || !!form.submission"></textarea></label>
      </template>
      <template v-else>
        <label>物料编号<input v-model.trim="form.data.code" maxlength="40" required></label>
        <label>物料名称<input v-model.trim="form.data.name" maxlength="100" required></label>
        <label>计量单位<input v-model.trim="form.data.unit" maxlength="20" placeholder="如 件、支、个" required></label>
        <label>存放位置<input v-model.trim="form.data.location" maxlength="100" required></label>
        <label>预警库存<input v-model.number="form.data.minimumQuantity" type="number" min="0" max="2147483647" step="1" required></label>
      </template>
      <p v-if="form.error" class="error" role="alert">{{form.error}}</p>
      <button class="primary" :disabled="saving">{{form.submission ? '重试登记' : '确认保存'}}</button>
    </form>
  </div>

  <div v-if="ledger" class="overlay" @click.self="ledger=null">
    <section class="drawer" role="dialog" aria-modal="true" aria-label="出入库记录" @keydown.esc="ledger=null">
      <header class="drawer-hero">
        <div>
          <span :class="['state', ledger.row.quantity <= ledger.row.minimumQuantity ? 'LOW' : 'OK']">
            {{ledger.row.quantity <= ledger.row.minimumQuantity ? '低库存预警' : '库存正常'}}
          </span>
          <h2>出入库记录</h2>
          <p class="order-id">{{ledger.row.code}} · {{ledger.row.name}}（当前 {{ledger.row.quantity}} {{ledger.row.unit}}）</p>
        </div>
        <button class="ghost" @click="ledger=null">关闭</button>
      </header>
      <div class="drawer-body">
        <div v-if="ledger.error" class="error" role="alert">
          <span>{{ledger.error}}</span>
          <button class="secondary" type="button" @click="loadLedger" :disabled="ledger.loading">重试</button>
        </div>
        <p v-else-if="!ledger.loading && !ledger.entries.length" class="empty">暂无出入库记录</p>
        <ol v-if="ledger.entries.length" class="timeline">
          <li v-for="entry in ledger.entries" :key="entry.id">
            <div class="timeline-top">
              <span :class="['state', entry.direction === 'IN' ? 'OK' : 'REVIEW']">{{directionLabel[entry.direction]}} {{entry.quantity}} {{ledger.row.unit}}</span>
              <b>结余 {{entry.balance}} {{ledger.row.unit}}</b>
            </div>
            <small>{{entry.actorName}} · {{dateTime(entry.createdAt)}}</small>
            <p v-if="entry.note" class="note">{{entry.note}}</p>
          </li>
        </ol>
        <button v-if="ledger.more" class="secondary" :disabled="ledger.loading" @click="loadLedger">{{ledger.loading ? '正在加载…' : ledger.error ? '重试加载' : '加载更多记录'}}</button>
      </div>
    </section>
  </div>
</template>
