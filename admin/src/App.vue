<script setup>
import { computed, onMounted, ref, reactive, onBeforeUnmount } from 'vue'
import Materials from './Materials.vue'

const labels = { NEW:'待派单', ASSIGNED:'待接单', REPAIRING:'维修中', REVIEW:'待验收', CLOSED:'已关闭' }
const actions = { CREATE:'提交报修', ASSIGN:'派单', REASSIGN:'改派', ACCEPT:'接单', SUBMIT:'维修反馈', RETURN:'退回返工', CLOSE:'验收结单' }
const tabs = { orders:'工单管理', equipment:'设备台账', materials:'物料库存', accounts:'账号管理', statistics:'工单统计' }
const stepMap = { NEW:1, ASSIGNED:2, REPAIRING:3, REVIEW:4, CLOSED:4 }
const session = ref(readSession())
const active = ref('orders')
const error = ref('')
const feedback = ref('')
const busy = ref(false)
const loading = ref(false)
const loginForm = reactive({ username:'', password:'' })
const rows = ref([])
const page = ref(1)
const total = ref(0)
const size = 12
const status = ref('')
const keyword = ref('')
const history = ref(null)
const order = ref(null)
const edit = ref(null)
const technicians = ref([])
const assignment = reactive({ technicianId:'', reason:'' })
const images = reactive({})
const imagesLoading = new Set()
let viewRequest = 0
let detailRequest = 0
const zone = 'Asia/Shanghai'
const ymd = (date) => new Intl.DateTimeFormat('sv-SE', {timeZone:zone}).format(date)
const today = ymd(new Date())
const dates = reactive({ start:today.slice(0,8)+'01', end:today })
const stats = ref(null)
const title = computed(() => history.value ? '设备维修历史' : tabs[active.value])
const orderSummary = computed(() => {
  const list = rows.value
  return {
    pending: list.filter(item => item.status === 'NEW' || item.status === 'ASSIGNED').length,
    repairing: list.filter(item => item.status === 'REPAIRING').length,
    review: list.filter(item => item.status === 'REVIEW').length,
    closed: list.filter(item => item.status === 'CLOSED').length
  }
})
const duration = computed(() => {
  if (stats.value?.averageSeconds == null) return '—'
  const seconds = Math.round(stats.value.averageSeconds)
  if (seconds < 60) return seconds + ' 秒'
  const hours = Math.floor(seconds / 3600)
  return (hours ? hours + ' 小时 ' : '') + Math.floor(seconds / 60) % 60 + ' 分钟'
})
const dateTime = (date) => date ? new Intl.DateTimeFormat('zh-CN', {dateStyle:'short',timeStyle:'medium',timeZone:zone}).format(new Date(date)) : '—'
const roleText = (role) => role === 'TECH' ? '维修员' : '报修人'

