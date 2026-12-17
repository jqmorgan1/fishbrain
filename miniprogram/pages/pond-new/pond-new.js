const api = require('../../utils/api');

Page({
  data: { name: '', price: '', species: '', intro: '', lat: null, lon: null, address: '' },

  onInput(e) { this.setData({ [e.currentTarget.dataset.k]: e.detail.value }); },

  pickLocation() {
    wx.chooseLocation({
      success: (loc) => this.setData({
        lat: loc.latitude, lon: loc.longitude, address: loc.name || loc.address,
        name: this.data.name || loc.name || '',
      }),
    });
  },

  submit() {
    const d = this.data;
    if (!d.name || d.lat === null) return wx.showToast({ title: '请填写名称并选择位置', icon: 'none' });
    api.post('/api/ponds', { name: d.name, price: d.price, species: d.species, intro: d.intro, lat: d.lat, lon: d.lon })
      .then(() => {
        wx.showModal({
          title: '已提交', showCancel: false,
          content: '需要钓友确认这个钓场真实存在（加权 3 票）。可以请来过的钓友帮忙确认。',
          success: () => wx.navigateBack(),
        });
      }).catch(() => {});
  },
});
