const api = require('../../lib/api')
const { states, dateTime } = require('../../lib/forms')
const options = [{ value: '', label: '全部' }, ...Object.keys(states).map(value => ({ value, label: states[value] }))]

Page({
  data: { role: '', name: '', rows: [], options, option: 0, page: 1, total: 0, activeCount: 0, more: false, loading: false, error: '' },
  onShow() {
    const current = api.session()
    if (!current) return wx.reLaunch({ url: '/pages/login/index' })
    this.setData({ role: current.role, name: current.displayName })
    return this.load(true)
  },
  onPullDownRefresh() { this.load(true).finally(() => wx.stopPullDownRefresh()) },
  onReachBottom() { if (this.data.more) this.load(false) },
  filter(event) {
    this.setData({ option: Number(event.detail.value), rows: [], more: false })
    return this.load(true)
  },
  selectStatus(event) {
    const index = Number(event.currentTarget.dataset.index)
    if (index === this.data.option) return
    this.setData({ option: index, rows: [], more: false })
    return this.load(true)
  },
  refresh() { return this.load(true) },
  async load(reset) {
    if (!reset && this.data.loading) return
    const ticket = this.ticket = (this.ticket || 0) + 1
    const page = reset ? 1 : this.data.page + 1
    const status = options[this.data.option].value
    this.setData({ loading: true, error: '' })
    try {
      const data = await api.request('/orders?page=' + page + '&size=12&status=' + status)
      if (ticket !== this.ticket) return
      const mapped = data.items.map(item => ({ ...item, stateLabel: states[item.status], time: dateTime(item.createdAt) }))
      const rows = reset ? mapped : this.data.rows.concat(mapped)
      const activeCount = rows.filter(item => item.status !== 'CLOSED').length
      this.setData({ rows, page, total: data.total, activeCount, more: page * 12 < data.total })
    } catch (e) { if (ticket === this.ticket) this.setData({ error: e.message }) }
    finally { if (ticket === this.ticket) this.setData({ loading: false }) }
  },
  newOrder() { wx.navigateTo({ url: '/pages/create/index' }) },
  materials() { wx.navigateTo({ url: '/pages/materials/index' }) },
  open(event) { wx.navigateTo({ url: '/pages/detail/index?id=' + event.currentTarget.dataset.id }) },
  async logout() {
    try { await api.request('/sessions/current', 'DELETE') }
    catch (e) { if (e.status !== 401) return this.setData({ error: e.message }) }
    api.clearSession()
    wx.reLaunch({ url: '/pages/login/index' })
  }
})
