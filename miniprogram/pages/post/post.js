const api = require('../../utils/api');

const FISH = ['鲫鱼', '鲤鱼', '草鱼', '鲢鳙', '翘嘴', '鲈鱼', '黑鱼', '罗非', '黄颡鱼', '青鱼', '其他'];

Page({
  data: {
    isSkunk: 0, fish: FISH, species: '', weight: '', length: '', bait: '', photo: '', photoUrl: '', isLive: 0,
    ponds: [], pondIdx: -1, products: [], productIdx: -1,
  },

  onLoad(q) {
    if (q && q.skunk) this.setData({ isSkunk: 1 });
    Promise.all([api.get('/api/ponds'), api.get('/api/products')]).then(([p, pr]) => {
      this.setData({
        ponds: p.items.filter((x) => x.status === 'active'),
        products: pr.items.filter((x) => x.category === '饵料'),
      });
    }).catch(() => {});
  },

  setSkunk(e) { this.setData({ isSkunk: Number(e.currentTarget.dataset.v) }); },
  pickFish(e) { this.setData({ species: FISH[e.detail.value] }); },
  pickPond(e) { this.setData({ pondIdx: Number(e.detail.value) }); },
  pickProduct(e) { this.setData({ productIdx: Number(e.detail.value) }); },
  onInput(e) { this.setData({ [e.currentTarget.dataset.k]: e.detail.value }); },

  takeLive() {
    api.chooseAndUpload(['camera']).then((r) => this.setData({ photo: r.url, photoUrl: r.tempPath || api.img(r.url), isLive: 1 })).catch(() => {});
  },

  pickAlbum() {
    api.chooseAndUpload(['album']).then((r) => this.setData({ photo: r.url, photoUrl: r.tempPath || api.img(r.url), isLive: 0 })).catch(() => {});
  },

  submit() {
    const d = this.data;
    if (!d.isSkunk && !d.species) return wx.showToast({ title: '请选择鱼种', icon: 'none' });
    api.post('/api/catches', {
      is_skunk: d.isSkunk, species: d.species, weight: d.weight, length: d.length, bait: d.bait,
      photo: d.photo, is_live: d.isLive,
      pond_id: d.pondIdx >= 0 ? d.ponds[d.pondIdx].id : null,
      bait_product_id: d.productIdx >= 0 ? d.products[d.productIdx].id : null,
    }).then((r) => {
      if (d.isSkunk && r.ai_diagnosis) {
        wx.showModal({ title: '🧠 AI 空军诊断', content: r.ai_diagnosis, showCancel: false, success: () => wx.navigateBack() });
      } else {
        wx.showToast({ title: d.isSkunk ? '空军打卡成功！' : '已发布，可转发喊兄弟验鱼' });
        setTimeout(() => wx.navigateBack(), 800);
      }
    }).catch(() => {});
  },
});
