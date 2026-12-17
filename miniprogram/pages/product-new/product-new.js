const api = require('../../utils/api');

const CATS = ['饵料', '渔具', '配件', '其他'];

Page({
  data: { cats: CATS, category: '饵料', name: '', price: '', intro: '', photo: '', photoUrl: '' },

  onInput(e) { this.setData({ [e.currentTarget.dataset.k]: e.detail.value }); },
  pickCat(e) { this.setData({ category: CATS[e.detail.value] }); },
  photo() { api.chooseAndUpload().then((r) => this.setData({ photo: r.url, photoUrl: r.tempPath || api.img(r.url) })).catch(() => {}); },

  submit() {
    const d = this.data;
    if (!d.name) return wx.showToast({ title: '请填写商品名', icon: 'none' });
    api.post('/api/products', { name: d.name, category: d.category, price: d.price, intro: d.intro, photo: d.photo })
      .then(() => { wx.showToast({ title: '已上架' }); setTimeout(() => wx.navigateBack(), 800); }).catch(() => {});
  },
});
