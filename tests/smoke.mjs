import assert from 'node:assert/strict'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { randomUUID } from 'node:crypto'
import { dirname } from 'node:path'

const base = process.env.REPAIR_API || 'http://127.0.0.1:8080/api'
const password = process.env.REPAIR_DEMO_PASSWORD || 'Demo2026!'
const output = process.env.REPAIR_TEST_STATE || 'data/test-state.json'
const photo = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aEu0AAAAASUVORK5CYII=','base64')
async function api(path, { token, method='GET', body, expect=200, file=false } = {}) {
  const headers = token ? {Authorization:'Bearer '+token} : {}
  if (body && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(body)
  }
  const response = await fetch(base+path,{method,headers,body})
  if (expect !== null && response.status !== expect) {
    throw new Error(method+' '+path+' expected '+expect+', got '+response.status+' '+await response.text())
  }
  if (file) return Buffer.from(await response.arrayBuffer())
  if (response.status===204) return null
  const result = await response.json()
  return expect===null ? {status:response.status,result} : result
}
const login = (username,clientType,expect=200) => api('/sessions',{method:'POST',body:{username,password,clientType},expect})
const get = (path,token,expect=200) => api(path,{token,expect})
const action = (token, order, name, fields={}, expect=200) => api('/orders/'+order.id+'/actions',{
  token,method:'POST',body:{action:name,version:order.version,...fields},expect
})
const create = (token, fields, expect=201) => api('/orders',{token,method:'POST',body:fields,expect})
async function upload(token,bytes=photo,expect=201) {
  const body=new FormData()
  body.append('file',new Blob([bytes],{type:'image/png'}),'sample.png')
  return api('/attachments',{token,method:'POST',body,expect})
}
async function run() {
  const supervisor = (await login('supervisor','WEB')).token
  if (process.argv.includes('--after-restart')) {
    const saved = JSON.parse(await readFile(output,'utf8'))
    const order = await get('/orders/'+saved.id,supervisor)
    assert.equal(order.orderNo,saved.orderNo)
    assert.equal(order.events.length,saved.eventCount)
    assert((await api('/attachments/'+saved.file+'/content',{token:supervisor,file:true})).equals(photo))
    assert((await get('/equipment',supervisor)).some(device=>device.id===order.equipmentId))
    console.log('PASS T10 服务重启后设备、工单、事件和原图仍可读取')
    return
  }

  const reporter = (await login('reporter1','MINI')).token
  const other = (await login('reporter2','MINI')).token
  const tech = (await login('tech1','MINI')).token
  const tech2 = (await login('tech2','MINI')).token
  await login('reporter1','WEB',403)
  await login('supervisor','MINI',403)
  const disposableSession = (await login('reporter1','MINI')).token
  await api('/sessions/current',{method:'DELETE',token:disposableSession,expect:204})
  await get('/orders',disposableSession,401)
  console.log('PASS T07 API 登录入口、退出和旧令牌失效')

  const candidates = await get('/technicians',supervisor)
  const { id:techId } = await get('/me',tech)
  const { id:tech2Id } = await get('/me',tech2)
  assert(candidates.some(value=>value.id===techId && value.displayName))
  const devices = await get('/equipment',supervisor)
  const device = devices.find(value=>value.code==='EQ-001')
  const deactivated = devices.find(value=>value.code==='EQ-003')
  assert((await get('/equipment?keyword=eq-001',reporter)).some(value=>value.id===device.id))
  assert(!(await get('/equipment',reporter)).some(value=>value.id===deactivated.id))
  const fields = {equipmentId:device.id,description:'测试工单',attachmentIds:[]}
  await create(reporter,{...fields,description:'　 ',requestId:randomUUID()},400)
  await create(reporter,{...fields,equipmentId:deactivated.id,requestId:randomUUID()},400)
  await upload(reporter,Buffer.from('非图片'),400)
  const suffix = randomUUID().slice(0,8)
  const scratch = await api('/equipment',{method:'POST',token:supervisor,expect:201,body:{
    code:'TEST-'+suffix,name:'临时测试设备',category:'测试',building:'测试楼',floor:'B1'
  }})
  const account = await api('/accounts',{method:'POST',token:supervisor,expect:201,body:{
    username:'test-'+suffix,displayName:'测试报修人',role:'REPORTER',password
  }})
  const accountToken = (await login(account.username,'MINI')).token
  const edit = await api('/accounts/'+account.id,{method:'PATCH',token:supervisor,body:{displayName:'已修改',enabled:false}})
  assert.equal(edit.displayName,'已修改')
  await get('/orders',accountToken,401)
  console.log('PASS 设备和账号新增、账号编辑、停用与会话失效')

  const file = (await upload(reporter)).id
  const original = {...fields,attachmentIds:[file],requestId:randomUUID()}
  const collision = await Promise.all([create(reporter,original),create(reporter,original)])
  let main = collision[0]
  assert.equal(collision[1].id,main.id)
  assert.equal(main.events.length,1)
  await create(reporter,{...original,description:'不同内容'},409)
  await create(other,{...original,requestId:randomUUID()},400)
  await get('/orders/'+main.id,other,403)
  await action(other,main,'CLOSE',{},403)
  assert.equal((await get('/orders/'+main.id,reporter)).version,0)
  assert((await api('/attachments/'+file+'/content',{token:reporter,file:true})).equals(photo))
  await get('/attachments/'+file+'/content',other,403)
  console.log('PASS T04 数据归属和图片权限')
  console.log('PASS T09 建单重复请求与键冲突')

  main = await action(supervisor,main,'ASSIGN',{technicianId:techId})
  const claims = await Promise.all([
    action(tech,main,'ACCEPT',{},null),action(tech,main,'ACCEPT',{},null)
  ])
  assert.deepEqual(claims.map(item=>item.status).sort(),[200,409])
  main = claims.find(item=>item.status===200).result
  assert.equal(main.events.filter(value=>value.action==='ACCEPT').length,1)
  console.log('PASS T06 并发接单仅一次生效')
  const repairPhoto = (await upload(tech)).id
  const repairInput = {result:'更换灯管并复测',attachmentIds:[repairPhoto]}
  const submitted = await action(tech,main,'SUBMIT',repairInput)
  await action(tech,main,'SUBMIT',repairInput,409)
  assert.equal((await get('/orders/'+main.id,tech)).events.filter(value=>value.action==='SUBMIT').length,1)
  console.log('PASS T09 维修提交响应丢失后的查单与旧版本拦截')
  main = await action(reporter,submitted,'CLOSE')
  assert.equal(main.status,'CLOSED')
  assert.equal(main.events.length,5)
  for (const token of [reporter,tech,supervisor]) {
    const view = await get('/orders/'+main.id,token)
    assert.equal(view.orderNo,main.orderNo)
    assert.equal(view.status,'CLOSED')
    assert.equal(view.events.length,5)
    assert((await api('/attachments/'+repairPhoto+'/content',{token,file:true})).equals(photo))
  }
  console.log('PASS T01 主流程五条事件及 T08 跨角色接口数据一致')

  const switched = await create(reporter,{...fields,equipmentId:scratch.id,requestId:randomUUID()})
  let rerouted = await action(supervisor,switched,'ASSIGN',{technicianId:techId})
  rerouted = await action(supervisor,rerouted,'REASSIGN',{technicianId:tech2Id,reason:'改派测试'})
  assert.equal(rerouted.events.at(-1).note,'改派测试')
  assert(!(await get('/orders?size=100',tech)).items.some(value=>value.id===rerouted.id))
  await get('/orders/'+rerouted.id,tech,403)
  await action(tech,rerouted,'ACCEPT',{},403)
  console.log('PASS T02 改派和原维修员权限撤回')

  await api('/equipment/'+scratch.id,{token:supervisor,method:'PATCH',body:{enabled:false}})
  await create(reporter,{...fields,equipmentId:scratch.id,requestId:randomUUID()},400)
  rerouted = await action(tech2,rerouted,'ACCEPT')
  console.log('PASS T05 停用设备不影响原工单，空白描述与停用设备建单被拒')
  const first = (await upload(tech2)).id
  const second = (await upload(tech2)).id
  rerouted = await action(tech2,rerouted,'SUBMIT',{result:'第一次结果',attachmentIds:[first]})
  await get('/attachments/'+first+'/content',tech,403)
  rerouted = await action(reporter,rerouted,'RETURN',{reason:'复测不通过'})
  rerouted = await action(tech2,rerouted,'SUBMIT',{result:'第二次结果',attachmentIds:[second]})
  rerouted = await action(reporter,rerouted,'CLOSE')
  assert.equal(rerouted.id,switched.id)
  assert.deepEqual(rerouted.events.filter(value=>value.action==='SUBMIT').map(value=>value.attachmentIds),[[first],[second]])
  assert.equal(rerouted.events.find(value=>value.action==='RETURN').note,'复测不通过')
  console.log('PASS T03 返工后两轮结果、照片和退回原因均保留')
  const today = new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date())
  const statistics = await get('/orders/statistics?start='+today+'&end='+today,supervisor)
  assert(statistics.closedCount>=2 && statistics.averageSeconds>=0 && statistics.overdueCount>=0)
  const history = await get('/orders?equipmentId='+scratch.id,supervisor)
  assert(history.items.some(value=>value.id===rerouted.id))
  await get('/orders/statistics?start='+today+'&end='+today,tech,403)
  console.log('PASS F10 日期统计、设备历史和主管访问权限')

  await mkdir(dirname(output),{recursive:true})
  await writeFile(output,JSON.stringify({id:main.id,orderNo:main.orderNo,eventCount:main.events.length,file:repairPhoto}))

}
await run()
