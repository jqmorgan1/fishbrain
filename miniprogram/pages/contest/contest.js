const api = require('../../utils/api');
const fmt = require('../../utils/fmt');

Page({
  data: { id: 0, c: null, ranking: [], sponsors: [], joined: false, isHost: false,
          myProducts: [], productIdx: -1, prize: '', unit: '' },

  onLoad(q) { this.setData({ id: Number(q.id) }); },
  onShow() { getApp().ready.then(() => this.load()).catch(() => {}); },
  onPullDownRefresh() { this.load().then(() => wx.stopPullDownRefresh()); },

  load() {
    return api.get('/api/contests/' + this.data.id).then((r) => {
      const c = r.contest;
      wx.setNavigationBarTitle({ title: c.title });
      this.setData({
        c: { ...fmt.decorate(c), metricText: fmt.METRIC[c.metric], leftText: fmt.left(c.end_ts) },
        unit: c.metric === 'count' ? '尾' : '斤',
        ranking: r.ranking, sponsors: r.sponsors, joined: r.joined, isHost: r.is_host, myProducts: r.my_products,
      });
    }).catch(() => {});
  },

  join() { api.post(`/api/contests/${this.data.id}/join`).then(() => { wx.showToast({ title: '报名成功' }); this.load(); }).catch(() => {}); },
  pickProduct(e) { this.setData({ productIdx: Number(e.detail.value) }); },
  onInput(e) { this.setData({ [e.currentTarget.dataset.k]: e.detail.value }); },

  sponsor() {
    const { productIdx, myProducts, prize, id } = this.data;
    if (productIdx < 0 || !prize) return wx.showToast({ title: '选商品并填写奖品', icon: 'none' });
    api.post(`/api/contests/${id}/sponsor`, { product_id: myProducts[productIdx].id, prize })
      .then(() => { wx.showToast({ title: '赞助成功' }); this.setData({ prize: '', productIdx: -1 }); this.load(); }).catch(() => {});
  },

  goPost() { wx.navigateTo({ url: '/pages/post/post' }); },
});
