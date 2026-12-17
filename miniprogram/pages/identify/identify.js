const api = require('../../utils/api');

Page({
  data: {
    photo: '', photoUrl: '', video: '', videoUrl: '', tempPath: '', b64: '',
    isLive: 1, isVideo: 0, isPrivate: 0, lat: null, lon: null, cost: '',
    ponds: [], pondIdx: -1, statusText: '', res: null, posterPath: '', savedId: 0,
  },

  onLoad(q) {
    const app = getApp();
    const pending = app.globalData._pendingCapture;
    app.globalData._pendingCapture = null;

    Promise.all([
      api.get('/api/ponds').then((r) => r.items.filter((x) => x.status === 'active')).catch(() => []),
      new Promise((resolve) => wx.getLocation({
        type: 'gcj02',
        success: ({ latitude, longitude }) => resolve({ lat: latitude, lon: longitude }),
        fail: () => resolve(null),
      })),
    ]).then(([ponds, geo]) => {
      let pondIdx = -1;
      if (geo && ponds.length) {
        let bestD = 0.08;
        ponds.forEach((p, idx) => {
          const d = Math.hypot((p.lat || 0) - geo.lat, (p.lon || 0) - geo.lon);
          if (d < bestD) { bestD = d; pondIdx = idx; }
        });
      }
      this.setData({ ponds, pondIdx, lat: geo ? geo.lat : null, lon: geo ? geo.lon : null });
      if (pending) {
        this.applyCapture(pending, 1);
      } else if (q && q.auto) {
        this.shoot(['camera'], 1);
      }
    });
  },

  applyCapture(r, isLive) {
    this.setData({
      photo: r.url, photoUrl: r.tempPath || api.img(r.url),
      video: r.video || '', videoUrl: r.videoTempPath || api.img(r.video),
      tempPath: r.tempPath || '', b64: r.b64 || '',
      isLive, isVideo: r.isVideo ? 1 : 0,
      res: null, posterPath: '', savedId: 0,
      statusText: '读定位 · 识鱼种 · 生成徽章中…',
    });
    this.autoProcess();
  },

  shoot(sourceType, isLive) {
    api.chooseMediaSmart(sourceType).then((r) => this.applyCapture(r, isLive)).catch(() => {
      if (!this.data.photoUrl && !this.data.videoUrl) this.setData({ statusText: '' });
    });
  },

  takeLive() { this.shoot(['camera'], 1); },
  pickAlbum() { this.shoot(['album'], 0); },
  goSkunk() { wx.redirectTo({ url: '/pages/post/post?skunk=1' }); },

  onCost(e) { this.setData({ cost: e.detail.value }); },

  togglePrivate(e) {
    this.setData({ isPrivate: e.detail.value ? 1 : 0 });
    if (this.data.res && this.data.tempPath) this.makePoster(this.data.res);
  },

  pickPond(e) {
    this.setData({ pondIdx: Number(e.detail.value) });
    if (this.data.res && this.data.tempPath) this.makePoster(this.data.res);
  },

  autoProcess() {
    const pid = this.data.pondIdx >= 0 ? this.data.ponds[this.data.pondIdx].id : null;
    api.post('/api/ai/identify', {
      is_live: this.data.isLive, is_video: this.data.isVideo,
      photo: this.data.photo, data: this.data.b64, pond_id: pid,
    }).then((r) => {
      this.setData({ res: r, statusText: '' });
      if (this.data.tempPath) this.makePoster(r);
    }).catch(() => this.setData({ statusText: '' }));
  },

  makePoster(res) {
    const q = wx.createSelectorQuery();
    q.select('#posterCanvas').fields({ node: true, size: true }).exec((arr) => {
      if (!arr || !arr[0] || !arr[0].node) return;
      const canvas = arr[0].node;
      const ctx = canvas.getContext('2d');
      const W = 750, H = 960;
      canvas.width = W; canvas.height = H;
      const img = canvas.createImage();
      img.onload = () => {
        const ir = img.width / img.height, cr = W / H;
        let sx = 0, sy = 0, sw = img.width, sh = img.height;
        if (ir > cr) { sw = img.height * cr; sx = (img.width - sw) / 2; }
        else { sh = img.width / cr; sy = (img.height - sh) / 2; }
        ctx.drawImage(img, sx, sy, sw, sh, 0, 0, W, H);

        const g = ctx.createLinearGradient(0, H * 0.48, 0, H);
        g.addColorStop(0, 'rgba(16, 36, 31, 0)');
        g.addColorStop(0.55, 'rgba(16, 36, 31, 0.74)');
        g.addColorStop(1, 'rgba(12, 26, 22, 0.96)');
        ctx.fillStyle = g;
        ctx.fillRect(0, H * 0.48, W, H * 0.52);

        ctx.fillStyle = 'rgba(22, 46, 40, 0.9)';
        ctx.fillRect(36, 36, 360, 58);
        ctx.strokeStyle = '#E2BF78'; ctx.lineWidth = 2.5;
        ctx.strokeRect(36, 36, 360, 58);
        ctx.fillStyle = '#E2BF78'; ctx.font = 'bold 24px sans-serif';
        const badgeText = res.potential_record
          ? '👑 破塘纪录徽章 · 核验'
          : (this.data.isVideo ? '🎬 活鱼视频徽章 · 99分' : (this.data.isLive ? `🏅 实拍认证徽章 · ${res.trust_score}分` : `🏅 鉴鱼徽章 · ${res.confidence}%`));
        ctx.fillText(badgeText, 54, 73);

        const pname = this.data.isPrivate ? '🔒 私密标点' : (this.data.pondIdx >= 0 ? this.data.ponds[this.data.pondIdx].name : '野钓水域');
        const d = new Date();
        const dateStr = `${d.getFullYear()}.${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')}`;
        ctx.fillStyle = '#E2BF78'; ctx.font = 'bold 22px sans-serif';
        ctx.fillText(`钓鱼脑 · 每一斤，都经得起验  |  ${dateStr}`, 44, H - 220);

        ctx.fillStyle = '#FDFCFA'; ctx.font = 'bold 64px serif';
        ctx.fillText(res.species || '大鱼', 44, H - 140);

        ctx.fillStyle = '#E2BF78'; ctx.font = 'bold 64px Georgia, serif';
        ctx.textAlign = 'right';
        ctx.fillText(res.est_weight || '', W - 44, H - 140);
        ctx.textAlign = 'left';

        ctx.fillStyle = 'rgba(245, 242, 236, 0.9)'; ctx.font = '25px sans-serif';
        ctx.fillText(`📍 ${pname}   ·   ${(res.share_copy || '').slice(0, 24)}`, 44, H - 72);

        wx.canvasToTempFilePath({
          canvas, fileType: 'jpg', quality: 0.9,
          success: (out) => this.setData({ posterPath: out.tempFilePath }),
        });
      };
      img.src = this.data.tempPath;
    });
  },

  saveAlbum() {
    if (!this.data.posterPath) return;
    wx.saveImageToPhotosAlbum({
      filePath: this.data.posterPath,
      success: () => wx.showToast({ title: '已存相册' }),
      fail: () => wx.showToast({ title: '请允许相册权限', icon: 'none' }),
    });
  },

  publish() {
    const r = this.data.res;
    if (!r) return;
    const m = String(r.est_weight || '').match(/[\d.]+/);
    const wt = m ? parseFloat(m[0]) : 2.0;
    const pid = this.data.pondIdx >= 0 ? this.data.ponds[this.data.pondIdx].id : null;
    api.post('/api/catches', {
      species: r.species, weight: wt, pond_id: this.data.isPrivate ? null : pid,
      bait: (r.bait || '').slice(0, 30),
      photo: this.data.photo, video: this.data.video,
      is_live: this.data.isLive, is_private: this.data.isPrivate,
      lat: this.data.lat, lon: this.data.lon, cost: Number(this.data.cost || 0),
    }).then((created) => {
      this.setData({ savedId: created.id });
      wx.showToast({ title: this.data.isPrivate ? '已存私密标点' : '已发布！' });
    }).catch(() => {});
  },

  onShareAppMessage() {
    const r = this.data.res || {};
    const pname = this.data.isPrivate ? '私密标点' : (this.data.pondIdx >= 0 ? this.data.ponds[this.data.pondIdx].name : '野钓水域');
    return {
      title: r.share_copy || (r.species ? `我在「${pname}」拉起${r.est_weight || ''}${r.species}！` : '钓鱼脑'),
      path: this.data.savedId ? ('/pages/feed/feed?focus=' + this.data.savedId) : '/pages/feed/feed',
      imageUrl: this.data.posterPath || this.data.photoUrl || '',
    };
  },
});
