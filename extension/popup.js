'use strict';
const host='com.ppt_font_checker.host';
chrome.runtime.sendNativeMessage(host,{type:'ping'}).then(result=>{
  if(!result?.ok)throw new Error();
  document.getElementById('status').textContent='● 本地连接已就绪 · v'+result.version;
}).catch(()=>{
  const status=document.getElementById('status');status.className='error';status.textContent='首次使用：请先安装本地连接组件';
});
document.getElementById('open').onclick=()=>chrome.tabs.create({url:chrome.runtime.getURL('workspace.html')});
document.getElementById('help').onclick=()=>chrome.tabs.create({url:chrome.runtime.getURL('help.html')});
document.getElementById('mcp').onclick=()=>chrome.tabs.create({url:chrome.runtime.getURL('workspace.html#mcp')});
