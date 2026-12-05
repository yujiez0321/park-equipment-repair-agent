// Runs the real mini program page handlers with a minimal wx host and a real local API.
const assert = require('node:assert/strict')
const { randomUUID } = require('node:crypto')
const config = require('../miniprogram/config')
config.apiOrigin = process.env.REPAIR_API_ORIGIN || config.apiOrigin
const base = config.apiOrigin + '/api'
const password = 'Demo2026!'
const storage = new Map()
let lost = null
let redirected = ''
let dropped = 0
let latestPage
global.Page = definition => { latestPage = definition }
global.wx = {
  getStorageSync: key => structuredClone(storage.get(key)),
  setStorageSync: (key,value) => storage.set(key,structuredClone(value)),
  removeStorageSync: key => storage.delete(key),
  redirectTo: ({url}) => { redirected = url },
  showToast() {},
  request(options) {
    fetch(options.url,{method:options.method,headers:{...options.header,'Content-Type':'application/json'},
      body:options.data ? JSON.stringify(options.data) : undefined})
      .then(async response => {
        const result = await response.json()
        const marker = options.data?.action || (options.method==='POST' && options.url.endsWith('/orders') ? 'CREATE' : '')
        if (marker===lost && response.ok) {
          lost = null
          dropped++
          options.fail({errMsg:'mock response loss after commit'})
        } else options.success({statusCode:response.status,data:result})
      }).catch(options.fail)
  }
}

function page(path) {
  require(path)
  const result = {...latestPage,data:structuredClone(latestPage.data)}
  result.setData = patch => Object.assign(result.data,structuredClone(patch))
  return result
}
async function call(path,{token,body}={}) {
  const response = await fetch(base+path,{method:body?'POST':'GET',
    headers:{...(token ? {Authorization:'Bearer '+token}:{}),'Content-Type':'application/json'},
    body:body ? JSON.stringify(body) : undefined})
  const data = await response.json()
  if (!response.ok) throw new Error(response.status+' '+JSON.stringify(data))
  return data
}
const login = (username,clientType='MINI') => call('/sessions',{body:{username,password,clientType}})

async function main() {
  const mini = require('../miniprogram/lib/api')
  const reporter = await login('reporter1')
  const technician = await login('tech1')
  const supervisor = await login('supervisor','WEB')
  const {id:technicianId} = await call('/me',{token:technician.token})
  mini.saveSession({...reporter,account:'reporter1'})

  const create = page('../miniprogram/pages/create/index')
  create.key = 'create-test'
  create.setData({device:(await call('/equipment',{token:reporter.token}))[0],description:'小程序重试 '+randomUUID()})
  lost = 'CREATE'
  await create.submit()
  assert.equal(dropped,1)
  const firstKey = storage.get(create.key).submission.requestId
  assert.match(create.data.error,/草稿已保留/)
  await create.submit()
  assert.equal(create.submission.requestId,firstKey)
  assert(!storage.has(create.key))
  const id = redirected.split('=').at(-1)
  assert.match(id,/^\d+$/)
  const reporterList = await call('/orders?size=100',{token:reporter.token})
  assert.equal(reporterList.items.filter(item=>item.description===create.data.description).length,1)
  console.log('PASS 小程序报修草稿重试沿用 requestId，服务器只创建一单')

  const action = (token,body)=>call('/orders/'+id+'/actions',{token,body})
  await action(supervisor.token,{action:'ASSIGN',version:0,technicianId})
  await action(technician.token,{action:'ACCEPT',version:1})
  mini.saveSession({...technician,account:'tech1'})

  const detail = page('../miniprogram/pages/detail/index')
  detail.id = id
  detail.key = 'repair-test'
  await detail.load()
  detail.setData({form:'SUBMIT',result:'小程序测试反馈，响应丢失后重试'})
  lost = 'SUBMIT'
  await detail.change('SUBMIT')
  assert.equal(dropped,2)
  assert(storage.get(detail.key).pending)
  await detail.change('SUBMIT')
  assert.equal(detail.data.order.status,'REVIEW')
  assert(!storage.has(detail.key))
  assert.equal(detail.data.order.events.filter(event=>event.action==='SUBMIT').length,1)
  console.log('PASS 小程序维修提交响应丢失后读取服务端事件，恢复状态且不重复反馈')

  mini.saveSession({...reporter,account:'reporter1'})
  await detail.load()
  detail.openForm({currentTarget:{dataset:{action:'RETURN'}}})
  detail.input({currentTarget:{dataset:{field:'reason'}},detail:{value:'复测仍有异响'}})
  await detail.load()
  assert.equal(detail.data.form,'RETURN')
  assert.equal(detail.data.reason,'复测仍有异响')
  detail.cancelForm()
  detail.openForm({currentTarget:{dataset:{action:'RETURN'}}})
  assert.equal(detail.data.reason,'复测仍有异响')
  await detail.change('RETURN')
  assert.equal(detail.data.form,'')
  assert.equal(detail.data.order.status,'REPAIRING')
  assert.equal(detail.data.order.events.at(-1).note,'复测仍有异响')
  console.log('PASS 报修人退回表单刷新、收起后仍保留原因，并成功退回工单')
  const reviewed = await action(technician.token,{action:'SUBMIT',version:detail.data.order.version,
    result:'返工完成，复测正常',attachmentIds:[]})
  const closed = await action(reporter.token,{action:'CLOSE',version:reviewed.version})
  assert.equal(closed.status,'CLOSED')
}
main().catch(error=>{ console.error(error); process.exitCode=1 })

