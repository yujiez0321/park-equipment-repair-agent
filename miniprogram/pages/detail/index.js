const api = require('../../lib/api')
const forms = require('../../lib/forms')
const sameIds = (a, b) => a.slice().sort((x, y) => x - y).join(',') === b.slice().sort((x, y) => x - y).join(',')
const stepMap = { NEW: 1, ASSIGNED: 2, REPAIRING: 3, REVIEW: 4, CLOSED: 4 }

Page({
  data: { order: null, photos: [], previews: {}, result: '', reason: '', form: '', busy: false, picking: false, loading: false, error: '', stale: false },
  onLoad(query) {
    if (!api.session()) return wx.reLaunch({ url: '/pages/login/index' })
    if (!/^\d+$/.test(query.id || '')) return wx.reLaunch({ url: '/pages/list/index' })
    this.id = query.id
    this.key = forms.draftKey('repair.' + this.id)
    this.load()
  },
  onPullDownRefresh() { this.load().finally(() => wx.stopPullDownRefresh()) },
  refresh() { this.load() },
  async load() {
    if (this.data.busy || this.data.loading) return
    this.setData({ loading: true, error: '' })
    try { this.render(await api.request('/orders/' + this.id)) }
    catch (e) { this.handle(e) }
    finally { this.setData({ loading: false }) }
  },
  handle(error) {
    if (error.status === 403) {
      this.setData({ order: null, previews: {}, form: '', error: error.message })
      wx.showToast({ title: '工单权限已变化', icon: 'none' })
      if (getCurrentPages().length > 1) wx.navigateBack()
      else wx.reLaunch({ url: '/pages/list/index' })
      return
    }
    this.setData({ error: error.message })
  },
  render(order) {
    const events = order.events.map(event => ({ ...event, label: forms.actions[event.action], time: forms.dateTime(event.createdAt) }))
    const current = {
      ...order, events, time: forms.dateTime(order.createdAt), stateLabel: forms.states[order.status],
      stepIndex: stepMap[order.status] || 1,
      canAccept: order.allowedActions.includes('ACCEPT'), canSubmit: order.allowedActions.includes('SUBMIT'),
      canReview: order.allowedActions.includes('CLOSE')
    }
    let draft = forms.readDraft(this.key)
    if (draft && this.sent(order, draft)) {
      forms.clearDraft(this.key, draft.photos)
      draft = null
    }
    const stale = Boolean(draft && draft.version !== order.version)
    if ((this.data.form === 'SUBMIT' && (!current.canSubmit || stale)) ||
        (this.data.form === 'RETURN' && !current.canReview)) this.setData({ form: '', reason: '' })
    this.setData({ order: current, result: draft?.result || '', photos: draft?.photos || [], stale })
    this.refreshImages(events)
  },
  sent(order, draft) {
    if (!draft.pending) return false
    return order.events.some(event => event.action === 'SUBMIT' && event.seq === draft.version + 1 &&
      event.note === draft.pending.result && sameIds(event.attachmentIds, draft.pending.attachmentIds))
  },
  async refreshImages(events) {
    const order = this.data.order
    for (const event of events) {
      for (const id of event.attachmentIds) {
        if (!this.data.order || this.data.order.version !== order.version) return
        if (this.data.previews[id]) continue
        try {
          const path = await api.download(id)
          if (this.data.order?.version === order.version) this.setData({ previews: { ...this.data.previews, [id]: path } })
        } catch (e) {
          if (this.data.order?.version === order.version) this.handle(e)
          if (e.status === 403) return
        }
      }
    }
  },
  preview(event) {
    const current = this.data.previews[event.currentTarget.dataset.id]
    if (current) wx.previewImage({ current, urls: Object.values(this.data.previews) })
  },
  openForm(event) {
    if (this.data.busy) return
    const form = event.currentTarget.dataset.action
    if (form === 'SUBMIT' && this.data.stale) return
    this.setData({ form, error: '' })
  },
  cancelForm() {
    if (!this.data.busy && !this.data.picking) this.setData({ form: '', error: '' })
  },
  discard() {
    if (this.data.busy) return
    forms.clearDraft(this.key, this.data.photos)
    this.setData({ result: '', photos: [], stale: false, error: '' })
  },
  input(event) {
    this.setData({ [event.currentTarget.dataset.field]: event.detail.value })
    if (event.currentTarget.dataset.field === 'result') this.persist(null)
  },
  persist(pending) {
    forms.saveDraft(this.key, { version: this.data.order.version, result: this.data.result, photos: this.data.photos, pending })
  },
  photos() { return forms.collectPhotos(this, () => this.persist(null)) },
  remove(event) { forms.removePhoto(this, event, () => this.persist(null)) },
  act(event) {
    const action = event.currentTarget.dataset.action || this.data.form
    if (action === 'CLOSE') {
      wx.showModal({
        title: '确认验收结单', content: '确认维修已完成并关闭此工单？',
        success: answer => { if (answer.confirm) this.change(action) }
      })
    } else this.change(action)
  },
  async change(action) {
    if (this.data.busy || this.data.loading || this.data.picking || !this.data.order) return
    const { id, version } = this.data.order
    this.setData({ busy: true, error: '' })
    try {
      const input = { action, version }
      if (action === 'RETURN') input.reason = forms.validText(this.data.reason, '退回原因')
      if (action === 'SUBMIT') {
        const previous = forms.readDraft(this.key)
        const current = await api.request('/orders/' + id)
        if (previous && this.sent(current, previous)) {
          this.setData({ form: '' })
          this.render(current)
          wx.showToast({ title: '维修反馈已提交', icon: 'none' })
          return
        }
        if (current.version !== version || !current.allowedActions.includes('SUBMIT')) {
          this.render(current)
          throw new Error('工单已变化，请查看最新记录')
        }
        input.result = forms.validText(this.data.result, '维修结果')
        input.attachmentIds = await forms.uploadPhotos(this, () => this.persist(null))
        this.persist({ result: input.result, attachmentIds: input.attachmentIds })
      }
      const result = await api.request('/orders/' + id + '/actions', 'POST', input)
      if (action === 'SUBMIT') forms.clearDraft(this.key, this.data.photos)
      this.setData({ form: '', reason: '' })
      this.render(result)
      wx.showToast({ title: '工单已更新', icon: 'none' })
    } catch (e) {
      if (e.status === 409) {
        try { this.render(await api.request('/orders/' + id)) }
        catch (refreshError) { this.handle(refreshError); return }
      }
      if (action === 'SUBMIT' && !e.status) {
        this.handle(new Error(e.message + '。再次提交时会先核对服务端记录。'))
      } else this.handle(e)
    } finally { this.setData({ busy: false }) }
  }
})
