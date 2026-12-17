const api = require('./api');

function ago(ts) {
  const s = Math.floor(Date.now() / 1000) - ts;
  if (s < 60) return '刚刚';
  if (s < 3600) return Math.floor(s / 60) + ' 分钟前';
  if (s < 86400) return Math.floor(s / 3600) + ' 小时前';
  return Math.floor(s / 86400) + ' 天前';
}

function left(ts) {
  const s = ts - Math.floor(Date.now() / 1000);
  if (s <= 0) return '已结束';
  if (s < 3600) return '剩 ' + Math.ceil(s / 60) + ' 分钟';
  if (s < 86400) return '剩 ' + Math.floor(s / 3600) + ' 小时';
  return '剩 ' + Math.floor(s / 86400) + ' 天';
}

const STATUS = {
  pending: ['待社区确认', 'tag-wait'],
  verified: ['已确认', 'tag-ok'], active: ['已确认', 'tag-ok'], confirmed: ['已确认', 'tag-ok'],
  rejected: ['判定不实', 'tag-bad'], disputed: ['被指不实', 'tag-bad'],
  open: ['进行中', 'tag-ok'], ended: ['已结束', 'tag-wait'],
};

const METRIC = { max_weight: '单尾最重', total_weight: '总重量', count: '尾数' };

// 给列表项补充显示字段
function decorate(it) {
  const s = STATUS[it.status] || ['', ''];
  return {
    ...it,
    key: (it.type || '') + '-' + it.id,
    initial: (it.nickname || '钓').slice(0, 1),
    ago: it.created ? ago(it.created) : '',
    statusText: s[0],
    statusCls: s[1],
    photoUrl: api.img(it.photo),
    videoUrl: api.img(it.video),
    starsText: it.stars ? '★' + it.stars : '暂无评分',
  };
}

// 统一的投票处理：data-type / data-id / data-v
function vote(e, after) {
  const { type, id, v } = e.currentTarget.dataset;
  return api.post('/api/vote', { target_type: type, target_id: id, value: Number(v) }).then((r) => {
    const msg = r.status === 'pending' ? '已投票' : (r.status === 'verified' || r.status === 'active' || r.status === 'confirmed') ? '社区确认通过！' : '社区判定不实';
    wx.showToast({ title: msg, icon: 'none' });
    after && after();
  }).catch(() => {});
}

module.exports = { ago, left, decorate, vote, METRIC, STATUS };
