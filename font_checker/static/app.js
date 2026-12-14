'use strict';
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="session-token"]').content;
const languages = {zh:'中文',ja:'日文',ko:'韩文',en:'英文'};
const statuses = {mismatch:'不符合',review:'待确认',fixed:'已修正',ok:'符合',retained:'保留原样',skipped:'已跳过'};
let file = null, sessionId = null, data = null, filter = 'issues', slide = 0, page = 0, busy = false;
let selected = new Set();
let numberMode = false, numberReport = null, numberFilter = 'all';
const PAGE_SIZE = 60;
const saved = (()=>{try{return JSON.parse(localStorage.getItem('ppt-font-rules-v1') || '{}')}catch{return {}}})();
for (const lang of Object.keys(languages)) $('font-'+lang).value = typeof saved[lang] === 'string' ? saved[lang] : '';
if (languages[saved.primary]) $('primary').value = saved.primary;
function setupFontPicker(lang) {
  const input = $('font-'+lang);
  const button = elem('button', '', 'font-toggle');
  const list = elem('div', undefined, 'font-menu');
  button.type = 'button';
  button.tabIndex = -1;
  button.setAttribute('aria-label', '展开'+languages[lang]+'字体列表');
  list.id = input.id+'-list';
  list.role = 'listbox';
  list.setAttribute('aria-label', languages[lang]+'候选字体');
  list.hidden = true;
  input.role = 'combobox';
  input.autocomplete = 'off';
  input.setAttribute('aria-autocomplete', 'list');
  input.setAttribute('aria-controls', list.id);
  input.setAttribute('aria-expanded', 'false');
  input.after(button, list);

  let active = null;
  function highlight(option) {
    active?.classList.remove('highlight');
    active = option;
    if (!option) {
      input.removeAttribute('aria-activedescendant');
      return;
    }
    option.classList.add('highlight');
    input.setAttribute('aria-activedescendant', option.id);
    option.scrollIntoView({block:'nearest'});
  }
  function close() {
    highlight(null);
    list.hidden = true;
    input.setAttribute('aria-expanded','false');
  }
  function choose(name) {
    input.value = name;
    input.dispatchEvent(new Event('input', {bubbles:true}));
    close();
    input.select();
  }
  let options = [];
  function updateOptions(choices) {
    close();
    options = choices.map((name, index) => {
      const option = elem('div', name, 'font-option');
      option.id = list.id+'-'+index;
      option.role = 'option';
      option.onclick = () => choose(name);
      return option;
    });
    list.replaceChildren(...options);
  }
  function show(query = '') {
    highlight(null);
    const current = input.value.trim().toLowerCase();
    for (const option of options) {
      const name = option.textContent.toLowerCase();
      option.hidden = !name.includes(query);
      option.setAttribute('aria-selected', String(name === current));
    }
    if (options.every(option => option.hidden)) return close();
    const rect = input.getBoundingClientRect();
    const below = window.innerHeight - rect.bottom;
    list.classList.toggle('above', below < 260 && rect.top > below);
    list.hidden = false;
    list.scrollTop = 0;
    input.setAttribute('aria-expanded','true');
  }
  // Opening a populated field must never use the saved value as a search query.
  input.onclick = () => {
    if (list.hidden) input.select();
    show();
  };
  input.addEventListener('input', () => show(input.value.trim().toLowerCase()));
  input.onblur = close;
  // Keep focus on the editable combobox when using the mouse.
  button.onmousedown = list.onmousedown = event => event.preventDefault();
  button.onclick = () => {
    input.focus();
    if (list.hidden) { input.select(); show(); }
    else close();
  };
  input.onkeydown = event => {
    if (event.isComposing) return;
    if (event.key === 'Escape') return close();
    if (event.key === 'Enter' && active) {
      event.preventDefault();
      return choose(active.textContent);
    }
    if (!['ArrowDown','ArrowUp'].includes(event.key)) return;
    event.preventDefault();
    if (list.hidden) show();
    if (list.hidden) return;
    const visible = options.filter(option => !option.hidden);
    const down = event.key === 'ArrowDown';
    const start = active ? visible.indexOf(active) : (down ? -1 : 0);
    highlight(visible[(start + (down ? 1 : -1) + visible.length) % visible.length]);
  };
  return updateOptions;
}
const pickers = Object.fromEntries(Object.keys(languages).map(lang=>[lang, setupFontPicker(lang)]));

