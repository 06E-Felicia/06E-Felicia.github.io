// Load the history catalogue only on the first line selection. A late response
// belongs to its original panel, even if the same line has since been reopened.
const $=id=>document.getElementById(id);
let profiles;
function histories(){
 return profiles??=fetch('assets/data/jprail/line-history.json?v=20261213-rail2')
  .then(r=>{if(!r.ok)throw new Error(String(r.status));return r.json();})
  .catch(error=>{profiles=null;throw error;});
}
export function refreshLineStops(state){
 const index=$('lineStops');
 if(!index||index.dataset.group!==state.isolated)return;
 const summary=index.querySelector('summary'),names=index.querySelector('p');
 if(!state.stations.length){
  summary.textContent=state.stationError?'车站数据暂不可用':'正在读取车站…';return;
 }
 const stops=[...new Set(state.stationPool.map(s=>s[0]))].sort(new Intl.Collator('ja').compare);
 summary.textContent='沿线站名 · '+stops.length;
 names.textContent=stops.join(' · ')||'该区段暂无车站记录';
}
export function renderLine({line,state,esc,linePopup,railColorInfo,exit}){
 const panel=$('detailPanel'),root=$('passDetail');
 panel.classList.remove('expanded');panel.scrollTop=0;
 const color=railColorInfo(line.features[0]).color;
 const operators=esc([...line.ops].join('、'));
 root.innerHTML=`<div class="detail-top"><span class="eyebrow">线路简介</span>
  <button class="expand-sheet" id="expandDetail" aria-expanded="false">展开详情</button>
  <button id="closeDetail" type="button" aria-label="退出单线查看">×</button></div>
  <div class="line-heading" style="--ink-line:${esc(color)}">
   <h2>${esc(line.label)}</h2><div class="line-ends" id="lineEnds"></div>
  </div>
  <div id="lineHistory" aria-live="polite">正在读取线路沿革…</div>
  <section class="pass-block line-today"><h3>现状</h3>
   <p>${operators}</p>
   <p id="lineService"></p>
   <small>地图采用 2025 年末的线路资料。临时停运、施工及列车班次请以运营方公告为准。</small>
  </section>
  <details class="station-index" id="lineStops" data-group="${esc(line.id)}"><summary>正在读取车站…</summary>
   <small>按站名排列，非列车停站顺序</small><p></p></details>
  <details class="line-evidence"><summary>资料与配色来源</summary>
   <p id="lineReferences"></p>
   <p><a href="https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N02-2025.html" target="_blank" rel="noopener">国土交通省 · 铁路与车站 ↗</a></p>
   ${line.features.map(f=>'<p>'+linePopup(f)+'</p>').join('')}</details>`;
 $('closeDetail').onclick=exit;
 const box=$('lineHistory');
 async function load(){
  try{
   const data=(await histories())[line.id];
   if(!box.isConnected)return;
   if(!data)throw new Error('No line history');
   if(data.ends)$('lineEnds').textContent=data.ends.join(' — ');
   box.innerHTML=`<section class="pass-block"><h3>建设历史</h3><p>${esc(data.build)}</p></section>
    <section class="pass-block"><h3>运营历史</h3><p>${esc(data.operation)}</p></section>`;
   $('lineService').textContent=data.service||'';
   const link=(url,label)=>`<a href="${esc(url)}" target="_blank" rel="noopener">${label} ↗</a>`;
   $('lineReferences').innerHTML=(data.source?link(data.source,'相关机构资料')+'<br>':'')+
    link('https://ja.wikipedia.org/w/index.php?oldid='+data.ref,'日文维基百科 · 沿革记录');
  }catch{
   if(!box.isConnected)return;
   box.innerHTML='线路沿革加载失败。<button class="detail-fit">重新加载</button>';
   box.querySelector('button').onclick=()=>{box.textContent='正在读取线路沿革…';load();};
  }
 }
 load();
}
