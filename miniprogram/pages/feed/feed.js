const api = require('../../utils/api');
const fmt = require('../../utils/fmt');
const nav = require('../../utils/nav');

Page({
  ...nav,
  data: { mode: 'all', rankTab: 'anglers', rankItems: [], fc: null, starText: '', userLat: null, userLon: null, ponds: [], markers: [], mapLat: 30.274, mapLon: 120.155,
          focusId: 0, focusItem: null, items: [], photoCatches: [], ecoAlerts: [], isPioneerArea: false, appeals: [], pendingCount: 0, openAppeals: 0, isMod: false, me: null, error: '',
          showRig: false, rigSp: '鲫鱼', rigSc: '野钓', rigPlan: null,
          rigSpeciesList: ['鲫鱼', '鲤鱼', '草鱼', '青鱼', '鲢鳙', '翘嘴', '鲈鱼', '黑鱼'],
          rigSceneList: ['野钓', '黑坑', '水库', '路亚'],
          showCounter: false, fishCount: 0, showFcDetail: false },

  onLoad(q) {
    // 弱网秒开：先恢复上次缓存的鱼情与渔获，再后台静默刷新
    try {
      const cached = wx.getStorageSync('fb_home_cache');
      if (cached && cached.fc) this.setData({ fc: cached.fc, photoCatches: cached.photoCatches || [] });
    } catch (e) {}
    if (q && q.focus) this.setData({ focusId: Number(q.focus), mode: 'all' });
    wx.getLocation({
      type: 'gcj02',
      success: ({ latitude, longitude }) => {
        this.setData({ userLat: latitude, userLon: longitude, mapLat: latitude, mapLon: longitude });
        getApp().ready.then(() => this.load()).catch(() => {});
      },
    });
  },

  onShow() {
    if (this.getTabBar) this.getTabBar().setData({ selected: 0 });
    getApp().ready.then(() => this.load()).catch(() => this.setData({ error: '连不上服务器，请稍后下拉刷新' }));
  },
  onPullDownRefresh() { this.load().then(() => wx.stopPullDownRefresh()); },

  load() {
    const fcQ = this.data.userLat ? { lat: this.data.userLat, lon: this.data.userLon } : {};
    const reqs = [
      api.get('/api/forecast', fcQ), api.get('/api/feed'), api.get('/api/pending'),
      api.get('/api/appeals'), api.get('/api/ponds'),
      api.get('/api/rank/' + this.data.rankTab, { period: 'all' }),
      api.get('/api/my/spots').catch(() => ({ items: [] })),
    ];
    if (this.data.focusId) reqs.push(api.get('/api/catches/' + this.data.focusId).catch(() => null));
    return Promise.all(reqs).then(([fc, f, p, a, pd, rk, mySp, fi]) => {
      const list = this.data.mode === 'pending' ? p.items : f.items;
      const ponds = pd.items.map(fmt.decorate);
      const pondMarkers = ponds.map((x) => {
        const flag = x.champion ? `🚩${x.champion.nickname.slice(0, 4)}·` : '';
        return {
          id: x.id, latitude: x.lat, longitude: x.lon, width: 26, height: 34,
          callout: { content: `${flag}${x.name}${x.champion ? (' ' + x.champion.weight + '斤') : ''}`, display: 'ALWAYS', padding: 6, borderRadius: 8, fontSize: 12 },
        };
      });
      const privMarkers = (mySp.items || []).map((s) => ({
        id: 100000 + s.id, latitude: s.lat, longitude: s.lon, width: 24, height: 32,
        callout: { content: `🔒私密·${s.species}${s.weight}斤`, display: 'ALWAYS', padding: 6, borderRadius: 8, fontSize: 12, bgColor: '#E87A35', color: '#FFFFFF' },
      }));
      const markers = pondMarkers.concat(privMarkers);
      const appeals = a.items.map((x) => ({
        ...x, ago: fmt.ago(x.created),
        statusText: x.status === 'open' ? '仲裁中' : (x.status === 'overturned' ? '已翻案' : '维持原判'),
        statusCls: x.status === 'open' ? 'tag-wait' : (x.status === 'overturned' ? 'tag-ok' : 'tag-bad'),
      }));
      const decorated = list.map(fmt.decorate);
      const photoCatches = f.items.filter((x) => x.type === 'catch' && !x.is_skunk).map(fmt.decorate);
      let isPioneerArea = false;
      if (this.data.userLat && this.data.userLon) {
        const near = ponds.some((x) => Math.hypot((x.lat || 0) - this.data.userLat, (x.lon || 0) - this.data.userLon) < 0.5);
        isPioneerArea = !near;
      }
      try { wx.setStorageSync('fb_home_cache', { fc, photoCatches: photoCatches.slice(0, 10) }); } catch (e) {}
      this.setData({
        fc,
        starText: '★★★★★'.slice(0, fc.stars) + '☆☆☆☆☆'.slice(0, 5 - fc.stars),
        ponds, markers, rankItems: rk.items || [], mySpots: mySp.items || [],
        ecoAlerts: f.eco_alerts || [], isPioneerArea,
        mapLat: this.data.userLat || (ponds.length ? ponds[0].lat : fc.lat),
        mapLon: this.data.userLon || (ponds.length ? ponds[0].lon : fc.lon),
        focusItem: fi && fi.item ? fmt.decorate(fi.item) : null,
        items: decorated, photoCatches, pendingCount: p.items.length,
        appeals, openAppeals: appeals.filter((x) => x.status === 'open').length,
        isMod: a.is_mod, me: f.me, error: '',
      });
    }).catch(() => {});
  },

  switchRank(e) { this.setData({ rankTab: e.currentTarget.dataset.t }); this.load(); },
  goPk() { wx.navigateTo({ url: '/pages/rank/rank' }); },
  openChain() {
    wx.showLoading({ title: '校验哈希链…' });
    api.get('/api/chain/verify').then((r) => {
      wx.hideLoading();
      wx.showModal({
        title: '⛓️ 链上存证与水文数据湖',
        content: `SHA-256 哈希链：${r.valid ? '✅ 完整无篡改' : '❌ 异常'}\n区块数：${r.total_blocks} 个（#${r.latest_hash}）\n已沉淀真水文样本：${r.telemetry_count || 0} 条\n生态哨兵上报：${r.eco_count || 0} 条`,
        showCancel: false,
      });
    }).catch(() => wx.hideLoading());
  },
  onIcebreak(e) {
    const d = e.currentTarget.dataset;
    wx.showLoading({ title: 'AI 生成搭话…' });
    api.post('/api/ai/icebreak', { species: d.species, weight: d.weight, pond_name: d.pond, bait: d.bait || '', kind: 'catch' }).then((r) => {
      wx.hideLoading();
      const lines = r.lines || [];
      wx.showActionSheet({
        itemList: lines,
        success: (res) => {
          api.post('/api/pings', { to_id: d.uid, ref_type: 'catch', ref_id: Number(d.id), text: lines[res.tapIndex] })
            .then(() => wx.showToast({ title: '✅ 招呼已发给对方' })).catch(() => {});
        },
      });
    }).catch(() => wx.hideLoading());
  },

  focusCatch(e) {
    const id = Number(e.currentTarget.dataset.id);
    const hit = this.data.photoCatches.find((x) => x.id === id);
    if (hit) this.setData({ focusId: id, focusItem: hit });
  },

  onMarkerTap(e) {
    const mid = Number(e.detail.markerId);
    if (mid >= 100000) {
      const s = (this.data.mySpots || []).find((x) => x.id === mid - 100000);
      if (s) wx.openLocation({ latitude: s.lat, longitude: s.lon, name: `私密标点(${s.species}${s.weight}斤)`, scale: 16 });
      return;
    }
    wx.navigateTo({ url: '/pages/pond/pond?id=' + mid });
  },
  newPond() { wx.navigateTo({ url: '/pages/pond-new/pond-new' }); },

  goIdentify() { this.setData({ showCounter: false, showRig: false }); wx.navigateTo({ url: '/pages/identify/identify?auto=1' }); },
  noop() {},
  toggleFcDetail() { this.setData({ showFcDetail: !this.data.showFcDetail }); },
  closeOverlays() { this.setData({ showRig: false, showCounter: false }); },
  openRig() { this.setData({ showRig: true }); this.loadRig(); },
  pickRigSp(e) { this.setData({ rigSp: e.currentTarget.dataset.v }); this.loadRig(); },
  pickRigSc(e) { this.setData({ rigSc: e.currentTarget.dataset.v }); this.loadRig(); },
  loadRig() {
    this.setData({ rigPlan: null });
    api.post('/api/ai/rig', { species: this.data.rigSp, scene: this.data.rigSc, lat: this.data.userLat, lon: this.data.userLon })
      .then((r) => this.setData({ rigPlan: r.plan })).catch(() => {});
  },
  openCounter() { this.setData({ showCounter: true }); },
  openVoiceLog() {
    wx.showModal({
      title: '🎙️ 语音速记水情（键盘点麦克风说话）',
      editable: true,
      placeholderText: '如：东岸水深2米，嫩玉米起3斤鲤鱼',
      success: (r) => {
        if (!r.confirm || !r.content) return;
        api.post('/api/ai/voice_log', { text: r.content, lat: this.data.userLat, lon: this.data.userLon }).then((res) => {
          wx.showToast({ title: `🎙️ 已入库 +2信誉`, icon: 'none' });
          this.load();
        }).catch(() => {});
      },
    });
  },
  bumpFish(e) {
    const d = Number(e.currentTarget.dataset.d);
    this.setData({ fishCount: Math.max(0, this.data.fishCount + d) });
    if (d > 0) {
      wx.vibrateShort({ type: 'medium' });
      api.post('/api/bite_tick', { lat: this.data.userLat, lon: this.data.userLon }).catch(() => {});
    }
  },
  resetFish() { this.setData({ fishCount: 0 }); },
  goSkunk() { wx.navigateTo({ url: '/pages/post/post?skunk=1' }); },
  goPending() { this.setData({ mode: 'pending' }); this.load(); },

  clearFocus() { this.setData({ focusId: 0, focusItem: null }); },
  switchMode(e) { this.setData({ mode: e.currentTarget.dataset.m }); this.load(); },
  onVote(e) { fmt.vote(e, () => this.load()); },

  onAppealVote(e) {
    const { id, v } = e.currentTarget.dataset;
    api.post(`/api/appeals/${id}/vote`, { value: Number(v) }).then((r) => {
      wx.showToast({ title: r.status === 'open' ? '已投仲裁票' : (r.status === 'overturned' ? '已翻案恢复' : '维持原判'), icon: 'none' });
      this.load();
    }).catch(() => {});
  },

  onShareAppMessage(res) {
    if (res.from === 'button' && res.target && res.target.dataset) {
      const d = res.target.dataset;
      const need = Math.max(1, 3 - (Number(d.up) || 0));
      const title = d.status === 'pending'
        ? `我刚在「${d.pond}」拉起 ${d.weight} 斤${d.species}！差 ${need} 位兄弟帮我认证上榜`
        : `【钓鱼脑战报】在「${d.pond}」拿下 ${d.weight} 斤${d.species}，不服来踢馆！`;
      return {
        title,
        path: '/pages/feed/feed?focus=' + d.id,
        imageUrl: d.photo || '',
      };
    }
    return { title: '钓鱼脑 · 同城钓友竞技与自治社区', path: '/pages/feed/feed' };
  },

  goPost() { wx.navigateTo({ url: '/pages/post/post' }); },
  showRules() {
    api.get('/api/rules').then((r) => wx.showModal({ title: '社区自治规则', content: r.text.join('\n'), showCancel: false }));
  },
});