function rules(){return Object.fromEntries(Object.keys(languages).map(lang=>[lang,$('font-'+lang).value.trim()]));}
function dirty(){return !!data && (JSON.stringify(rules()) !== JSON.stringify(data.rules) || $('primary').value !== data.primary);}
function remember(){try{localStorage.setItem('ppt-font-rules-v1',JSON.stringify({...rules(),primary:$('primary').value}));}catch{}}
function notice(message,error=false){$('notice').textContent=message;$('notice').classList.toggle('error',error);$('notice').hidden=false;}
function clearNotice(){$('notice').hidden=true;}
async function api(path, options={}){
  const {_retried, ...fetchOptions}=options;
  const connection=window.fontCheckerConnection?await window.fontCheckerConnection():{base:'',token};
  let response;
  try{
    response=await fetch(connection.base+path,{...fetchOptions,headers:{'X-Session-Token':connection.token,...fetchOptions.headers}});
  }catch(error){
    if(window.fontCheckerConnection && !_retried){
      window.resetFontCheckerConnection?.();
      return api(path,{...options,_retried:true});
    }
    throw error;
  }
  if(response.status===403 && window.fontCheckerConnection && !_retried){
    window.resetFontCheckerConnection?.();
    return api(path,{...options,_retried:true});
  }
  if(!response.ok){let message='操作失败，请重试。';try{const body=await response.json();message=typeof body.detail==='string'?body.detail:message;}catch{}throw new Error(message);}
  return response;
}
function setBusy(value,label='检查字体 →'){
  busy=value;document.body.classList.toggle('busy',value);$('inspect').textContent=value?label:'检查字体 →';
  for(const button of document.querySelectorAll('main button')) button.disabled=value;
  for(const input of document.querySelectorAll('.setup input,.setup select')) input.disabled=value;
  for(const input of document.querySelectorAll('#results select,#results input')) input.disabled=value;
  $('check-numbers').textContent=value && numberMode?'正在检查…':'检查页码 →';
  if(!value){$('undo').disabled=!data?.can_undo;if(data)renderRows();refreshSelection();updateRulesWarning();}
}
function updateRulesWarning(){const changed=dirty();$('rules-warning').hidden=!changed;if(data){$('export').disabled=busy||changed;$('apply-all').disabled=busy||changed||!data.rows.some(r=>r.status==='mismatch'&&r.fixable);$('apply-selected').disabled=busy||changed||!selected.size;}}
async function work(callback,label){if(busy)return;setBusy(true,label);try{await callback();}catch(error){notice(error.message,true);}finally{setBusy(false);}}
function confirmAction(title,message,label='继续'){
  $('dialog-title').textContent=title;$('dialog-message').textContent=message;$('dialog-ok').textContent=label;
  return new Promise(resolve=>{const dialog=$('confirm-dialog');function finish(value){dialog.close();$('dialog-ok').onclick=null;$('dialog-cancel').onclick=null;dialog.oncancel=null;resolve(value);}$('dialog-ok').onclick=()=>finish(true);$('dialog-cancel').onclick=()=>finish(false);dialog.oncancel=e=>{e.preventDefault();finish(false)};dialog.showModal();});
}
async function selectFile(next){
  if(!next)return;
  if(!next.name.toLowerCase().endsWith('.pptx'))return notice('请选择 .pptx 文件。',true);
  const maxMB = Number($('max-file-mb').textContent);
  if(next.size>maxMB*1024*1024)return notice(`文件不能超过 ${maxMB} MB。`,true);
  if(data&&data.summary.fixed&&!(await confirmAction('更换文件？','当前有尚未保存的暂存修改。更换文件会清除这些修改。','更换文件')))return;
  const oldId=sessionId;file=next;sessionId=null;data=null;selected.clear();slide=0;page=0;
  $('file-name').textContent=next.name;$('file-meta').textContent=(next.size/1024/1024).toFixed(2)+' MB · 已准备好检查';
  numberReport=null;numberFilter='all';showMode(numberMode);updateRulesWarning();
  if(oldId)api('/api/sessions/'+oldId,{method:'DELETE'}).catch(()=>{});
}
$('file').addEventListener('change',e=>selectFile(e.target.files[0]));
$('drop-zone').addEventListener('dragover',e=>{e.preventDefault();if(!busy)$('drop-zone').classList.add('dragover');});
$('drop-zone').addEventListener('dragleave',()=>$('drop-zone').classList.remove('dragover'));
$('drop-zone').addEventListener('drop',e=>{e.preventDefault();$('drop-zone').classList.remove('dragover');if(!busy)selectFile(e.dataTransfer.files[0]);});
for(const input of document.querySelectorAll('.font-grid input,#primary')) input.addEventListener('input',()=>{remember();updateRulesWarning();});
const langKeys = Object.keys(languages);
const settingsDialog = $('font-settings');
let fontSettings, draft, saving = false;
const lastRules = {};
const edited = new Set();
function choicesFor(lang, settings) {
  return [...settings.fonts[lang].options, ...settings.builtins];
}
function refreshPickers(settings) {
  fontSettings = settings;
  for (const lang of langKeys) pickers[lang](choicesFor(lang, settings));
}
async function loadFonts() {
  return (await api('/api/fonts')).json();
}
async function initializeFonts() {
  const [preferences, settings] = await Promise.all([
    api('/api/preferences').then(response=>response.json()), loadFonts().catch(error => {notice(error.message, true);return null;})
  ]);
  Object.assign(lastRules, preferences.rules);
  if (settings && !fontSettings) refreshPickers(settings);
  if (data) return;
  for (const lang of langKeys) {
    if (edited.has(lang)) continue;
    const input = $('font-'+lang);
    input.value = fontSettings?.fonts[lang].default || lastRules[lang] || input.value;
  }
  if (!edited.has('primary') && languages[preferences.primary]) $('primary').value = preferences.primary;
}
for (const lang of langKeys) {
  const select = elem('select');
  select.id = 'default-'+lang;
  const label = elem('label', languages[lang]+'默认字体');
  label.htmlFor = select.id;
  select.onchange = () => {
    draft.fonts[lang].default = select.value;
    settingsStatus('');
  };
  label.append(select);
  $('font-defaults').append(label);
  $('new-font-language').add(new Option(languages[lang], lang));
  $('font-'+lang).addEventListener('input', () => edited.add(lang));
}
$('primary').addEventListener('input', () => edited.add('primary'));
function settingsStatus(message, error = false) {
  $('settings-status').textContent = message;
  $('settings-status').classList.toggle('error', error);
}
function renderSettings() {
  const custom = $('custom-fonts');
  custom.replaceChildren();
  for (const lang of langKeys) {
    const item = draft.fonts[lang];
    const select = $('default-'+lang);
    select.replaceChildren(new Option('沿用上次检查', ''));
    for (const name of choicesFor(lang, draft)) select.add(new Option(name, name));
    select.value = item.default;
    for (const name of item.options) {
      const chip = elem('span', undefined, 'font-chip');
      chip.append(elem('small', languages[lang]), elem('span', name));
      const remove = elem('button', '×');
      remove.setAttribute('aria-label', '移除'+languages[lang]+'候选字体 '+name);
      remove.onclick = () => {
        if (name === item.default) {
          settingsStatus('请先更换'+languages[lang]+'默认字体，再移除此项。', true);
          select.focus();
          return;
        }
        item.options = item.options.filter(value => value !== name);
        renderSettings();
        settingsStatus('已从候选列表移除，保存后生效。');
      };
      chip.append(remove);
      custom.append(chip);
    }
  }
}
$('open-settings').onclick = async () => {
  if (busy || saving) return;
  $('open-settings').disabled = true;
  try {
    draft = await loadFonts();
    if (busy) return;
    $('add-font').reset();
    settingsStatus('');
    $('settings-intro').textContent = data
      ? '新默认字体将在下次打开时生效。当前检查结果和暂存修改会保留。'
      : '按语言选择默认字体。临时更换检查字体不会覆盖已设的默认值。';
    renderSettings();
    settingsDialog.showModal();
  } catch (error) { notice(error.message, true); }
  finally { $('open-settings').disabled = busy; }
};
function addCandidate(lang, name) {
  const existing = choicesFor(lang, draft).find(item => item.toLowerCase() === name.toLowerCase());
  if (!existing) draft.fonts[lang].options.unshift(name);
  return existing;
}
function validName(name) {
  return name && name.length <= 100 && !/^[+]|[\x00-\x1f]/.test(name);
}
$('add-font').onsubmit = event => {
  event.preventDefault();
  const input = $('new-font-name');
  const name = input.value.trim();
  const lang = $('new-font-language').value;
  if (!validName(name)) return settingsStatus('请填写具体的字体名称。', true);
  if (addCandidate(lang, name)) {
    settingsStatus(languages[lang]+'候选列表中已有该字体。', true);
    input.select();
    return;
  }
  input.value = '';
  renderSettings();
  settingsStatus('已添加到'+languages[lang]+'候选，可在上方设为默认字体。');
  $('default-'+lang).focus();
};
$('use-current').onclick = () => {
  const current = rules();
  if (!langKeys.every(lang => validName(current[lang]))) {
    return settingsStatus('请先在检查页填好四种字体，或在此分别设置。', true);
  }
  for (const lang of langKeys) {
    draft.fonts[lang].default = addCandidate(lang, current[lang]) || current[lang];
  }
  renderSettings();
  settingsStatus('已选用当前四种字体，保存后生效。');
};
$('cancel-settings').onclick = () => settingsDialog.close();
settingsDialog.oncancel = event => { if (saving) event.preventDefault(); };
$('save-settings').onclick = async () => {
  if (saving) return;
  if ($('new-font-name').value.trim()) {
    settingsStatus('还有未添加的字体，请点击“添加”或清空输入框。', true);
    $('new-font-name').focus();
    return;
  }
  saving = true;
  settingsDialog.inert = true;
  try {
    const previous = fontSettings;
    const response = await api('/api/fonts', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(draft.fonts)
    });
    const settings = await response.json();
    refreshPickers(settings);
    if (!data) {
      for (const lang of langKeys) {
        const name = settings.fonts[lang].default;
        if (name !== previous?.fonts[lang].default) {
          $('font-'+lang).value = name || lastRules[lang] || $('font-'+lang).value;
          edited.add(lang);
        }
      }
      remember();
    }
    settingsDialog.close();
    notice(data ? '设置已保存。当前检查保持不变，下次打开时使用新默认字体。' : '字体设置已保存到本机。');
  } catch (error) { settingsStatus(error.message, true); }
  finally { saving = false; settingsDialog.inert = false; }
};
initializeFonts().catch(error => notice(error.message, true));
$('inspect').onclick=async()=>{
  if(!file)return notice('请先选择一份 PPTX 文件。',true);
  for(const lang of Object.keys(languages)){if(!rules()[lang]){$('font-'+lang).focus();return notice('请填写'+languages[lang]+'标准字体。',true);}}
  if(data&&Object.values(data.summary).length&&data.can_undo&&!(await confirmAction('重新检查？','重新检查会清除当前文件的暂存修改、语言确认和保留项。','重新检查')))return;
  await work(async()=>{
    clearNotice();remember();const query=new URLSearchParams({filename:file.name,rules:JSON.stringify(rules()),primary:$('primary').value});
    const response=await api('/api/open?'+query,{method:'POST',body:file,headers:{'Content-Type':'application/octet-stream'}});
    const oldId=sessionId;data=await response.json();numberReport=data.page_numbers;numberFilter='all';renderNumbers();Object.assign(lastRules,data.rules);sessionId=data.session_id;if(oldId)api('/api/sessions/'+oldId,{method:'DELETE'}).catch(()=>{});
    selected.clear();slide=0;page=0;filter='issues';render();notice('检查完成。'+data.summary.verdict+'。页码结果可在「页码检查」中查看。');
  },'正在检查…');
};
function filteredRows(){return data?data.rows.filter(row=>(!slide||row.slide===slide)&&(filter==='all'||(filter==='issues'?['mismatch','review'].includes(row.status):row.status===filter))):[];}
function visibleRows(){return filteredRows().slice(page*PAGE_SIZE,(page+1)*PAGE_SIZE);}
function elem(tag,text,className){const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(className)node.className=className;return node;}
function render(){
  $('empty').hidden=true;$('results').hidden=false;
  for(const key of ['slides','mismatch','review','fixed'])$('count-'+key).textContent=data.summary[key];
  $('verdict').textContent=data.summary.verdict;
  $('save-summary').textContent=`${data.summary.fixed} 处已修正 · ${data.summary.retained} 处保留原样 · ${data.summary.skipped} 处已跳过`;
  $('undo').disabled=!data.can_undo;
  $('slide-nav').replaceChildren();
  const pages=[{number:0},...data.slides];
  const issueCounts=new Map();for(const row of data.rows)if(['mismatch','review'].includes(row.status))issueCounts.set(row.slide,(issueCounts.get(row.slide)||0)+1);
  for(const item of pages){const count=item.number?(issueCounts.get(item.number)||0):data.summary.mismatch+data.summary.review;const button=elem('button',undefined,item.number===slide?'active':'');button.append(elem('span',item.number?'第 '+item.number+' 页'+(item.hidden?' · 隐藏':''):'全部页面'),elem('small',String(count)));button.setAttribute('aria-current',item.number===slide?'true':'false');button.onclick=()=>{slide=item.number;page=0;selected.clear();render();};$('slide-nav').append(button);}
  for(const button of document.querySelectorAll('[data-filter]')){button.classList.toggle('active',button.dataset.filter===filter);button.setAttribute('aria-pressed',String(button.dataset.filter===filter));}
  $('coverage-box').hidden=!data.coverage.length;
  $('coverage-summary').textContent=`${data.coverage.length} 项未完整覆盖，需在 PowerPoint 中人工检查`;
  $('coverage-list').replaceChildren(...data.coverage.map(item=>elem('li',`第 ${item.slide} 页 · ${item.object_name}：${item.reason}`)));
  renderRows();updateRulesWarning();
}
function renderRows(){
  const rows=filteredRows();page=Math.min(page,Math.max(0,Math.ceil(rows.length/PAGE_SIZE)-1));
  $('rows').replaceChildren();
  for(const row of visibleRows()){
    const tr=elem('tr');const checkCell=elem('td',undefined,'check-col');const checkbox=elem('input');checkbox.type='checkbox';checkbox.checked=selected.has(row.id);checkbox.disabled=!['mismatch','review'].includes(row.status);checkbox.setAttribute('aria-label','选择第 '+row.slide+' 页 '+row.text.slice(0,30));checkbox.onchange=()=>{checkbox.checked?selected.add(row.id):selected.delete(row.id);refreshSelection();};checkCell.append(checkbox);tr.append(checkCell);
    const objectCell=elem('td','第 '+row.slide+' 页');const objectName=elem('span',row.object_name,'object-label');objectName.title=row.object_name;objectCell.append(objectName);tr.append(objectCell);
    const textCell=elem('td');textCell.append(elem('span',row.text.length>90?row.text.slice(0,90)+'…':row.text,'snippet'));const details=elem('details',undefined,'row-details');details.append(elem('summary','查看文字与位置'),elem('p',row.context),elem('p',row.location+'\n'+row.language_source+'\n'+row.font_source+'\n'+row.reason));textCell.append(details);tr.append(textCell);
    const languageCell=elem('td');const select=elem('select',undefined,'language-select');select.setAttribute('aria-label','设置字体规则：'+row.text.slice(0,25));const unknown=elem('option','待确认');unknown.value='';select.append(unknown);for(const [code,label]of Object.entries(languages)){const option=elem('option',label);option.value=code;select.append(option);}select.value=row.language||'';select.disabled=!row.editable;select.onchange=()=>{if(select.value)doAction('language',[row.id],{language:select.value});else select.value=row.language||'';};languageCell.append(select);if(row.suggested_language&&!row.language)languageCell.append(elem('small','建议：'+languages[row.suggested_language],'language-hint'));if((row.embedded_latin||row.numeric||row.symbol)&&row.language_source!=='人工指定'){
      const kind=row.embedded_latin?'英文':row.numeric?'数字':'符号';
      const scope=['组合','页面','文档','表格'].find(name=>row.language_source.includes(name))||'主体';
      languageCell.append(elem('small',kind+'随'+scope,'language-hint'));
    }
    tr.append(languageCell);
    const fontCell=elem('td');
    if(row.body_font)fontCell.append(elem('div','主体　'+row.body_font,'font-body'));
    const slot=row.font_slot==='latin'?'西文　':row.font_slot==='ea'?'东亚　':'';
    const theme=row.font_source.includes('→ 主题')?'（主题）':'';
    fontCell.append(elem('div',slot+(row.actual||'无法确定')+theme,'font-actual'));
    if(row.status!=='skipped')fontCell.append(elem('div','→ '+(row.expected||'确认语言后显示'),'font-expected'));
    tr.append(fontCell);
    const actionCell=elem('td');actionCell.append(elem('span',statuses[row.status],'status '+row.status));
    if(row.status==='skipped')actionCell.append(elem('small','主体合规，保持原样','skip-reason'));
    if(row.status==='review'){
      const why=row.can_set_target?'原字体来源不明':row.reason;
      actionCell.append(elem('small',why,'review-reason'));
    }
    if(row.can_set_target){
      const assign=elem('button','设为目标字体','row-action');
      assign.onclick=()=>doAction('set_target',[row.id]);
      actionCell.append(assign);
    }
    if(!row.can_set_target&&row.fixable&&['mismatch','review'].includes(row.status)){const apply=elem('button','修正','row-action');apply.onclick=()=>doAction('apply',[row.id]);actionCell.append(apply);}
    if(['mismatch','review'].includes(row.status)){const retain=elem('button','保留原样','row-action');retain.onclick=()=>doAction('retain',[row.id]);actionCell.append(retain);}
    if(['fixed','retained'].includes(row.status)){const restore=elem('button','恢复原项','row-action');restore.onclick=()=>doAction('restore',[row.id]);actionCell.append(restore);}
    tr.append(actionCell);$('rows').append(tr);
  }
  $('no-rows').hidden=rows.length!==0;
  $('page-info').textContent=rows.length?`共 ${rows.length} 个文字片段 · 第 ${page+1} / ${Math.ceil(rows.length/PAGE_SIZE)} 页`:'共 0 项';
  $('prev-page').disabled=page===0;$('next-page').disabled=(page+1)*PAGE_SIZE>=rows.length;
  refreshSelection();
}
function refreshSelection(){
  $('selection-count').textContent=`已选择 ${selected.size} 项`;
  const chosen=data?data.rows.filter(r=>selected.has(r.id)):[];
  $('apply-selected').disabled=busy||dirty()||!chosen.length||chosen.some(r=>!r.fixable&&!r.can_set_target);
  $('retain-selected').disabled=busy||!selected.size;
  const candidates=visibleRows().filter(r=>['mismatch','review'].includes(r.status));
  $('select-all').checked=candidates.length>0&&candidates.every(r=>selected.has(r.id));
  $('select-all').indeterminate=candidates.some(r=>selected.has(r.id))&&!$('select-all').checked;
}
async function doAction(operation,ids=[],extra={}){
  if(dirty())return notice('字体规则已变化，请先重新检查，或恢复上次规则。',true);
  await work(async()=>{const response=await api(`/api/sessions/${sessionId}/actions`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({operation,ids,...extra})});data=await response.json();selected.clear();render();notice(operation==='undo'?'已撤销上一步。':['apply','apply_all','set_target'].includes(operation)?'字体修正已暂存，请另存为 PPTX。':'已更新项目。');},'正在处理…');
}
$('select-all').onchange=()=>{for(const row of visibleRows().filter(r=>['mismatch','review'].includes(r.status))){$('select-all').checked?selected.add(row.id):selected.delete(row.id);}renderRows();};
for(const button of document.querySelectorAll('[data-filter]'))button.onclick=()=>{filter=button.dataset.filter;page=0;selected.clear();render();};
$('prev-page').onclick=()=>{page--;selected.clear();renderRows();};$('next-page').onclick=()=>{page++;selected.clear();renderRows();};
$('apply-selected').onclick=async()=>{
  const count=data.rows.filter(row=>selected.has(row.id)&&row.can_set_target).length;
  if(count && !(await confirmAction('指定目标字体？',`选中项中有 ${count} 处原字体无法确定。将按已识别的语言设置目标字体，并统一其他选中项。`,'统一所选项')))return;
  doAction(count?'set_target':'apply',[...selected]);
};
$('retain-selected').onclick=()=>doAction('retain',[...selected]);$('undo').onclick=()=>doAction('undo');
$('apply-all').onclick=async()=>{const count=data.rows.filter(r=>r.status==='mismatch'&&r.fixable).length;if(await confirmAction('统一全部可修正项',`将修正整份文件中 ${count} 个文字片段，不受当前页面筛选影响。\n待确认、保留和已跳过的片段不会被修改。`, '统一 '+count+' 项'))doAction('apply_all');};
async function saveResponse(response,name){
  const blob=await response.blob();const url=URL.createObjectURL(blob);const link=elem('a');link.href=url;link.download=name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
}
$('export').onclick=()=>work(async()=>{const response=await api(`/api/sessions/${sessionId}/export`,{method:'POST'});const result=JSON.parse(decodeURIComponent(response.headers.get('X-Verification')));await saveResponse(response,data.filename.slice(0,-5)+'_字体统一.pptx');notice(`文件已生成并交给浏览器保存。已修正 ${result.changed_segments} 处；剩余不符合 ${result.remaining_mismatch} 处、待确认 ${result.remaining_review} 处、保留 ${result.retained} 处。文字内容与页数校验通过。请打开新文件检查排版。`);},'正在生成文件…');
$('report').onclick=()=>work(async()=>{const response=await api(`/api/sessions/${sessionId}/report`);await saveResponse(response,data.filename.slice(0,-5)+'_字体检查报告.csv');notice('检查报告已生成并交给浏览器保存。');},'正在导出报告…');
$('exit').onclick=async()=>{if(busy)return;if(!(await confirmAction('退出工具？','退出后会清除当前会话和暂存修改。请先另存为需要保留的文件。','退出')))return;try{await api('/api/shutdown',{method:'POST'});notice('工具已退出，可以关闭此页面。');setBusy(true,'工具已退出');$('exit').disabled=true;}catch(error){notice(error.message,true);}};
window.addEventListener('beforeunload',event=>{if(data?.summary.fixed){event.preventDefault();event.returnValue='';}});

