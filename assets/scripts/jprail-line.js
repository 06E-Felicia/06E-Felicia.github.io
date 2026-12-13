// Load the history catalogue only on the first line selection. A late response
// belongs to its original panel, even if the same line has since been reopened.
const $=id=>document.getElementById(id);
let profiles;
function histories(){
 return profiles??=fetch('assets/data/jprail/line-history.json?v=20261213-rail4')
  .then(r=>{if(!r.ok)throw new Error(String(r.status));return r.json();})
  .catch(error=>{profiles=null;throw error;});
}
export function refreshLineStops(state,explorer){
 const index=$('lineStops');
 if(!index||index.dataset.group!==state.isolated)return;
 const summary=index.querySelector('summary'),names=index.querySelector('p');
 if(!state.stations.length){
  summary.textContent=state.stationError?'车站数据暂不可用':'正在读取车站…';return;
 }
 // Geometry changes on zoom. The station catalogue does not. Keep the
 // reader's scroll position and keyboard focus through these redraws.
 if(index.dataset.ready)return;
 index.dataset.ready='true';
 const stops=[...new Map(state.stationPool.map(s=>[s[0],s])).values()].sort((a,b)=>a[0].localeCompare(b[0],'ja'));
 const nearby=stops.map(s=>({s,routes:explorer.connections(s)})).filter(x=>x.routes.length)
  .sort((a,b)=>b.routes.length-a.routes.length);
 const stationButton=s=>{
  const button=document.createElement('button');
  button.type='button';button.textContent=s[0];button.title='定位 '+s[0]+' 站';
  button.onclick=()=>explorer.locateStation(s);
  return button;
 };
 summary.textContent='沿线站名 · '+stops.length;
 stops.forEach((s,i)=>{if(i)names.append(' · ');names.append(stationButton(s));});
 const links=$('lineLinks');
 links.hidden=!nearby.length;
 for(const {s,routes} of nearby.slice(0,5)){
  const item=stationButton(s),desc=document.createElement('small');
  desc.textContent=routes.slice(0,3).join('、')+(routes.length>3?' 等 '+routes.length+' 线':'');
  item.append(desc);links.querySelector('div').append(item);
 }
 const pins=state.annotationStations.filter(pin=>pin.companyJunction);
 if(pins.length){
  $('lineJunctions').hidden=false;
  for(const pin of pins)$('lineJunctions').append(stationButton(pin.station));
 }
}
export function renderLine({line,esc,linePopup,railColorInfo,exit}){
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
   <dl id="lineTech"></dl>
   <div id="lineJunctions" hidden><h4>途经的局界站</h4></div>
   <small>地图采用 2025 年末的线路资料。临时停运、施工及列车班次请以运营方公告为准。</small>
  </section>
  <section class="pass-block" id="lineLinks" hidden><h4>沿线接驳</h4>
   <small>按邻近同名站匹配，点击可定位。部分站点需出站换乘。</small><div></div></section>
  <details class="station-index" id="lineStops" data-group="${esc(line.id)}"><summary>正在读取车站…</summary>
   <small>按站名排列，点击定位并查看其他线路</small><p></p></details>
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
   function historySection(title,body,events=[]){
    const rows=events.map(([year,text])=>`<li><time>${esc(String(year))}</time><span>${esc(text)}</span></li>`).join('');
    return `<section class="pass-block"><h3>${title}</h3><p>${esc(body)}</p>
      ${rows?`<div class="line-events"><ol aria-label="${title}年表">${rows}</ol></div>`:''}</section>`;
   }
   box.innerHTML=historySection('建设历史',data.build,data.buildEvents)+
    historySection('运营历史',data.operation,data.operationEvents);
   const facts=data.facts||{};
   const note=(data.service||'').split(' · ').filter(t=>t!==facts['线路长度']&&t!=='轨距 '+facts['轨距']).join(' · ');
   $('lineService').textContent=note;
   $('lineService').hidden=!note;
   $('lineTech').innerHTML=Object.entries(facts).map(([key,value])=>`<div class="${value.length>15?'wide':''}"><dt>${esc(key)}</dt><dd>${esc(value)}</dd></div>`).join('');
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