function readSession() {
  try { return JSON.parse(sessionStorage.getItem('park-repair') || 'null') } catch { return null }
}
function clearSession() {
  session.value = null
  sessionStorage.removeItem('park-repair')
  viewRequest++
  dismissOrder()
  edit.value = null
  history.value = null
  rows.value = []
  stats.value = null
}
async function request(path, { method='GET', body, blob=false } = {}) {
  const token = session.value?.token
  const headers = token ? {Authorization:'Bearer '+token} : {}
  if (body) headers['Content-Type'] = 'application/json'
  const response = await fetch('/api'+path, {method,headers,body:body ? JSON.stringify(body) : undefined})
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    if (response.status === 401 && token && session.value?.token === token) clearSession()
    const failure = new Error(data.message || '请求失败，请重试')
    failure.status = response.status
    throw failure
  }
  if (response.status === 204) return null
  return blob ? response.blob() : response.json()
}
function describe(failure) { return failure.status ? failure.message : '无法连接服务，请检查网络后重试' }
async function attempt(fn) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  feedback.value = ''
  try { await fn() } catch (e) { error.value = describe(e) } finally { busy.value = false }
}
function login() {
  return attempt(async () => {
    session.value = await request('/sessions',{method:'POST',body:{...loginForm,clientType:'WEB'}})
    sessionStorage.setItem('park-repair',JSON.stringify(session.value))
    loginForm.password = ''
    await select('orders')
  })
}
function logout() {
  return attempt(async () => {
    await request('/sessions/current',{method:'DELETE'})
    clearSession()
  })
}
function select(tab) {
  dismissOrder()
  edit.value = null
  history.value = null
  active.value = tab
  page.value = 1
  status.value = ''
  keyword.value = ''
  stats.value = null
  feedback.value = ''
  if (tab === 'materials') {
    viewRequest++
    loading.value = false
    error.value = ''
    return
  }
  return load()
}
function pickStatus(next) {
  if (status.value === next) return
  status.value = next
  page.value = 1
  return load()
}
async function load() {
  const ticket = ++viewRequest
  loading.value = true
  error.value = ''
  try {
    if (active.value === 'orders') {
      const query = new URLSearchParams({page:page.value,size,status:status.value})
      if (history.value) query.set('equipmentId',history.value.id)
      const result = await request('/orders?'+query)
      if (ticket === viewRequest) { rows.value = result.items; total.value = result.total }
    } else if (active.value === 'statistics') {
      const result = await request('/orders/statistics?'+new URLSearchParams(dates))
      if (ticket === viewRequest) stats.value = result
    } else {
      const result = await request(active.value === 'equipment' ? '/equipment?'+new URLSearchParams({keyword:keyword.value}) : '/accounts')
      if (ticket === viewRequest) rows.value = result
    }
  } catch (e) {
    if (ticket === viewRequest || !session.value) { rows.value = []; total.value = 0; stats.value = null; error.value = describe(e) }
  } finally {
    if (ticket === viewRequest || !session.value) loading.value = false
  }
}
function deviceHistory(row) {
  active.value = 'orders'
  history.value = row
  page.value = 1
  status.value = ''
  return load()
}
function dismissOrder() {
  detailRequest++
  order.value = null
  imagesLoading.clear()
  Object.keys(images).forEach(id => { URL.revokeObjectURL(images[id]); delete images[id] })
}
async function getOrder(id) {
  dismissOrder()
  const ticket = detailRequest
  const result = await request('/orders/'+id)
  const options = result.allowedActions.length ? await request('/technicians') : []
  if (ticket !== detailRequest) return
  order.value = result
  technicians.value = options.filter(tech => tech.id !== result.assigneeId)
  assignment.technicianId = ''
  assignment.reason = ''
  for (const event of result.events) {
    for (const file of event.attachmentIds) {
      if (imagesLoading.has(file)) continue
      imagesLoading.add(file)
      request('/attachments/'+file+'/content',{blob:true})
        .then(value => { if (ticket === detailRequest) images[file] = URL.createObjectURL(value) })
        .catch(e => { if (ticket === detailRequest) error.value = describe(e) })
    }
  }
}
function assign() {
  return attempt(async () => {
    const current = order.value
    try {
      await request('/orders/'+current.id+'/actions',{method:'POST',body:{
        action:current.allowedActions[0], version:current.version,
        technicianId:Number(assignment.technicianId), reason:assignment.reason
      }})
    } catch (e) {
      if (e.status === 409) await getOrder(current.id)
      throw e
    }
    await getOrder(current.id)
    await load()
    feedback.value = '工单已更新'
  })
}
function openEdit(type,row) {
  error.value = ''
  edit.value = type === 'equipment'
    ? { type,id:row?.id, data:{code:'',name:'',category:'',building:'',floor:'',enabled:true,...row} }
    : { type,id:row?.id, data:{username:'',displayName:'',role:'REPORTER',enabled:true,...row,password:''} }
}
function saveEdit() {
  return attempt(async () => {
    const form = edit.value
    await request('/'+form.type+(form.id ? '/'+form.id : ''),{method:form.id ? 'PATCH':'POST',body:form.data})
    edit.value = null
    await load()
    feedback.value = '已保存'
  })
}
onMounted(() => { if (session.value) load() })
onBeforeUnmount(dismissOrder)
</script>

