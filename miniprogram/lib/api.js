const { apiOrigin } = require('../config')
const api = apiOrigin.replace(/\/$/, '') + '/api'
const key = 'park.repair.session'
let redirecting = false

function session() { return wx.getStorageSync(key) || null }
function saveSession(value) { wx.setStorageSync(key, value); redirecting = false }
function clearSession() { wx.removeStorageSync(key) }
function headers() {
  const current = session()
  return current ? { Authorization: 'Bearer ' + current.token } : {}
}
function failure(response, token) {
  let data = response.data
  if (typeof data === 'string') {
    try { data = JSON.parse(data) } catch { data = {} }
  }
  if (response.statusCode === 401 && token && session()?.token === token && !redirecting) {
    redirecting = true
    clearSession()
    wx.reLaunch({ url: '/pages/login/index' })
  }
  return Object.assign(new Error(data?.message || '请求失败，请重试'), { status: response.statusCode })
}
function networkError() { return new Error('网络连接失败，请检查后重试') }
function request(path, method='GET', data) {
  return new Promise((resolve,reject) => {
    const token = session()?.token
    wx.request({
      url: api + path, method, data, header: headers(), timeout: 12000,
      success: response => response.statusCode >= 200 && response.statusCode < 300
        ? resolve(response.data) : reject(failure(response,token)),
      fail: () => reject(networkError())
    })
  })
}
function upload(path) {
  return new Promise((resolve,reject) => {
    const token = session()?.token
    wx.uploadFile({
      url:api+'/attachments', filePath:path, name:'file', header:headers(), timeout:20000,
      success(response) {
        if (response.statusCode !== 201) return reject(failure(response,token))
        try { resolve(JSON.parse(response.data).id) } catch { reject(new Error('图片上传结果无法读取')) }
      }, fail: () => reject(networkError())
    })
  })
}
function download(id) {
  return new Promise((resolve,reject) => {
    const token = session()?.token
    wx.downloadFile({
      url:api+'/attachments/'+id+'/content', header:headers(), timeout:14000,
      success: response => response.statusCode === 200 ? resolve(response.tempFilePath) : reject(failure(response,token)),
      fail: () => reject(networkError())
    })
  })
}
module.exports = { request, upload, download, session, saveSession, clearSession }
