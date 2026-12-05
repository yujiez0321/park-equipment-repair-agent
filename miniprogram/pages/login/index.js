const api = require('../../lib/api')
const roles = [
  { value: 'TECH', label: '维修员', desc: '接单反馈与查库存' },
  { value: 'REPORTER', label: '报修人', desc: '提交报修与验收' }
]

Page({
  data: { username: '', password: '', busy: false, error: '', roles, roleIndex: 0 },
  onLoad() { if (api.session()) wx.reLaunch({ url: '/pages/list/index' }) },
  input(event) { this.setData({ [event.currentTarget.dataset.field]: event.detail.value, error: '' }) },
  selectRole(event) { this.setData({ roleIndex: Number(event.detail.value) }) },
  pickRole(event) {
    if (this.data.busy) return
    this.setData({ roleIndex: Number(event.currentTarget.dataset.index) })
  },
  async login() {
    if (this.data.busy) return
    const username = this.data.username.trim()
    if (!username || !this.data.password) return this.setData({ error: '请输入账号和密码' })
    this.setData({ busy: true, error: '' })
    try {
      const body = { username, password: this.data.password, clientType: 'MINI' }
      if (username === '1') body.demoRole = roles[this.data.roleIndex].value
      const result = await api.request('/sessions', 'POST', body)
      api.saveSession({ ...result, account: result.account || username.toLowerCase() })
      this.setData({ password: '' })
      wx.reLaunch({ url: '/pages/list/index' })
    } catch (error) { this.setData({ error: error.message }) }
    finally { this.setData({ busy: false }) }
  }
})
