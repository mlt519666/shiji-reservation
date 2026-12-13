Page({
  data:{url:''},
  onLoad() {
    const {staffSession,adminWebUrl} = getApp().globalData;
    if (!staffSession || !/^https:\/\//.test(adminWebUrl)) {
      wx.navigateBack();
      return;
    }
    this.setData({url:adminWebUrl});
  },
});
