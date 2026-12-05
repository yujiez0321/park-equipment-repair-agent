const api = require('./api')

const states = { NEW:'待派单',ASSIGNED:'待接单',REPAIRING:'维修中',REVIEW:'待验收',CLOSED:'已关闭' }
const actions = { CREATE:'提交报修',ASSIGN:'派单',REASSIGN:'改派',ACCEPT:'接单',SUBMIT:'维修反馈',RETURN:'退回返工',CLOSE:'验收结单' }
function dateTime(value) {
  if (!value) return ''
  const parsed = new Date(value)
  if (isNaN(parsed.getTime())) return value
  return new Date(parsed.getTime()+8*3600000).toISOString().slice(0,19).replace('T',' ')
}
function uuid() {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, letter => {
    const value = Math.floor(Math.random()*16)
    return (letter === 'x' ? value : (value & 3) | 8).toString(16)
  })
}
function draftKey(name) { return 'park.repair.draft.' + (api.session()?.account || '') + '.' + name }
function readDraft(key) { return wx.getStorageSync(key) || null }
function saveDraft(key,value) { wx.setStorageSync(key,value) }
function removeFile(path) {
  if (path) wx.getFileSystemManager().removeSavedFile({filePath:path,fail:()=>{}})
}
function clearDraft(key, photos) {
  wx.removeStorageSync(key)
  for (const photo of photos) removeFile(photo.path)
}
function photoFile(path) {
  return new Promise((resolve,reject) => wx.getFileSystemManager().saveFile({
    tempFilePath:path,
    success:result=>resolve({path:result.savedFilePath,id:null}),
    fail:()=>reject(new Error('图片未能保存到草稿，请检查手机存储空间'))
  }))
}
function chooseImages(limit) {
  return new Promise((resolve,reject) => wx.chooseMedia({
    count:limit, mediaType:['image'], sourceType:['album','camera'], sizeType:['compressed'],
    success:result=>resolve(result.tempFiles),
    fail:error=> error.errMsg.includes('cancel') ? resolve([]) : reject(new Error('无法打开相机或相册'))
  }))
}
async function collectPhotos(page,persist) {
  const photos = page.data.photos.slice()
  if (photos.length >= 3 || page.data.busy || page.data.picking) return
  page.setData({picking:true,error:''})
  try {
    const selected = await chooseImages(3-photos.length)
    for (const photo of selected) {
      if (photo.size > 5*1024*1024) throw new Error('每张图片不得超过 5 MB')
      photos.push(await photoFile(photo.tempFilePath))
      page.setData({photos:photos.slice()})
      persist()
    }
  } catch (e) { page.setData({error:e.message}) }
  finally { page.setData({picking:false}) }
}
async function uploadPhotos(page,persist) {
  const photos = page.data.photos.slice()
  for (let i=0;i<photos.length;i++) {
    if (photos[i].id) continue
    const id = await api.upload(photos[i].path)
    photos[i] = {...photos[i],id}
    page.setData({photos:photos.slice()})
    persist()
  }
  return photos.map(photo=>photo.id)
}
function removePhoto(page,event,persist) {
  if (page.data.busy || page.data.picking) return
  const photos = page.data.photos.slice()
  const [photo] = photos.splice(Number(event.currentTarget.dataset.index),1)
  page.setData({photos})
  persist()
  if (photo) removeFile(photo.path)
}
function validText(value,label) {
  const trimmed = value.trim()
  if (!trimmed || Array.from(trimmed).length > 500) throw new Error(label+'应为 1 至 500 字')
  return trimmed
}
module.exports = { states,actions,dateTime,uuid,draftKey,readDraft,saveDraft,clearDraft,collectPhotos,uploadPhotos,removePhoto,validText }