<template>
  <main v-if="!session" class="login-layout">
    <section class="login-story">
      <div class="brand"><span class="brand-icon">修</span> 园区设备报修系统</div>
      <div class="login-title">
        <div class="story-badge">主管工作台 · 桌面端</div>
        <h1>园区运维与工单调度</h1>
        <p>统一管理园区设备台账、报修工单手动派单、全流程状态时间线、维修物料库存预警与处理时效统计。</p>
        <div class="story-pills">
          <span class="story-pill">手动派单与改派</span>
          <span class="story-pill">工单闭环与返工追踪</span>
          <span class="story-pill">物料出入库与低库存预警</span>
          <span class="story-pill">小程序双端实时同步</span>
        </div>
      </div>
      <div class="story-line"></div>
    </section>
    <section class="login-panel">
      <form class="login-form" @submit.prevent="login">
        <div class="login-form-head">
          <h2>主管登录</h2>
          <p>请使用主管账号登录本地运维工作台</p>
        </div>
        <label>账号<input v-model.trim="loginForm.username" autocomplete="username" placeholder="请输入主管账号" required></label>
        <label>密码<input v-model="loginForm.password" type="password" autocomplete="current-password" placeholder="请输入登录密码" required></label>
        <p v-if="error" class="error" role="alert">{{error}}</p>
        <button class="primary" :disabled="busy">{{busy ? '正在登录…' : '立即登录'}}</button>
      </form>
    </section>
  </main>

  <div v-else class="layout">
    <aside class="rail">
      <div>
        <div class="brand"><span class="brand-icon">修</span> 园区设备报修</div>
        <div class="rail-sub">主管运维工作台</div>
      </div>
      <nav aria-label="主管后台导航">
        <button v-for="(name,key) in tabs" :key="key" :class="{selected:active===key}" @click="select(key)">{{name}}</button>
      </nav>
      <div class="rail-footer">
        <div class="rail-user">
          <strong>{{session.displayName}}</strong>
          <small>园区主管</small>
        </div>
        <button class="ghost" @click="logout" :disabled="busy">退出</button>
      </div>
    </aside>

    <main class="workspace">
      <header class="page-banner">
        <div>
          <button v-if="history" class="back" @click="select('equipment')">← 返回设备台账</button>
          <div class="banner-badge">{{history ? '设备维修档案' : '园区运维中心'}}</div>
          <h1>{{title}}</h1>
          <p v-if="history">{{history.code}} · {{history.name}}（{{history.building}} · {{history.floor}}）</p>
          <p v-else-if="active==='orders'">查看报修单、手动指派或改派维修员，核对现场图片与完整时间线</p>
          <p v-else-if="active==='equipment'">维护园区设备编号、类别、楼栋位置与启用状态</p>
          <p v-else-if="active==='materials'">登记维修物料入库与出库，监控低库存预警并追溯流水明细</p>
          <p v-else-if="active==='accounts'">维护报修人与维修员账号及启停状态</p>
          <p v-else-if="active==='statistics'">按结单日期统计平均处理时长，实时监测当前超时积压工单</p>
        </div>
        <button v-if="active==='equipment'||active==='accounts'" class="primary" @click="openEdit(active)">+ {{active==='equipment'?'新增设备':'新增账号'}}</button>
      </header>

      <div v-if="error && !order && !edit" class="error" role="alert">
        <span>{{error}}</span>
        <button v-if="active!=='materials'" class="secondary" @click="load" :disabled="loading">重试</button>
      </div>
      <p v-if="feedback && !order" class="feedback" role="status">{{feedback}}</p>

      <Materials v-if="active==='materials'" :request="request" :describe="describe" :date-time="dateTime" />

      <section v-else-if="active==='statistics'" aria-label="工单统计">
        <form class="toolbar card" @submit.prevent="load">
          <div class="toolbar-group">
            <label>起始日期 <input type="date" v-model="dates.start" required></label>
            <label>结束日期 <input type="date" v-model="dates.end" :min="dates.start" required></label>
          </div>
          <button class="primary" :disabled="loading">{{loading ? '统计中…' : '查询统计'}}</button>
        </form>
        <p v-if="loading" class="empty card" style="margin-top:16px;">正在加载统计数据…</p>
        <div v-else-if="stats" class="metrics">
          <article class="card"><p>平均处理时长</p><strong>{{duration}}</strong><small>从报修提交到最终结单，含返工耗时</small></article>
          <article class="card"><p>期间已结单</p><strong>{{stats.closedCount}} <small>单</small></strong><small>按所选日期范围内的结单时间统计</small></article>
          <article class="card"><p>当前超时工单</p><strong>{{stats.overdueCount}} <small>单</small></strong><small>创建超过 24 小时且尚未关闭</small></article>
        </div>
      </section>

      <template v-else>
        <div v-if="active==='orders'" class="kpi-strip">
          <div class="kpi-card">
            <span class="kpi-label">筛选工单总数</span>
            <strong class="kpi-value">{{total}}</strong>
            <span class="kpi-sub">{{status ? labels[status] : '全部状态'}}</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">本页待派/待接</span>
            <strong class="kpi-value">{{orderSummary.pending}}</strong>
            <span class="kpi-sub">需主管派单或维修员接单</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">本页维修/待验收</span>
            <strong class="kpi-value">{{orderSummary.repairing + orderSummary.review}}</strong>
            <span class="kpi-sub">维修中 {{orderSummary.repairing}} · 待验收 {{orderSummary.review}}</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">本页已关闭</span>
            <strong class="kpi-value">{{orderSummary.closed}}</strong>
            <span class="kpi-sub">已完成闭环归档</span>
          </div>
        </div>

        <section class="card">
          <div v-if="active==='orders'" class="toolbar">
            <div class="chips" role="tablist" aria-label="工单状态筛选">
              <button type="button" class="chip" :class="{active:status===''}" @click="pickStatus('')">全部状态</button>
              <button v-for="(label,key) in labels" :key="key" type="button" class="chip" :class="{active:status===key}" @click="pickStatus(key)">{{label}}</button>
            </div>
            <button class="secondary" @click="load" :disabled="loading">{{loading ? '刷新中…' : '刷新列表'}}</button>
          </div>
          <form v-if="active==='equipment'" class="toolbar" @submit.prevent="load">
            <div class="toolbar-group">
              <label>设备搜索 <input v-model="keyword" maxlength="100" placeholder="输入设备名称或编号"></label>
              <button class="secondary" :disabled="loading">搜索</button>
            </div>
          </form>

          <p class="empty" v-if="loading">正在加载数据…</p>
          <p class="empty" v-else-if="!rows.length">暂无{{active==='orders'?'工单':active==='accounts'?'账号':'设备'}}记录</p>
          <div v-else class="table-wrap">
            <table v-if="active==='orders'">
              <thead><tr><th>设备及工单编号</th><th>状态</th><th>报修人</th><th>维修员</th><th>报修时间</th><th>操作</th></tr></thead>
              <tbody>
                <tr v-for="row in rows" :key="row.id">
                  <td><b>{{row.equipmentName}}</b><small class="number">{{row.orderNo}}</small></td>
                  <td><span :class="['state',row.status]">{{labels[row.status]}}</span></td>
                  <td>{{row.reporterName}}</td>
                  <td>{{row.assigneeName||'待指派'}}</td>
                  <td>{{dateTime(row.createdAt)}}</td>
                  <td><button class="link" :disabled="busy" @click="attempt(()=>getOrder(row.id))">查看详情</button></td>
                </tr>
              </tbody>
            </table>
            <table v-else-if="active==='equipment'">
              <thead><tr><th>编号</th><th>名称</th><th>类别</th><th>位置</th><th>状态</th><th>操作</th></tr></thead>
              <tbody>
                <tr v-for="row in rows" :key="row.id">
                  <td><span class="number" style="margin-top:0;font-size:.82rem;color:#2c355d;">{{row.code}}</span></td>
                  <td><b>{{row.name}}</b></td>
                  <td>{{row.category}}</td>
                  <td>{{row.building}} · {{row.floor}}</td>
                  <td><span :class="['state', row.enabled ? 'OK' : 'OFF']">{{row.enabled?'启用':'停用'}}</span></td>
                  <td><div class="row-actions"><button class="link" @click="openEdit('equipment',row)">编辑</button><button class="link" @click="deviceHistory(row)">历史工单</button></div></td>
                </tr>
              </tbody>
            </table>
            <table v-else>
              <thead><tr><th>账号</th><th>名称</th><th>角色</th><th>状态</th><th>操作</th></tr></thead>
              <tbody>
                <tr v-for="row in rows" :key="row.id">
                  <td><b>{{row.username}}</b></td>
                  <td>{{row.displayName}}</td>
                  <td>{{roleText(row.role)}}</td>
                  <td><span :class="['state', row.enabled ? 'OK' : 'OFF']">{{row.enabled?'启用':'停用'}}</span></td>
                  <td><button class="link" @click="openEdit('accounts',row)">编辑</button></td>
                </tr>
              </tbody>
            </table>
          </div>
          <footer class="pagination" v-if="active==='orders' && total">
            <span>共 {{total}} 单 · 第 {{page}} 页</span>
            <button class="secondary" :disabled="page===1||loading" @click="page--;load()">上一页</button>
            <button class="secondary" :disabled="page*size>=total||loading" @click="page++;load()">下一页</button>
          </footer>
        </section>
      </template>
    </main>

    <div v-if="order" class="overlay" @click.self="dismissOrder">
      <section class="drawer" role="dialog" aria-modal="true" aria-label="工单详情" @keydown.esc="dismissOrder">
        <header class="drawer-hero">
          <div>
            <span :class="['state',order.status]">{{labels[order.status]}}</span>
            <h2>{{order.equipmentName}}</h2>
            <p class="order-id">工单号：{{order.orderNo}}</p>
          </div>
          <button class="ghost" @click="dismissOrder">关闭</button>
        </header>

        <div class="drawer-body">
          <div class="stepper">
            <div class="step-node" :class="{done: stepMap[order.status] >= 1}"><span>1</span>已报修</div>
            <div class="step-line" :class="{done: stepMap[order.status] >= 2}"></div>
            <div class="step-node" :class="{done: stepMap[order.status] >= 2}"><span>2</span>已派单</div>
            <div class="step-line" :class="{done: stepMap[order.status] >= 3}"></div>
            <div class="step-node" :class="{done: stepMap[order.status] >= 3}"><span>3</span>维修中</div>
            <div class="step-line" :class="{done: stepMap[order.status] >= 4}"></div>
            <div class="step-node" :class="{done: stepMap[order.status] >= 4}"><span>4</span>{{order.status==='CLOSED'?'已结单':'待验收'}}</div>
          </div>

          <dl class="facts">
            <div><dt>设备位置</dt><dd>{{order.building}} · {{order.floor}}</dd></div>
            <div><dt>报修人</dt><dd>{{order.reporterName}}</dd></div>
            <div><dt>当前维修员</dt><dd>{{order.assigneeName||'待指派'}}</dd></div>
            <div><dt>报修时间</dt><dd>{{dateTime(order.createdAt)}}</dd></div>
          </dl>

          <div class="note-box">
            <h3>故障描述</h3>
            <p class="note">{{order.description}}</p>
          </div>

          <p v-if="error" class="error" role="alert">{{error}}</p>
          <p v-if="feedback" class="feedback" role="status">{{feedback}}</p>

          <form v-if="order.allowedActions.length" class="assign-form" @submit.prevent="assign">
            <h3>手动{{actions[order.allowedActions[0]]}}</h3>
            <label>选择维修员
              <select v-model="assignment.technicianId" required>
                <option value="" disabled>请选择维修员</option>
                <option v-for="tech in technicians" :key="tech.id" :value="tech.id">{{tech.displayName}}</option>
              </select>
            </label>
            <p v-if="!technicians.length" class="muted">暂无可选的维修员</p>
            <label v-if="order.allowedActions[0]==='REASSIGN'">改派原因
              <textarea v-model="assignment.reason" maxlength="500" placeholder="请说明改派原因" required></textarea>
            </label>
            <button class="primary" :disabled="busy||!technicians.length">确认{{actions[order.allowedActions[0]]}}</button>
          </form>

          <div>
            <h3 style="margin-bottom:10px;">工单时间线（{{order.events.length}} 条记录）</h3>
            <ol class="timeline">
              <li v-for="event in order.events" :key="event.id">
                <div class="timeline-top">
                  <b>{{actions[event.action]}}</b>
                  <span class="muted">{{event.actorName}}</span>
                </div>
                <small>{{dateTime(event.createdAt)}}</small>
                <p v-if="event.oldAssigneeName && event.action==='REASSIGN'" class="note">改派：{{event.oldAssigneeName}} → {{event.newAssigneeName}}</p>
                <p v-else-if="event.action==='ASSIGN'" class="note">指派给 {{event.newAssigneeName}}</p>
                <p v-if="event.note && event.action!=='CREATE'" class="note">{{event.note}}</p>
                <div v-if="event.attachmentIds.length" class="photos">
                  <template v-for="id in event.attachmentIds" :key="id">
                    <a v-if="images[id]" :href="images[id]" target="_blank" rel="noopener"><img :src="images[id]" alt="工单图片"></a>
                  </template>
                </div>
              </li>
            </ol>
          </div>
        </div>
      </section>
    </div>

    <div v-if="edit" class="overlay center" @click.self="edit=null">
      <form class="card edit" role="dialog" aria-modal="true" :aria-label="edit.id?'编辑':'新增'" @submit.prevent="saveEdit" @keydown.esc="edit=null">
        <header>
          <h2>{{edit.id?'编辑':'新增'}}{{edit.type==='equipment'?'设备':'账号'}}</h2>
          <button type="button" class="secondary" @click="edit=null">关闭</button>
        </header>
        <template v-if="edit.type==='equipment'">
          <label>设备编号<input v-model.trim="edit.data.code" maxlength="40" required></label>
          <label>设备名称<input v-model.trim="edit.data.name" maxlength="100" required></label>
          <label>设备类别<input v-model.trim="edit.data.category" maxlength="60" required></label>
          <label>楼栋<input v-model.trim="edit.data.building" maxlength="80" required></label>
          <label>楼层<input v-model.trim="edit.data.floor" maxlength="20" placeholder="如 B1" required></label>
        </template>
        <template v-else>
          <label>登录账号<input v-model.trim="edit.data.username" pattern="[a-zA-Z0-9_.\-]{3,40}" required></label>
          <label>显示名称<input v-model.trim="edit.data.displayName" maxlength="60" required></label>
          <label>角色<select v-model="edit.data.role" :disabled="Boolean(edit.id)"><option value="REPORTER">报修人</option><option value="TECH">维修员</option></select></label>
          <label>{{edit.id?'新密码（留空则保留）':'初始密码'}}<input v-model="edit.data.password" type="password" autocomplete="new-password" minlength="8" maxlength="72" :required="!edit.id"></label>
        </template>
        <label class="check"><input v-model="edit.data.enabled" type="checkbox"> 启用该{{edit.type==='equipment'?'设备':'账号'}}</label>
        <p v-if="error" class="error" role="alert">{{error}}</p>
        <button class="primary" :disabled="busy">保存</button>
      </form>
    </div>
  </div>
</template>
