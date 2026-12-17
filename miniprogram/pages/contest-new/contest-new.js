const api = require('../../utils/api');

const METRICS = [
  { key: 'max_weight', name: '单尾最重' },
  { key: 'total_weight', name: '总重量' },
  { key: 'count', name: '尾数最多' },
];

Page({
  data: { pondId: 0, metrics: METRICS, mIdx: 0, title: '', days: '2', prize: '' },

  onLoad(q) { this.setData({ pondId: Number(q.pond_id) }); },
  onInput(e) { this.setData({ [e.currentTarget.dataset.k]: e.detail.value }); },
  pickMetric(e) { this.setData({ mIdx: Number(e.detail.value) }); },

  submit() {
    const d = this.data;
    api.post('/api/contests', { pond_id: d.pondId, title: d.title, metric: METRICS[d.mIdx].key, days: d.days, prize: d.prize })
      .then((r) => wx.redirectTo({ url: '/pages/contest/contest?id=' + r.id })).catch(() => {});
  },
});
