const api = require('../../lib/api')
const forms = require('../../lib/forms')
Page({
  data: { keyword: '', devices: [], device: null, description: '', photos: [], busy: false, picking: false, loading: false, error: '' },
  onLoad() {
    if (api.session()?.role !== 'REPORTER') return wx.reLaunch({ url: '/pages/list/index' })
    this.key = forms.draftKey('create')
    const draft = forms.readDraft(this.key)
    if (draft) this.setData({ device: draft.device, description: draft.description, photos: draft.photos })
    this.submission = draft?.submission || null
    this.search()
  },
  persist() {
    forms.saveDraft(this.key, { device: this.data.device, description: this.data.description, photos: this.data.photos, submission: this.submission })
  },
  keyword(event) { this.setData({ keyword: event.detail.value }) },
  input(event) {
    this.setData({ description: event.detail.value })
    this.persist()
  },
  select(event) {
    if (this.data.busy) return
    const device = this.data.devices.find(item => item.id === Number(event.currentTarget.dataset.id))
    if (device) { this.setData({ device, error: '' }); this.persist() }
  },
  async search() {
    if (this.data.loading || this.data.busy) return
    this.setData({ loading: true, error: '' })
    try { this.setData({ devices: await api.request('/equipment?keyword=' + encodeURIComponent(this.data.keyword.trim())) }) }
    catch (error) { this.setData({ error: error.message }) }
    finally { this.setData({ loading: false }) }
  },
  photos() { return forms.collectPhotos(this, () => this.persist()) },
  remove(event) { forms.removePhoto(this, event, () => this.persist()) },
  async submit() {
    if (this.data.busy || this.data.picking) return
    const device = this.data.device
    if (!device) return this.setData({ error: '请先选择设备' })
    this.setData({ busy: true, error: '' })
    try {
      const description = forms.validText(this.data.description, '故障描述')
      const attachmentIds = await forms.uploadPhotos(this, () => this.persist())
      const signature = JSON.stringify([device.id, description, attachmentIds])
      if (this.submission?.signature !== signature) this.submission = { signature, requestId: forms.uuid() }
      this.persist()
      const result = await api.request('/orders', 'POST', { equipmentId: device.id, description, attachmentIds, requestId: this.submission.requestId })
      forms.clearDraft(this.key, this.data.photos)
      wx.redirectTo({ url: '/pages/detail/index?id=' + result.id })
    } catch (error) { this.setData({ error: error.message + (error.status ? '' : '。草稿已保留，可重新提交。') }) }
    finally { this.setData({ busy: false }) }
  }
})
