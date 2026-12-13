import {JR_OPERATORS} from './jprail-colors.js?v=20261206-subway';
import {ROUTE_GRADES} from './jprail-filters.js?v=20261210-subway-filters';

const $=id=>document.getElementById(id);
const roman={tokyo:'東京',kyoto:'京都',osaka:'大阪',shinosaka:'新大阪',sapporo:'札幌',nagoya:'名古屋',hiroshima:'広島',fukuoka:'博多',hakata:'博多',sendai:'仙台',narita:'成田',haneda:'羽田',ueno:'上野',ikebukuro:'池袋',shinjuku:'新宿',shibuya:'渋谷',shinagawa:'品川',yokohama:'横浜',nara:'奈良',kobe:'神戸',kanazawa:'金沢',kamakura:'鎌倉',hakodate:'函館',ginza:'銀座',akihabara:'秋葉原',asakusa:'浅草',umeda:'梅田',namba:'難波'};
const forms={东:'東',滨:'浜',濱:'浜',广:'広',廣:'広',岛:'島',冈:'岡',镰:'鎌',仓:'倉',线:'線',涩:'渋',澀:'渋',谷:'谷',铁:'鉄',鐵:'鉄',龙:'竜',车:'車',关:'関',關:'関',银:'銀',叶:'葉',县:'県',桥:'橋',马:'馬',长:'長',泽:'沢',澤:'沢',神:'神',户:'戸',戶:'戸',宫:'宮',营:'営',都:'都',门:'門',台:'台',臺:'台',干:'幹',幹:'幹',区:'区',机:'機',场:'場',阪:'阪',难:'難'};
const normalize=s=>s.normalize('NFKC').toLowerCase().replace(/[ōū]/g,x=>x==='ō'?'o':'u').replace(/[\s·・-]/g,'').replace(/./gu,x=>forms[x]||x);
const key=s=>s[3]+'|'+s[4];
const track=f=>f.properties.operator+'|'+f.properties.name;
const position=s=>[s[1],s[2]];
const near=(s,t)=>Math.hypot(s[1]-t[1],(s[2]-t[2])*.82)<.0055;
const swatch=c=>`<i style="--ink-line:${c}"></i>`;

