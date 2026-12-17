// 各页面共用的跳转方法：Page({ ...nav, ... })
module.exports = {
  goPond(e) { wx.navigateTo({ url: '/pages/pond/pond?id=' + e.currentTarget.dataset.id }); },
  goProduct(e) { wx.navigateTo({ url: '/pages/product/product?id=' + e.currentTarget.dataset.id }); },
  goContest(e) { wx.navigateTo({ url: '/pages/contest/contest?id=' + e.currentTarget.dataset.id }); },
};
