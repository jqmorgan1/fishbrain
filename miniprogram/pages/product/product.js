const api = require('../../utils/api');
const fmt = require('../../utils/fmt');
const nav = require('../../utils/nav');

Page({
  ...nav,
  data: { id: 0, product: null, catches: [], reviews: [], isSeller: false, myStars: 0, myText: '' },

  onLoad(q) { this.setData({ id: Number(q.id) }); },
  onShow() { getApp().ready.then(() => this.load()).catch(() => {}); },

  load() {
    return api.get('/api/products/' + this.data.id).then((r) => {
      const me = getApp().globalData.user || {};
      wx.setNavigationBarTitle({ title: r.product.name });
      this.setData({
        product: fmt.decorate(r.product),
        isSeller: r.product.seller_id === me.id,
        catches: r.catches.map(fmt.decorate),
        reviews: r.reviews.map((x) => ({ ...x, ago: fmt.ago(x.created) })),
      });
    }).catch(() => {});
  },

  onInput(e) { this.setData({ [e.currentTarget.dataset.k]: e.detail.value }); },
  setStars(e) { this.setData({ myStars: Number(e.currentTarget.dataset.n) }); },

  submitReview() {
    if (!this.data.myStars) return wx.showToast({ title: '先点星星打分', icon: 'none' });
    api.post('/api/reviews', { target_type: 'product', target_id: this.data.id, stars: this.data.myStars, text: this.data.myText })
      .then(() => { wx.showToast({ title: '已评价' }); this.setData({ myStars: 0, myText: '' }); this.load(); }).catch(() => {});
  },
});
