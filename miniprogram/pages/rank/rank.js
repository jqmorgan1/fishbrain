const api = require('../../utils/api');
const fmt = require('../../utils/fmt');
const nav = require('../../utils/nav');

Page({
  ...nav,
  data: { arena: 'trophies', trophies: [], tab: 'anglers', period: 'all', city: '', cities: [], items: [],
          pkList: [], opponents: [], activePk: null, curRoundObj: null,
          challenges: [], tier: null },

  onShow() {
    if (this.getTabBar) this.getTabBar().setData({ selected: 2 });
    getApp().ready.then(() => this.load()).catch(() => {});
  },
  onPullDownRefresh() { this.load().then(() => wx.stopPullDownRefresh()); },

  load() {
    const { arena, tab, period, city } = this.data;
    if (arena === 'trophies') {
      return api.get('/api/arena/trophies').then((r) => this.setData({ trophies: r.items.map(fmt.decorate) })).catch(() => {});
    }
    if (arena === 'pk') {
      return api.get('/api/pk').then((r) => this.setData({ pkList: r.items, opponents: r.opponents })).catch(() => {});
    }
    if (arena === 'challenges') {
      return api.get('/api/challenges').then((r) => this.setData({ challenges: r.items, tier: r.tier })).catch(() => {});
    }
    const reqs = [api.get('/api/cities')];
    if (tab === 'contests') reqs.push(api.get('/api/contests'));
    else reqs.push(api.get(`/api/rank/${tab}`, { period, city }));
    return Promise.all(reqs).then(([cRes, r]) => {
      const items = tab === 'contests'
        ? r.items.map((x) => ({ ...fmt.decorate(x), metricText: fmt.METRIC[x.metric] }))
        : r.items;
      this.setData({ cities: cRes.items, items });
    }).catch(() => {});
  },

  switchArena(e) { this.setData({ arena: e.currentTarget.dataset.a, activePk: null }); this.load(); },
  switchTab(e) { this.setData({ tab: e.currentTarget.dataset.t, items: [] }); this.load(); },
  switchPeriod(e) { this.setData({ period: e.currentTarget.dataset.p }); this.load(); },
  switchCity(e) { this.setData({ city: e.currentTarget.dataset.c }); this.load(); },

  challengeFromTrophy(e) {
    const uid = e.currentTarget.dataset.uid || '';
    this.setData({ arena: 'pk' });
    this.startPk({ currentTarget: { dataset: { id: uid } } });
  },

  startPk(e) {
    const oppId = (e.currentTarget.dataset && e.currentTarget.dataset.id) || '';
    api.post('/api/pk', { opp_id: oppId }).then((r) => {
      const m = r.match;
      this.setData({ activePk: m, curRoundObj: m.rounds[m.cur_round] });
    }).catch(() => {});
  },

  playPk(e) {
    const choice = Number(e.currentTarget.dataset.i);
    const m = this.data.activePk;
    if (!m) return;
    api.post(`/api/pk/${m.id}/play`, { choice }).then((r) => {
      wx.showToast({ title: (r.round_result.winner === 'me' ? '本回合胜！' : '落败 · ') + r.round_result.tip, icon: 'none', duration: 2200 });
      m.cur_round = r.cur_round; m.user_wins = r.user_wins; m.opp_wins = r.opp_wins; m.status = r.status;
      if (r.status !== 'open') {
        wx.showModal({
          title: r.status === 'won' ? '🏆 5 回合 PK 胜出！' : '5 回合完赛',
          content: `最终比分 ${r.user_wins} : ${r.opp_wins}，${r.status === 'won' ? '获得 +25 积分 & +2 信誉！' : '获得 +5 参与积分'}`,
          showCancel: false,
        });
        this.setData({ activePk: null, curRoundObj: null });
        this.load();
      } else {
        this.setData({ activePk: m, curRoundObj: m.rounds[m.cur_round] });
      }
    }).catch(() => {});
  },

  exitPk() { this.setData({ activePk: null, curRoundObj: null }); this.load(); },

  claimCh(e) {
    api.post(`/api/challenges/${e.currentTarget.dataset.k}/claim`).then((r) => {
      wx.showToast({ title: `领取成功 +${r.pts}分 +${r.rep}信誉` });
      this.load();
    }).catch(() => {});
  },

  createTeam() {
    wx.showModal({
      title: '创建钓友战队', editable: true, placeholderText: '如：钱塘爆护队',
      success: (r) => {
        if (!r.confirm || !r.content) return;
        api.post('/api/teams', { name: r.content, city: this.data.city || '杭州' })
          .then(() => { wx.showToast({ title: '建队成功' }); this.load(); }).catch(() => {});
      },
    });
  },

  joinTeam(e) {
    api.post(`/api/teams/${e.currentTarget.dataset.id}/join`)
      .then(() => { wx.showToast({ title: '已加入战队' }); this.load(); }).catch(() => {});
  },
});
