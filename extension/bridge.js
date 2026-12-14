'use strict';
let connectionPromise;
window.resetFontCheckerConnection = () => { connectionPromise = null; };
window.fontCheckerConnection = () => {
  if (!connectionPromise) {
    connectionPromise = chrome.runtime.sendNativeMessage('com.ppt_font_checker.host', {type:'connect'})
      .then(result => {
        if (!result?.ok) throw new Error(result?.error || '本地连接失败。');
        const url = new URL(result.base);
        if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || !url.port || url.pathname !== '/' || typeof result.token !== 'string') throw new Error('本地连接信息无效。');
        return {base:result.base, token:result.token};
      }).catch(error => {
        connectionPromise = null;
        throw new Error('无法连接本地引擎。请先运行发行包中的“安装Chrome连接”，再重新打开插件。' + (error.message.includes('Native') ? '' : ' ' + error.message));
      });
  }
  return connectionPromise;
};
