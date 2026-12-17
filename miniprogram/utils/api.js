// 微信云托管内网直连（免配 request 合法域名、免备案）
const CLOUD_ENV = 'prod-d2ggysh22a1216b74';
const CLOUD_SERVICE = 'fishbrain';
const BASE = 'https://fishbrain-366284-14-1561884262.sh.run.tcloudbase.com';
const USE_CLOUD_CONTAINER = true;
const USE_WX_LOGIN = true;

function uid() {
  let u = wx.getStorageSync('uid');
  if (!u) {
    u = 'u_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
    wx.setStorageSync('uid', u);
  }
  return u;
}

function setUid(u) {
  if (u) wx.setStorageSync('uid', u);
}

function buildQuery(data) {
  if (!data || typeof data !== 'object') return '';
  const pairs = Object.keys(data)
    .filter((k) => data[k] !== undefined && data[k] !== null && data[k] !== '')
    .map((k) => `${encodeURIComponent(k)}=${encodeURIComponent(data[k])}`);
  return pairs.length ? '?' + pairs.join('&') : '';
}

function req(method, path, data, retries = 2) {
  const fullPath = method === 'GET' ? path + buildQuery(data) : path;
  const header = { 'X-User': uid(), 'content-type': 'application/json' };

  return new Promise((resolve, reject) => {
    const attempt = (left) => {
      const retryOrFail = (err, msg) => {
        if (left > 0) {
          if (left === retries) wx.showLoading({ title: '云端唤醒中…' });
          return setTimeout(() => attempt(left - 1), 2200);
        }
        wx.hideLoading();
        wx.showToast({ title: msg || '请求失败，请稍后重试', icon: 'none' });
        reject(err);
      };
      const onOk = (r) => {
        if (r.statusCode < 300) {
          if (left < retries) wx.hideLoading();
          return resolve(r.data);
        }
        if (r.statusCode >= 502 && r.statusCode <= 504) {
          return retryOrFail(r.data, '服务唤醒超时，请下拉刷新');
        }
        if (left < retries) wx.hideLoading();
        wx.showToast({ title: (r.data && r.data.error) || '出错了', icon: 'none' });
        reject(r.data);
      };
      const onFail = (e) => retryOrFail(e, '网络繁忙，请下拉刷新');

      if (USE_CLOUD_CONTAINER && wx.cloud && wx.cloud.callContainer) {
        wx.cloud.callContainer({
          config: { env: CLOUD_ENV },
          path: fullPath,
          method,
          data: method === 'GET' ? undefined : (data || {}),
          header: { ...header, 'X-WX-SERVICE': CLOUD_SERVICE },
          success: onOk,
          fail: onFail,
        });
      } else {
        wx.request({
          url: BASE + fullPath,
          method,
          data: method === 'GET' ? undefined : data,
          header,
          success: onOk,
          fail: onFail,
        });
      }
    };
    attempt(retries);
  });
}

// 选图 -> 优先上传微信云存储（真机秒开永不丢），失败回退到后端 /api/upload
function chooseAndUpload(sourceType) {
  return new Promise((resolve, reject) => {
    wx.chooseMedia({
      count: 1, mediaType: ['image'], sizeType: ['compressed'],
      sourceType: sourceType || ['camera', 'album'],
      success: (res) => {
        const path = res.tempFiles[0].tempFilePath;
        const ext = /\.png$/i.test(path) ? 'png' : 'jpg';
        wx.showLoading({ title: '上传中' });
        const fallbackUpload = () => {
          wx.getFileSystemManager().readFile({
            filePath: path, encoding: 'base64',
            success: (f) => req('POST', '/api/upload', { data: f.data, ext })
              .then((r) => resolve({ url: r.url, tempPath: path, b64: f.data })).catch(reject).then(() => wx.hideLoading()),
            fail: (e) => { wx.hideLoading(); reject(e); },
          });
        };
        if (USE_CLOUD_CONTAINER && wx.cloud && wx.cloud.uploadFile) {
          const cloudPath = `catches/${Date.now()}_${Math.random().toString(36).slice(2, 6)}.${ext}`;
          wx.cloud.uploadFile({
            cloudPath, filePath: path, config: { env: CLOUD_ENV },
            success: (up) => {
              wx.getFileSystemManager().readFile({
                filePath: path, encoding: 'base64',
                success: (f) => { wx.hideLoading(); resolve({ url: up.fileID, tempPath: path, b64: f.data }); },
                fail: () => { wx.hideLoading(); resolve({ url: up.fileID, tempPath: path, b64: '' }); },
              });
            },
            fail: fallbackUpload,
          });
        } else {
          fallbackUpload();
        }
      },
      fail: reject,
    });
  });
}

// 二合一拍摄：轻点拍照 / 按住录视频（最长15秒），视频自动抽封面帧供 AI 识鱼
function chooseMediaSmart(sourceType) {
  return new Promise((resolve, reject) => {
    wx.chooseMedia({
      count: 1, mediaType: ['image', 'video'], maxDuration: 15, sizeType: ['compressed'],
      sourceType: sourceType || ['camera', 'album'],
      success: (res) => {
        const item = res.tempFiles[0];
        const isVideo = item.fileType === 'video';
        const imgPath = isVideo ? (item.thumbTempFilePath || '') : item.tempFilePath;
        wx.showLoading({ title: isVideo ? '上传视频…' : '上传中…' });

        const uploadOne = (localPath, folder, ext) => new Promise((ok) => {
          if (!localPath) return ok('');
          if (USE_CLOUD_CONTAINER && wx.cloud && wx.cloud.uploadFile) {
            const cloudPath = `${folder}/${Date.now()}_${Math.random().toString(36).slice(2, 6)}.${ext}`;
            wx.cloud.uploadFile({
              cloudPath, filePath: localPath, config: { env: CLOUD_ENV },
              success: (up) => ok(up.fileID),
              fail: () => ok(''),
            });
          } else if (!isVideo) {
            wx.getFileSystemManager().readFile({
              filePath: localPath, encoding: 'base64',
              success: (f) => req('POST', '/api/upload', { data: f.data, ext }).then((r) => ok(r.url)).catch(() => ok('')),
              fail: () => ok(''),
            });
          } else {
            ok('');
          }
        });

        const readB64 = (p) => new Promise((ok) => {
          if (!p) return ok('');
          wx.getFileSystemManager().readFile({ filePath: p, encoding: 'base64', success: (f) => ok(f.data), fail: () => ok('') });
        });

        Promise.all([
          uploadOne(imgPath, 'catches', 'jpg'),
          isVideo ? uploadOne(item.tempFilePath, 'videos', 'mp4') : Promise.resolve(''),
          readB64(imgPath),
        ]).then(([photoUrl, videoUrl, b64]) => {
          wx.hideLoading();
          resolve({
            isVideo,
            url: photoUrl,
            video: videoUrl,
            tempPath: imgPath,
            videoTempPath: isVideo ? item.tempFilePath : '',
            b64,
          });
        }).catch((e) => { wx.hideLoading(); reject(e); });
      },
      fail: reject,
    });
  });
}

module.exports = {
  CLOUD_ENV,
  CLOUD_SERVICE,
  BASE,
  USE_CLOUD_CONTAINER,
  USE_WX_LOGIN,
  uid,
  setUid,
  get: (p, d) => req('GET', p, d),
  post: (p, d) => req('POST', p, d),
  img: (u) => {
    if (!u) return '';
    if (u.startsWith('http') || u.startsWith('cloud://') || u.startsWith('wxfile://')) return u;
    return BASE + u;
  },
  chooseAndUpload,
  chooseMediaSmart,
};
