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
document.getElementById('mcp').onclick=async()=>{
  try{
    const result=await chrome.runtime.sendNativeMessage(host,{type:'mcp_config'});
    if(!result?.ok)throw new Error(result?.error||'本地连接未安装');
    const box=document.getElementById('config');box.textContent=JSON.stringify(result.config,null,2);box.hidden=false;
  }catch{
    const message=document.getElementById('message');message.hidden=false;message.textContent='请先安装本地连接组件，再查看适用于当前电脑的 MCP 配置。';
  }
};