export function createExplorer({map,camera,state,subways,railColors,routeFilters,railColorInfo,featureBounds,renderDetail,canSelect,esc,changeRouteFilters,operatorPicker,redraw,updateTools,goToMap}){
 const input=$('stationSearch'),results=$('stationResults'),list=$('railResults');
 const byName=new Map(),stationIndex=[],lookup=new Map();
 let candidates=[],groups=[],hover=null,marker,overlay,choices=[],cursor=-1,frame;
 const isVisible=s=>$('showSubway').checked||!subways.forStation(s);
 // Through lines split at a JR company interface still have one full-line view.
 const through=new Set(['北陸新幹線','本四備讃線','大糸線']);
 const name=f=>subways.forFeature(f)?.name||routeFilters.familyOf(f)?.label||
  (f.properties.operator==='三国芦原線'?'三国芦原線':f.properties.name);
 const id=f=>subways.forFeature(f)?.id??routeFilters.familyOf(f)?.id??
  ((through.has(name(f))?'JR':railColors.operatorOf(f.properties.operator))+'|'+name(f));
 const operator=f=>subways.forFeature(f)?.operator||JR_OPERATORS[f.properties.operator]||railColors.operatorOf(f.properties.operator);
 const label=f=>subways.forFeature(f)?.label||operator(f)+' · '+name(f);
 const kind=f=>ROUTE_GRADES[routeFilters.gradeOf(f)]||railColorInfo(f).label;
 const groupOf=f=>groups.find(g=>g.id===id(f));
 const shown=()=>[...state.layers.values()].flatMap(l=>map.hasLayer(l)?l.getLayers():[]);
 const vicinity=s=>(byName.get(s[0])||[]).filter(t=>near(s,t)&&isVisible(t));
 const tip=L.tooltip({direction:'top',offset:[0,-8],opacity:1});
 const pane=map.createPane('railFocus');pane.style.zIndex=410;pane.style.pointerEvents='none';
 const renderer=L.canvas({pane:'railFocus',padding:.3});
 const removeMarker=()=>{if(marker)marker.remove();marker=null;};
 function repaint(){
  overlay?.remove();overlay=null;
  const highlighted=hover;if(!highlighted||state.isolated||!canSelect())return;
  const selected=shown().filter(l=>id(l.feature)===highlighted&&l.getLatLngs().length);
  overlay=L.layerGroup().addTo(map);
  for(const rim of [true,false])for(const l of selected){
   L.polyline(l.getLatLngs(),{renderer,interactive:false,weight:l.options.weight+(rim?6:2),color:rim?'#fff':l.options.color}).addTo(overlay);
  }
 }
 const focused=features=>state.isolated?features.filter(f=>id(f)===state.isolated):features;
 const info=$('mapInfo'),body=info.querySelector('.atlas-card');
 function closeCard(){
  info.hidden=true;body.replaceChildren();removeMarker();
 }
 function showCard(title,html){
  clearHover();map.closePopup();close();
  if(!$('layerPanel').hidden)$('layerToggle').click();
  document.querySelector('.rail-legend').open=false;
  $('mapInfoTitle').textContent=title;
  body.innerHTML=html;body.scrollTop=0;info.hidden=false;
 }
 $('closeMapInfo').onclick=()=>{closeCard();map.getContainer().focus({preventScroll:true});};
 map.on('movestart',closeCard);
 document.addEventListener('keydown',e=>{
  if(e.key!=='Escape'||info.hidden||$('aboutDialog').open)return;
  e.preventDefault();$('closeMapInfo').click();
 });
 const activeGroup=()=>groups.find(g=>g.id===state.isolated);
 function clearFocus(render=true){
  closeCard();clearHover();
  const isolated=state.isolated;
  state.isolated=null;
  overlay?.remove();overlay=null;$('lineFocus')?.remove();
  if(isolated)renderDetail();
  if(render){
   if(isolated)redraw();
   updateTools();
  }
 }
 function reset(){close();clearFocus(false);}
 function fitActive(){
  const group=activeGroup();if(!group)return false;
  const bounds=L.latLngBounds([]);
  for(const f of group.features)bounds.extend(featureBounds(f));
  if(bounds.isValid())camera.fitBounds(bounds,{paddingTopLeft:[36,map.getSize().x<650?133:94],paddingBottomRight:[36,60],maxZoom:14});
  return true;
 }
 function focus(group,fit=true){
  if(!group||!canSelect())return;
  if($('infrastructure').checked)$('infrastructure').click();
  closeCard();clearHover();close();map.closePopup();
  if(document.body.classList.contains('atlas-full'))$('fullMap').click();
  if(!$('layerPanel').hidden)$('layerToggle').click();
  document.querySelector('.rail-legend').open=false;
  list.parentElement.open=false;
  state.isolated=group.id;
  const cancel=$('lineFocus')||document.createElement('button');
  cancel.id='lineFocus';cancel.dataset.group=group.id;cancel.dataset.only='true';
  cancel.textContent=group.label+' ×';cancel.title='退出单线查看';
  cancel.onclick=()=>clearFocus();
  document.querySelector('.map-frame').append(cancel);
  renderDetail();redraw();updateTools();
  if(fit){goToMap();fitActive();}
 }
 function pinCard(pin){
  showCard(pin.name,`<p>${esc(pin.note)}</p>`);
 }
 function locateStation(s){
  if(state.isolated&&!state.stationPool.some(t=>t[0]===s[0]&&near(t,s)))clearFocus();
  goToMap();camera.setView(position(s),13);removeMarker();
  if(!state.annotationStations.some(p=>p.companyJunction&&p.name===s[0]&&near(s,p.station)))marker=L.circleMarker(position(s),{radius:7,color:'#193c3f',fillColor:'#fffefa',fillOpacity:1,weight:2,interactive:false}).addTo(map);
  stationCard(s);
 }
 function connections(s){
  const all=new Map();
  for(const other of vicinity(s)){
   const f=lookup.get(key(other));if(!f)continue;
   const route=id(f);
   if(route!==state.isolated&&!all.has(route))all.set(route,label(f));
  }
  return [...all.values()];
 }
 function stationCard(s){
  const pool=new Set(state.stationPool.filter(t=>t[0]===s[0]&&near(s,t)).map(key)),seen=new Set(),lines=[];
  const pins=state.annotationStations.filter(p=>p.name===s[0]&&near(p.station,s));
  for(const t of vicinity(s)){
   const f=lookup.get(key(t));if(!f)continue;
   const g=groupOf(f),matched=pool.has(key(t))&&g;
   const token=label(f)+'|'+!!matched;if(seen.has(token))continue;seen.add(token);
   lines.push(matched&&canSelect()?`<button data-locate="${groups.indexOf(g)}">${swatch(railColorInfo(f).color)}${esc(label(f))}</button>`:`<p>${esc(label(f))}${matched?'':' · 当前未匹配'}</p>`);
  }
  showCard(s[0]+'站',`<p>同名邻近站点 · ${seen.size} 条记录</p>${lines.join('')}
   ${pins.map(p=>'<p>'+esc(p.note)+'</p>').join('')}${state.selected?'<p>仅按本券图示范围匹配，乘车与上下车限制见票券详情。</p>':''}`);
 }
 body.addEventListener('click',e=>{
  const button=e.target.closest('button');if(!button)return;
  const [action,index]=Object.entries(button.dataset)[0];
  if(action==='candidate'){
   const f=candidates[Number(index)];
   if(f)focus(groupOf(f));
  }else if(action==='locate')focus(groups[Number(index)]);
 });
 const labelAt=p=>state.stationLabels.targets?.find(({box})=>p.x>=box[0]&&p.x<=box[2]&&p.y>=box[1]&&p.y<=box[3]);
 function hits(point,precise=false){
  const tolerance=matchMedia('(pointer:coarse)').matches?13:7;
  const nearest=new Map();
  for(const layer of shown()){
   if(!layer._pxBounds)continue;
   const b=layer._pxBounds;
   if(!layer.options.opacity||point.x<b.min.x-tolerance||point.x>b.max.x+tolerance||point.y<b.min.y-tolerance||point.y>b.max.y+tolerance)continue;
   const d=layer.closestLayerPoint(point)?.distance;
   if(d<=(precise?layer.options.weight/2+1:tolerance)&&(nearest.get(id(layer.feature))?.d??Infinity)>d)nearest.set(id(layer.feature),{f:layer.feature,d});
  }
  return [...nearest.values()].sort((a,b)=>a.d-b.d).map(x=>x.f);
 }
 // A Leaflet marker click may report the marker centre instead of the
 // pointer. Use the actual position for both marker and map events.
 function mapClick(e,pin){
  closeCard();clearHover();
  if(state.facilities==='ready')return;
  const p=e.originalEvent&&Number.isFinite(e.originalEvent.clientX)
    ?map.mouseEventToContainerPoint(e.originalEvent):e.containerPoint;
  const labelHit=labelAt(p);
  // A printed station name outside the stroke stays clickable. The larger
  // touch tolerance is reserved for the line itself and unlabelled space.
  candidates=hits(map.containerPointToLayerPoint(p),!!labelHit);
  if(candidates.length){
   if(!canSelect()||state.isolated)return;
   if(candidates.length===1)focus(groupOf(candidates[0]));
   else showCard('附近线路',candidates.map((f,i)=>`<button data-candidate="${i}">${swatch(railColorInfo(f).color)}${esc(label(f))}</button>`).join(''));
   return;
  }
  if(pin){pinCard(pin);return;}
  const station=labelHit||state.stationLabels.targets?.find(t=>Math.hypot(t.x-p.x,t.y-p.y)<5);
  if(station)stationCard(station.s);
 }
 map.on('click',mapClick);
 function clearHover(){
  cancelAnimationFrame(frame);tip.remove();map.getContainer().style.cursor='';
  if(hover){hover=null;repaint();}
 }
 map.on('movestart mouseout',clearHover);
 map.on('mousemove',e=>{
  if(!canSelect()||state.isolated||!info.hidden||e.originalEvent.buttons||e.originalEvent.target.closest('.leaflet-popup,.leaflet-control')||!camera.whenIdle())return;
  cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>{
   const [f]=hits(e.layerPoint,!!labelAt(e.containerPoint));if(!f){clearHover();return;}
   if(hover!==id(f)){
    hover=id(f);repaint();map.getContainer().style.cursor='pointer';
    tip.setContent(esc(label(f)+' · '+kind(f))).setLatLng(e.latlng).addTo(map);
   }else tip.setLatLng(e.latlng);
  });
 });
 function directory(features,keep=false){
  const query=keep?$('routeQuery')?.value:'',offset=keep?list.scrollTop:0;
  const editing=keep&&document.activeElement===$('routeQuery');
  const table=new Map();
  for(const f of features){
   const k=id(f);
   if(!table.has(k))table.set(k,{id:k,label:name(f),features:[],ops:new Set()});
   const g=table.get(k);g.ops.add(operator(f));g.features.push(f);
  }
  // Switching precision only replaces source geometry. Keep the current
  // search input, focus, scroll offset and button indices when groups agree.
  if(keep&&groups.length&&groups.length===table.size&&groups.every(g=>table.has(g.id))){
   groups=groups.map(g=>table.get(g.id));return;
  }
  groups=[...table.values()].sort((a,b)=>a.label.localeCompare(b.label,'ja'));
  list.parentElement.querySelector('summary').textContent='匹配线路 · '+groups.length;
  const locked=!canSelect();
  list.innerHTML=(locked?'<small class="route-lock">清除线路筛选和 Pass 后可查看单线简介。</small>':'')+'<input type="search" id="routeQuery" placeholder="搜索线路 / 运营方" aria-label="搜索匹配线路">'+groups.map((g,i)=>`<button class="rail-result-line" data-route="${i}" data-line="${esc(g.id)}" ${locked?'disabled':''}>${swatch(railColorInfo(g.features[0]).color)}<strong>${esc(g.label)}</strong><small>${esc([...g.ops].join(' · '))}</small></button>`).join('')+'<span id="emptyRoutes" '+(groups.length?'hidden':'')+'>没有匹配线路</span>';
  $('routeQuery').oninput=e=>{
   let count=0;
   for(const row of list.querySelectorAll('button')){row.hidden=!normalize(row.textContent).includes(normalize(e.target.value));if(!row.hidden)count++;}
   $('emptyRoutes').hidden=count>0;
  };
  if(query){$('routeQuery').value=query;$('routeQuery').dispatchEvent(new Event('input'));}
  if(editing)$('routeQuery').focus({preventScroll:true});
  list.scrollTop=offset;
 }
 list.onclick=e=>{
  const row=e.target.closest('[data-route]');if(!row)return;
  list.parentElement.open=false;focus(groups[Number(row.dataset.route)]);
 };
 function indexStations(){
  for(const f of state.overviewNetwork.features)lookup.set(track(f),f);
  for(const [index,s] of state.stations.entries()){
   const nearby=byName.get(s[0])||[];
   if(!nearby.some(t=>near(t,s)))stationIndex.push({s,index,text:normalize(s[0])});
   nearby.push(s);byName.set(s[0],nearby);
  }
  input.disabled=false;
 }
 function historyItems(){
  try{const items=JSON.parse(localStorage.getItem('jprail-search'));return Array.isArray(items)?items.filter(s=>typeof s==='string').slice(0,5):[];}catch{return [];}
 }
 function close(){results.replaceChildren();cursor=-1;choices=[];input.setAttribute('aria-expanded','false');}
 function search(){
  close();
  const raw=input.value.trim(),text=normalize(raw).replace(/(駅|站|station)$/,'');
  const q=Object.hasOwn(roman,text)?roman[text]:text==='福岡'?'博多':text;
  if(!raw){
   for(const recent of historyItems())choices.push({title:recent,subtitle:'最近搜索',run:()=>{input.value=recent;search();}});
  }else if(q){
   const center=map.getCenter(),matched=new Set(state.stationPool.map(s=>key(s)+'|'+s[0]));
   const stations=[];
   for(const item of stationIndex){
    if(!item.text.includes(q))continue;
    const stops=vicinity(item.s),stop=stops.find(t=>matched.has(key(t)+'|'+t[0]))||stops[0];if(!stop)continue;
    stations.push({...item,stops,stop,score:(item.text===q?0:10)+(matched.has(key(stop)+'|'+stop[0])?0:3)+center.distanceTo(position(stop))/1e6});
   }
   stations.sort((a,b)=>a.score-b.score);
   for(const {stop:s,index,stops} of stations.slice(0,7)){
    const routes=[...new Set(stops.map(t=>lookup.get(key(t))).filter(Boolean).map(label))];
    choices.push({title:s[0],subtitle:routes.slice(0,3).join(' / ')+(routes.length>3?' 等 '+routes.length+' 线':''),index,run:()=>{
     locateStation(s);
    }});
   }
   const lines=(canSelect()?groups:[]).filter(g=>normalize(g.label+' '+label(g.features[0])).includes(q)).sort((a,b)=>Number(normalize(b.label)===q)-Number(normalize(a.label)===q));
   for(const g of lines.slice(0,5))choices.push({title:g.label,subtitle:'线路 · '+[...g.ops].join(' / '),run:()=>focus(g)});
   for(const op of operatorPicker.operators.filter(op=>normalize(op+(JR_OPERATORS[op]||subways.operatorLabels.get(op)||'')).includes(q)).slice(0,4)){
    choices.push({title:JR_OPERATORS[op]||subways.operatorLabels.get(op)||op,subtitle:'运营方 · 切换至线路浏览',run:()=>{
     $('railGrade').value=$('railLine').value=$('railMetro').value='';
     operatorPicker.set([op]);changeRouteFilters();
    }});
   }
  }
  results.innerHTML=choices.map((c,i)=>`<button data-choice="${i}" ${c.index!=null?'data-station="'+c.index+'"':''}>${esc(c.title)}<small>${esc(c.subtitle)}</small></button>`).join('')||(raw?'<button disabled>未找到结果，请尝试其他站名或清除线路筛选</button>':'');
  input.setAttribute('aria-expanded',!!results.children.length);
 }
 results.onclick=e=>{
  const b=e.target.closest('[data-choice]');if(!b)return;
  const item=choices[Number(b.dataset.choice)];close();
  try{localStorage.setItem('jprail-search',JSON.stringify([...new Set([item.title,...historyItems()])].slice(0,5)));}catch{}
  input.value=item.title;input.blur();item.run();
 };
 input.disabled=true;input.setAttribute('aria-controls','stationResults');
 input.oninput=search;input.onfocus=search;input.onclick=()=>{if(!choices.length)search();};
 input.onkeydown=e=>{
  if(e.isComposing)return;
  if(e.key==='Escape'){e.preventDefault();input.value='';close();closeCard();map.closePopup();return;}
  if(!choices.length)return;
  if(e.key==='Enter'){e.preventDefault();results.children[Math.max(cursor,0)].click();}
  else if(['ArrowUp','ArrowDown'].includes(e.key)){
   e.preventDefault();results.children[cursor]?.classList.remove('pointed');
   cursor=(cursor+(e.key==='ArrowDown'?1:cursor<0?0:-1)+choices.length)%choices.length;
   const next=results.children[cursor];next.classList.add('pointed');next.scrollIntoView({block:'nearest'});
  }
 };
 document.addEventListener('pointerdown',e=>{if(!e.target.closest('.station-search'))close();});
 function restore(params,hasView){
  const value=params.get('focus');
  const group=groups.find(g=>g.id===value||g.features.some(f=>track(f)===value));
  if(group)focus(group,!hasView);
 }
 return {directory,connections,locateStation,indexStations,reset,repaint,focused,restore,closeCard,clearFocus,pinCard,mapClick,activeGroup,fitActive};
}
