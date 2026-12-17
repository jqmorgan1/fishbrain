const api = require('../../utils/api');
const fmt = require('../../utils/fmt');
const nav = require('../../utils/nav');

Page({
  ...nav,
  data: { id: 0, pond: null, fc: null, starText: '', aiGuide: null, isOwner: false, sheet: '', stockings: [], sessions: [], carpools: [], bounties: [], contests: [], catches: [], reviews: [],
          myStars: 0, myText: '', sSpecies: '', sKg: '' },

  onLoad(q) { this.setData({ id: Number(q.id) }); },
  onShow() { getApp().ready.then(() => this.load()).catch(() => {}); },
  onPullDownRefresh() { this.load().then(() => wx.stopPullDownRefresh()); },

  load() {
    return api.get('/api/ponds/' + this.data.id).then((r) => {
      wx.setNavigationBarTitle({ title: r.pond.name });
      const fc = r.forecast || null;
      this.setData({
        pond: fmt.decorate(r.pond), fc,
        starText: fc ? ('★★★★★'.slice(0, fc.stars) + '☆☆☆☆☆'.slice(0, 5 - fc.stars)) : '',
        aiGuide: r.ai_guide || null, isOwner: r.is_owner,
        stockings: r.stockings.map(fmt.decorate),
        sessions: r.sessions || [],
        carpools: r.carpools || [],
        bounties: r.bounties || [],
        contests: r.contests.map((c) => ({ ...fmt.decorate(c), metricText: fmt.METRIC[c.metric], leftText: fmt.left(c.end_ts) })),
        catches: r.catches.map(fmt.decorate),
        reviews: r.reviews.map((x) => ({ ...x, ago: fmt.ago(x.created) })),
      });
    }).catch(() => {});
  },

  onVote(e) { fmt.vote(e, () => this.load()); },
  openPondSheet(e) { this.setData({ sheet: e.currentTarget.dataset.s }); },
  closePondSheet() { this.setData({ sheet: '' }); },
  noop() {},
  onInput(e) { this.setData({ [e.currentTarget.dataset.k]: e.detail.value }); },
  setStars(e) { this.setData({ myStars: Number(e.currentTarget.dataset.n) }); },

  submitReview() {
    if (!this.data.myStars) return wx.showToast({ title: '先点星星打分', icon: 'none' });
    api.post('/api/reviews', { target_type: 'pond', target_id: this.data.id, stars: this.data.myStars, text: this.data.myText })
      .then(() => { wx.showToast({ title: '已评价' }); this.setData({ myStars: 0, myText: '' }); this.load(); }).catch(() => {});
  },

  postStocking() {
    const { sSpecies, sKg, id } = this.data;
    api.post('/api/stockings', { pond_id: id, species: sSpecies, kg: sKg })
      .then(() => { wx.showToast({ title: '已发布，等钓友确认' }); this.setData({ sSpecies: '', sKg: '' }); this.load(); }).catch(() => {});
  },

  newContest() { wx.navigateTo({ url: '/pages/contest-new/contest-new?pond_id=' + this.data.id }); },

  reportAlert(e) {
    const kind = e.currentTarget.dataset.k;
    api.post(`/api/ponds/${this.data.id}/alert`, { kind }).then(() => {
      wx.showToast({ title: kind === 'banned' ? '已报禁钓避坑 +1信誉' : '已报正在爆口 +1信誉', icon: 'none' });
      this.load();
    }).catch(() => {});
  },

  reportEco() {
    const kinds = ['flood', 'pollution', 'electro'];
    const labels = ['⛈️ 上游涨水/山洪预警', '🧪 水质污染/死鱼偷排', '⚡ 非法电鱼/绝户网线索'];
    wx.showActionSheet({
      itemList: labels,
      success: (res) => {
        const kind = kinds[res.tapIndex];
        api.post('/api/eco/report', { pond_id: this.data.id, kind, note: labels[res.tapIndex] }).then((r) => {
          wx.showToast({ title: `🛡️ 已上链 #${r.block_hash} (+5信誉)`, icon: 'none' });
          this.load();
        }).catch(() => {});
      },
    });
  },

  witnessStocking(e) {
    api.post(`/api/stockings/${e.currentTarget.dataset.id}/witness`, {}).then((r) => {
      wx.showToast({ title: r.is_witnessed ? '✅ 达成现场监放认证' : `已见证 (${r.witness_count}/2)`, icon: 'none' });
      this.load();
    }).catch(() => {});
  },

  addSession() {
    wx.showModal({
      title: '发布周末正钓占坑', editable: true, placeholderText: '如：周六放鱼800斤正钓场',
      success: (r) => {
        if (!r.confirm) return;
        api.post(`/api/ponds/${this.data.id}/sessions`, { title: r.content || '周末放鱼正钓场', go_date: '本周六 07:00', fish_kg: 800, max_slots: 30, fee: '150元/场' })
          .then(() => { wx.showToast({ title: '已发布占坑' }); this.load(); }).catch(() => {});
      },
    });
  },

  signupSession(e) {
    api.post(`/api/sessions/${e.currentTarget.dataset.id}/signup`, {}).then(() => {
      wx.showToast({ title: '✅ 占坑成功！' }); this.load();
    }).catch(() => {});
  },

  addCarpool() {
    wx.showModal({
      title: '约明天搭子 / 拼车', editable: true, placeholderText: '写出发片区和时间（如：明早5:30滨江出发有2空位）',
      success: (r) => {
        if (!r.confirm) return;
        api.post(`/api/ponds/${this.data.id}/carpools`, { go_date: '明天 05:30', area: r.content || '市区出发', seats: 2, note: '顺路拼车互抄鱼' })
          .then(() => { wx.showToast({ title: '已发布约钓' }); this.load(); }).catch(() => {});
      },
    });
  },

  joinCarpool(e) {
    api.post(`/api/carpools/${e.currentTarget.dataset.id}/join`, {}).then(() => {
      wx.showToast({ title: '✅ 已约好搭子！' }); this.load();
    }).catch(() => {});
  },

  openMap() {
    const p = this.data.pond;
    wx.openLocation({ latitude: p.lat, longitude: p.lon, name: p.name, scale: 15 });
  },
});
