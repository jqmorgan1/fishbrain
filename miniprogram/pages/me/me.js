const api = require('../../utils/api');
const fmt = require('../../utils/fmt');
const nav = require('../../utils/nav');

Page({
  ...nav,
  data: { user: null, tier: null, ledger: null, honor: null, sheet: '', isMod: false, cities: [], catalog: [], challenges: [], unlockedCount: 0, skunkCount: 0, events: [], catches: [], ponds: [], products: [] },

  onShow() {
    if (this.getTabBar) this.getTabBar().setData({ selected: 1 });
    getApp().ready.then(() => this.load()).catch(() => {});
  },

  load() {
    return Promise.all([api.get('/api/me'), api.get('/api/cities'), api.get('/api/challenges')]).then(([r, cRes, ch]) => {
      this.setData({
        user: r.user, tier: r.tier || ch.tier || null, ledger: r.ledger || null, honor: r.honor || null, isMod: r.is_mod, cities: cRes.items,
        catalog: r.catalog || [], challenges: ch.items || [],
        unlockedCount: r.unlocked_count || 0, skunkCount: r.skunk_count || 0,
        catches: r.catches.slice(0, 10).map(fmt.decorate),
        events: r.events.map((e) => ({ ...e, ago: fmt.ago(e.created) })),
        ponds: r.ponds.map(fmt.decorate), products: r.products,
      });
    }).catch(() => {});
  },

  openSheet(e) { this.setData({ sheet: e.currentTarget.dataset.s }); },
  closeSheet() { this.setData({ sheet: '' }); },
  noop() {},
  goRank() { this.setData({ sheet: '' }); wx.navigateTo({ url: '/pages/rank/rank' }); },
  goOwnerAct() { if (this.data.user && this.data.user.is_owner) wx.navigateTo({ url: '/pages/pond-new/pond-new' }); },
  goSellerAct() { if (this.data.user && this.data.user.is_seller) wx.navigateTo({ url: '/pages/product-new/product-new' }); },
  showSpeciesRig(e) {
    const sp = e.currentTarget.dataset.sp;
    wx.showLoading({ title: '配方案…' });
    api.post('/api/ai/rig', { species: sp, scene: '野钓' }).then((r) => {
      wx.hideLoading();
      const p = r.plan;
      wx.showModal({
        title: `${sp} · 今日配饵线组`,
        content: `主线/子线：${p.main_line} / ${p.sub_line}\n钩号：${p.hook}\n调漂：${p.float_tip}\n饵料：${p.bait_formula}`,
        showCancel: false,
      });
    }).catch(() => wx.hideLoading());
  },
  openCatch(e) {
    this.setData({ sheet: '' });
    wx.reLaunch({ url: '/pages/feed/feed?focus=' + e.currentTarget.dataset.id });
  },

  claimCh(e) {
    api.post(`/api/challenges/${e.currentTarget.dataset.k}/claim`).then((r) => {
      wx.showToast({ title: `领取成功 +${r.pts}分` }); this.load();
    }).catch(() => {});
  },

  rename() {
    wx.showModal({
      title: '修改昵称', editable: true, placeholderText: this.data.user.nickname,
      success: (r) => { if (r.confirm && r.content) this.update({ nickname: r.content }); },
    });
  },

  pickCity(e) { this.update({ city: this.data.cities[e.detail.value] }); },

  toggle(e) { this.update({ [e.currentTarget.dataset.k]: e.detail.value }); },

  update(patch) {
    api.post('/api/me', patch).then((u) => { getApp().globalData.user = u; this.load(); }).catch(() => {});
  },

  appeal(e) {
    const { type, id } = e.currentTarget.dataset;
    wx.showModal({
      title: '发起错判申诉（押5信誉）', editable: true, placeholderText: '写明理由，提交版主仲裁池…',
      success: (r) => {
        if (!r.confirm || !r.content) return;
        api.post('/api/appeals', { target_type: type, target_id: id, reason: r.content })
          .then(() => { wx.showToast({ title: '已提交版主仲裁' }); this.load(); }).catch(() => {});
      },
    });
  },

  showRules() {
    api.get('/api/rules').then((r) => wx.showModal({ title: '社区自治规则', content: r.text.join('\n'), showCancel: false }));
  },
});
