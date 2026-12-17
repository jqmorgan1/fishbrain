const api = require('./utils/api');

App({
  globalData: { user: null },
  onLaunch() {
    if (api.USE_CLOUD_CONTAINER && wx.cloud) {
      wx.cloud.init({ env: api.CLOUD_ENV });
    }
    if (api.USE_WX_LOGIN) {
      // 上云正式模式：用微信 code 换取真实 openid 身份
      this.ready = new Promise((resolve, reject) => {
        wx.login({
          success: (res) => {
            api.post('/api/wxlogin', { code: res.code })
              .then((u) => { api.setUid(u.id); this.globalData.user = u; resolve(u); })
              .catch(reject);
          },
          fail: reject,
        });
      });
    } else {
      this.ready = api.post('/api/login', {}).then((u) => { this.globalData.user = u; return u; });
    }
    this.ready.catch(() => {});
  },
});