// MCP settings are independent of the current presentation.
(() => {
  const panel = $('mcp-panel'), message = $('mcp-message'), check = $('mcp-check');
  const format = $('mcp-format'), snippet = $('mcp-snippet'), copyNote = $('mcp-copy-note');
  const labels = {register:'注册', update:'更新路径', remove:'取消注册'};
  let model, pending = false;

  function feedback(text, error=false) {
    message.textContent = text;
    message.classList.toggle('mcp-error', error);
  }
  function preview() {
    snippet.value = model?.[format.value] || '';
    $('mcp-copy').textContent = format.value === 'prompt' ? '复制提示词' : '复制配置';
    copyNote.textContent = format.value === 'prompt' ? '' : '手动配置时仅合并本工具条目，请保留其他服务。';
  }
  async function run(action) {
    if (pending) return;
    pending = true;
    feedback('');
    for (const b of panel.querySelectorAll('button:not(#mcp-close)')) b.disabled = true;
    try {
      await action();
    } catch (error) {
      feedback(error.message, true);
    } finally {
      pending = false;
      for (const b of panel.querySelectorAll('button')) b.disabled = false;
      for (const id of ['mcp-test','mcp-copy','mcp-prompt']) $(id).disabled = !model?.available;
    }
  }
  async function load() {
    model = null;
    $('mcp-clients').replaceChildren();
    preview();
    feedback('正在读取本机配置…');
    model = await (await api('/api/mcp')).json();
    feedback(model.available ? '' : '缺少 MCP 组件，请检查安装目录。', !model.available);
    for (const client of model.clients) {
      const row = elem('div', undefined, 'mcp-row mcp-client');
      const details = elem('div'), buttons = elem('div', undefined, 'mcp-actions');
      details.append(elem('b', client.name), elem('span', client.label, 'mcp-state '+client.status),
                     elem('small', client.path));
      for (const operation of client.actions) {
        const button = elem('button', labels[operation], operation === 'remove' ? 'text-button' : 'button');
        button.onclick = () => changeClient(client, operation);
        buttons.append(button);
      }
      row.append(details, buttons);
      $('mcp-clients').append(row);
    }
    preview();
  }
  async function changeClient(client, operation) {
    const label = labels[operation];
    const description = {
      register:'添加 ppt-font-checker，让该客户端能启动本机字体服务。',
      update:'将 ppt-font-checker 的启动路径更新为当前组件的路径。',
      remove:'删除 ppt-font-checker 的整个配置条目，保留其他服务和已生成的文件。'
    }[operation];
    if (!await confirmAction(client.name+' · '+label, description+'\n\n'+client.path+
          '\n\n已有配置会先在同一目录备份。备份可能包含密钥，请妥善保管。',label)) return;
    await run(async () => {
      const response = await api('/api/mcp/clients/'+client.id, {method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({operation,revision:client.revision})});
      const result = await response.json();
      await load();
      feedback(label+'成功，请重启 '+client.name+'。'+(result.backup?'\n备份已保存至 '+result.backup:''));
    });
  }
  async function copy(key, inline=false) {
    if (!model?.[key]) return;
    const text = key === 'prompt' ? '已复制免注册提示词。' : '已复制配置。';
    try {
      await navigator.clipboard.writeText(model[key]);
      if (inline) copyNote.textContent = text;
      else feedback(text);
    } catch {
      format.value = key;
      preview();
      $('mcp-details').open = true;
      snippet.focus();
      snippet.select();
      copyNote.textContent = '浏览器未允许自动复制。内容已选中，请按 ⌘C 或 Ctrl+C。';
    }
  }
  function open() {
    panel.showModal();
    if (pending) return;
    $('mcp-details').open = false;
    check.textContent = '待测试';
    check.className = '';
    run(load);
  }
  $('open-mcp').onclick = open;
  $('mcp-close').onclick = () => panel.close();
  $('mcp-refresh').onclick = () => run(load);
  $('mcp-test').onclick = () => run(async () => {
    check.className = '';
    check.textContent = '正在测试…';
    try {
      const result = await (await api('/api/mcp/test',{method:'POST'})).json();
      check.textContent = '连接正常 · '+result.tools.length+' 个工具可用';
      check.className = 'mcp-ok';
    } catch (error) {
      check.textContent = '测试失败';
      check.className = 'mcp-error';
      throw error;
    }
  });
  format.onchange = preview;
  $('mcp-copy').onclick = () => copy(format.value,true);
  $('mcp-prompt').onclick = () => copy('prompt');
  if (location.hash === '#mcp') open();
})();

