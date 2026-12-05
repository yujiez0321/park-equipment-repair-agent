const api = require('../../lib/api')

Page({
  data: { keyword: '', rows: [], displayRows: [], lowCount: 0, onlyLow: false, loading: false, error: '' },

  onShow() { this.load(this.data.keyword) },
  onPullDownRefresh() { this.load(this.data.keyword).finally(() => wx.stopPullDownRefresh()) },
  input(event) { this.setData({ keyword: event.detail.value }) },
  search() { this.load(this.data.keyword) },
  switchMode(event) {
    const onlyLow = event.currentTarget.dataset.mode === 'low'
    if (onlyLow === this.data.onlyLow) return
    this.setData({ onlyLow, displayRows: this.filterRows(this.data.rows, onlyLow) })
  },
  filterRows(rows, onlyLow) {
    return onlyLow ? rows.filter(item => item.quantity <= item.minimumQuantity) : rows
  },

  async load(keyword) {
    const current = api.session()
    if (!current) return wx.reLaunch({ url: '/pages/login/index' })
    if (current.role !== 'TECH') return wx.reLaunch({ url: '/pages/list/index' })

    const ticket = this.ticket = (this.ticket || 0) + 1
    this.setData({ loading: true, error: '', rows: [], displayRows: [], lowCount: 0 })
    try {
      const rows = await api.request('/materials?keyword=' + encodeURIComponent(keyword.trim()))
      if (ticket === this.ticket) {
        const lowCount = rows.filter(item => item.quantity <= item.minimumQuantity).length
        this.setData({ rows, lowCount, displayRows: this.filterRows(rows, this.data.onlyLow) })
      }
    } catch (e) {
      if (ticket === this.ticket) this.setData({ error: e.message })
    } finally {
      if (ticket === this.ticket) this.setData({ loading: false })
    }
  }
})
