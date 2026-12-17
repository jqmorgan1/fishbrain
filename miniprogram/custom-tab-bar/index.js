const api = require('../utils/api');

Component({
  data: { selected: 0 },
  methods: {
    goTab(e) {
      const idx = Number(e.currentTarget.dataset.i);
      const urls = ['/pages/feed/feed', '/pages/me/me'];
      this.setData({ selected: idx });
      wx.switchTab({ url: urls[idx] });
    },
    goCamera() {
      // 极简零步骤：直接拉起系统相机（轻点拍照 / 按住录视频），拍完才进入战报页
      api.chooseMediaSmart(['camera']).then((cap) => {
        getApp().globalData._pendingCapture = cap;
        wx.navigateTo({ url: '/pages/identify/identify?direct=1' });
      }).catch(() => {});
    },
  },
});