const numberLabels = {all:'全部',missing:'未检测到',review:'待确认',present:'已有页码'};
function showMode(numbers) {
  numberMode = numbers;
  clearNotice();
  $('font-mode').setAttribute('aria-pressed',String(!numbers));
  $('number-mode').setAttribute('aria-pressed',String(numbers));
  for (const id of ['font-options','open-settings','font-footer']) $(id).hidden=numbers;
  for (const id of ['number-options','number-footer']) $(id).hidden=!numbers;
  $('empty').hidden=numbers || !!data;
  $('results').hidden=numbers || !data;
  renderNumbers();
}
function includedSlides() {
  return numberReport.items.filter(row => !($('omit-first').checked && row.number===1)
                                        && !($('omit-hidden').checked && row.hidden));
}
function numberColumns(row) {
  return ['第 '+row.number+' 页'+(row.hidden?' · 隐藏':''),numberLabels[row.status],
          row.expected,row.value||'—',row.source||'—',row.detail];
}
function renderNumbers() {
  $('number-results').hidden=!numberMode || !numberReport;
  $('number-empty').hidden=!numberMode || !!numberReport;
  const badge=$('number-badge');
  badge.textContent='';
  if (!numberReport) {
    $('number-rows').replaceChildren();
    return;
  }
  const rows=includedSlides();
  const counts={all:rows.length,missing:0,present:0,review:0};
  for (const row of rows) counts[row.status]++;
  badge.textContent=!rows.length?'':counts.missing?' · '+counts.missing+' 页未检测到':
                    counts.review?' · '+counts.review+' 页待确认':' · 全部识别';
  badge.classList.toggle('attention',!!(counts.missing || counts.review));
  if (!numberMode) return;
  $('number-range').textContent='起始编号 '+numberReport.start+' · 跳过 '+(numberReport.slides-rows.length)+' 页';
  $('number-summary').textContent=!rows.length?'当前范围没有可检查的页面，请调整跳过选项。':
    counts.present===rows.length?'检查的 '+rows.length+' 页均识别到页码。':
    '已检查 '+rows.length+' 页，其中 '+counts.present+' 页已有页码，'+counts.missing+' 页未检测到，'+counts.review+' 页待确认。';
  for (const button of document.querySelectorAll('[data-number]')) {
    const key=button.dataset.number, active=key===numberFilter;
    button.textContent=numberLabels[key]+' '+counts[key];
    button.classList.toggle('active',active);
    button.setAttribute('aria-pressed',String(active));
  }
  const visible=rows.filter(row=>numberFilter==='all'||row.status===numberFilter);
  const fragment=document.createDocumentFragment();
  for (const row of visible) {
    const tr=elem('tr');
    numberColumns(row).forEach((value,i)=>{
      const td=elem('td');
      if (i===1) td.append(elem('span',value,'status '+(row.status==='missing'?'mismatch':row.status)));
      else td.textContent=value;
      tr.append(td);
    });
    fragment.append(tr);
  }
  $('number-rows').replaceChildren(fragment);
  $('number-none').hidden=!!visible.length;
  $('number-rows').closest('.table-scroll').scrollTop=0;
}
$('font-mode').onclick=()=>showMode(false);
$('number-mode').onclick=()=>showMode(true);
for (const id of ['omit-first','omit-hidden']) $(id).onchange=renderNumbers;
for (const button of document.querySelectorAll('[data-number]')) {
  button.onclick=()=>{numberFilter=button.dataset.number;renderNumbers();};
}
$('check-numbers').onclick=async()=>{
  if(!file)return notice('请先选择一份 PPTX 文件。',true);
  await work(async()=>{
    clearNotice();
    const response=await api('/api/page-numbers?'+new URLSearchParams({filename:file.name}),
        {method:'POST',body:file,headers:{'Content-Type':'application/octet-stream'}});
    numberReport=await response.json();
    numberFilter='all';
    renderNumbers();
  });
};
$('number-export').onclick=async()=>{
  const rows=includedSlides();
  if(!rows.length)return notice('当前范围没有可导出的页面。',true);
  const headers=[...document.querySelectorAll('#number-results th')].map(th=>th.textContent);
  const safeCsv=value=>{const text=String(value??'');return /^[=+\-@\t\r]/.test(text.trimStart())?"'"+text:text;};
  const csv=[headers,...rows.map(numberColumns)].map(row=>row.map(value=>'"'+safeCsv(value).replaceAll('"','""')+'"').join(',')).join('\r\n');
  await saveResponse(new Response(new Blob(['\uFEFF',csv],{type:'text/csv;charset=utf-8'})),file.name.slice(0,-5)+'_页码检查报告.csv');
  notice('已导出检查范围内全部 '+rows.length+' 页的页码报告。');
};
