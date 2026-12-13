import {createStationLabels,isCompanyPin} from './jprail-stations.js?v=20261213-rail2';
import {createCamera} from './jprail-camera.js?v=20261213-rail2';
import {createStreetMap} from './jprail-basemap.js?v=20261213-rail2';
import {officialStationPins,companyStationPins,stationAnnotations} from './jprail-boundaries.js?v=20261113-seikan18';
import {createRailColors,JR_OPERATORS,isSeikanShared} from './jprail-colors.js?v=20261206-subway';
import {createRouteFilters,createOperatorPicker,ROUTE_GRADES} from './jprail-filters.js?v=20261210-subway-filters';
import {createSubways} from './jprail-subway.js?v=20261213-rail2';
import {createPassOperatorFilter} from './jprail-pass-filters.js?v=20261206-subway';
import {renderLine,refreshLineStops} from './jprail-line.js?v=20261213-rail4';
import {createExplorer} from './jprail-explorer.js?v=20261213-rail3';
import {setupTools,restoreTools} from './jprail-tools.js?v=20261213-rail2';
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const GRADES = {
 highspeed:{label:'高速铁路 / 新干线',color:'#ff0c00'},main:{label:'主干线',color:'#ff8100'},
 branch:{label:'支线',color:'#c4b600'},industrial:{label:'工业 / 专用线',color:'#87491d'},
 subway:{label:'地铁',color:'#0300c3'},light_rail:{label:'轻轨',color:'#00bd14'},tram:{label:'路面电车',color:'#d877b8'},
 unclassified:{label:'未分类 / 其他',color:'#343c39'}
};
const NATIONAL = [[30.7,129.35],[45.65,145.95]];
const metros={metros:{}};
let explorer,metroRequest,rangeRequest,tools,filterRevision=0,detailRevision=0;
function loadMetros(){
 return metroRequest??=json('assets/data/jprail/metro-ranges.json').then(data=>Object.assign(metros,data))
  .catch(error=>{metroRequest=null;throw error;});
}
const state = {isolated:null,passes:[],network:null,overviewNetwork:null,detailNetwork:null,detailStatus:"overview",stations:[],boundaryMarkers:null,companyBoundaries:[],companyStations:[],annotationStations:[],selected:null,active:null,layers:new Map(),passCoverage:[],displayed:[],paintFeatures:[],stationPool:[],pinnedStations:[],basemap:{status:"loading",tiles:0},stationLabels:{count:0,names:[],mode:"主要枢纽"}};
let map, infra, railRenderer, contextRenderer, stationLabels, camera, streets, toastTimer, detailPromise, renderedBounds, railColors, routeFilters, operatorPicker, facilityColorOverlay, facilityPaintFeatures, homeView=true;
let subways, matchesPassOperator;
const geometryBounds=new WeakMap();
function toast(message) { $('toast').textContent=message; $('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,4500); }
function duration(p) { return p.durations.map(v=>typeof v==='number'?`${v} 日`:v).join(' / '); }
function currentDateJST() { return new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Tokyo',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date()); }
export function gradeOf(feature) {
 if(subways?.forFeature(feature))return 'subway';
 return isSeikanShared(feature)?'highspeed':feature.properties.grade || (feature.properties.kind==='1'?'highspeed':'unclassified');
}
export function railColorInfo(feature) {
 const themed=subways?.forFeature(feature)??railColors?.forFeature(feature);
 if(themed)return themed;
 const grade=gradeOf(feature),item=GRADES[grade]||GRADES.unclassified;
 return {id:'other:'+grade,label:item.label+'（原等级色）',color:item.color,basis:'未纳入本次铁路公司配色'};
}
function scaleWidth(widths){
 const t=Math.min(2,Math.max(0,(map.getZoom()-6)/4));
 return widths[0]+Math.min(1,t)*(widths[1]-widths[0])+Math.max(0,t-1)*(widths[2]-widths[1]);
}
export function railStyle(feature){
 const info=railColorInfo(feature);
 const sizes=gradeOf(feature)==='highspeed'?[2.5,3.5,5]:info.id==='jr'?[1.6,2.5,4]:
  info.id.startsWith('subway:')?[1.5,2.5,4]:[1.4,2.3,3.5];
 const compact=state.selected&&state.displayed.length<=4;
 return {color:info.color,weight:Math.max(compact?3:state.selected?scaleWidth([2.25,3.75,3.75]):0,scaleWidth(sizes)),opacity:1};
}
export function contextStyle(feature){
 const original=$('contextMode').value==='original';
 return {color:'#7A828A',weight:original?railStyle(feature).weight:scaleWidth([.8,1.3,2]),opacity:original?.8:.36};
}
export function matchesRailFilters(feature,grade,operator) {
 return routeFilters.matches(feature,{grade,operators:Array.isArray(operator)?operator:operator?[operator]:[]});
}
function readRouteFilters(){return {grade:$('railGrade').value,line:$('railLine').value,metro:$('railMetro').value,operators:[...$('railOperator').selectedOptions].map(o=>o.value).filter(Boolean)};}
function canSelect(){
 return !state.selected&&!routeFilters.active(state.routeFilters||{})&&!routeFilters.active(readRouteFilters());
}
function requestsSubway(filter) {
 return filter.grade==='subway'||(!filter.grade&&filter.operators.some(op=>op==='subway'||subways?.operatorLabels.has(op)));
}
function clearRouteFilters(){
 filterRevision++;
 for(const id of ['railGrade','railLine','railMetro'])$(id).value='';
 for(const option of $('railOperator').options)option.selected=false;
 $('railOperatorSearch').value='';$('railOperatorSearch').dispatchEvent(new Event('input'));
 $('railOperatorPicker').open=false;$('railResults').parentElement.open=false;
 operatorPicker?.sync();$('railLineField').hidden=true;
}
async function changeRouteFilters(){
 if(!state.routeFilters)return;
 const revision=++filterRevision;
 const metro=$('railMetro').value;
 if(metro&&!metros.metros[metro]){
  $('mapState').textContent='读取都市圈区间…';
  try{await loadMetros();}catch{
   if(revision!==filterRevision)return;
   $('railMetro').value='';toast('都市圈读取失败，可重新选择重试。');
  }
  if(revision!==filterRevision)return;
 }

 if(requestsSubway(readRouteFilters()))$('showSubway').checked=true;
 homeView=false;state.selected=null;state.active=null;map.closePopup();
 renderList();renderSelection();renderDetail();updateURL();fitDisplayed();updateDetailLevel();
}
function outcode([x,y],b) { return (x<b[0]?1:0)|(x>b[2]?2:0)|(y<b[1]?4:0)|(y>b[3]?8:0); }
// Clip to the declared schematic boundary, never draw a whole long line because
// just one of its segments happens to intersect the region.
export function clipSegment(a,b,box) {
  a=[...a];b=[...b];let ca=outcode(a,box),cb=outcode(b,box);
  for(let tries=0;tries<12;tries++) {
    if(!(ca|cb))return [a,b];if(ca&cb)return null;
    const c=ca||cb;let x,y;
    if(c&8){y=box[3];x=a[0]+(b[0]-a[0])*(y-a[1])/(b[1]-a[1]);}
    else if(c&4){y=box[1];x=a[0]+(b[0]-a[0])*(y-a[1])/(b[1]-a[1]);}
    else if(c&2){x=box[2];y=a[1]+(b[1]-a[1])*(x-a[0])/(b[0]-a[0]);}
    else{x=box[0];y=a[1]+(b[1]-a[1])*(x-a[0])/(b[0]-a[0]);}
    if(c===ca){a=[x,y];ca=outcode(a,box);}else{b=[x,y];cb=outcode(b,box);}
  }return null;
}
function clipLine(coords,box) {
  const out=[];let current=[];
  for(let i=1;i<coords.length;i++) {
    const pair=clipSegment(coords[i-1],coords[i],box);
    if(!pair){if(current.length>1)out.push(current);current=[];continue;}
    const last=current.at(-1);
    if(last&&(Math.abs(last[0]-pair[0][0])>1e-6||Math.abs(last[1]-pair[0][1])>1e-6)){if(current.length>1)out.push(current);current=[];}
    if(!current.length)current.push(pair[0]);current.push(pair[1]);
  }if(current.length>1)out.push(current);return out;
}
export function coverageFeatures(network,pass) {
  if(pass.routeFeatures&&!pass.routeOverridesOnly)return pass.routeFeatures;
  const result=[];
  for(const f of network.features) {
    const p=f.properties;const segments=[];
    if(pass.routeOverridesOnly&&pass.routeFeatureKeys.has(p.operator+'|'+p.name))continue;
    for(const s of pass.selectors) {
      if(!s.operators.includes(p.operator))continue;
      if(s.kinds&&!s.kinds.includes(p.kind))continue;
      if(s.lines&&!s.lines.some(n=>p.name.includes(n)))continue;
      if(s.lineNames&&!s.lineNames.includes(p.name))continue;
      if(s.exclude&&s.exclude.some(n=>p.name.includes(n)))continue;
      const lines=f.geometry.type==='LineString'?[f.geometry.coordinates]:f.geometry.coordinates;
      if(!s.bbox)segments.push(...lines);else for(const line of lines)segments.push(...clipLine(line,s.bbox));
    }
    if(segments.length)result.push({type:'Feature',properties:p,geometry:{type:'MultiLineString',coordinates:segments}});
  }return result.concat(pass.routeFeatures||[]);
}
function linePopup(f) {
 const info=railColorInfo(f),op=info.name?info.operator:railColors.operatorOf(f.properties.operator);
 const family=routeFilters.familyOf(f);
 return `<strong>${esc(info.name??f.properties.name)}</strong><br>${esc(op)}${family?`<br><small>本线归组：${esc(family.label)}（不改变现运营方）</small>`:''}<br><small>${esc(info.label)} · ${esc(info.basis)}</small>${info.source?`<br><a href="${esc(info.source)}" target="_blank" rel="noopener">配色参考来源 ↗</a>`:''}`;
}

function renderColorLegend(features) {
 const items=new Map();
 for(const feature of features){const info=railColorInfo(feature);items.set(info.id,info);}
 const sorted=[...items.values()].sort((a,b)=>{
  const rank=id=>id==='shinkansen'?0:id==='jr'?1:id.startsWith('operator:')?2:3;
  return rank(a.id)-rank(b.id)||a.label.localeCompare(b.label,'ja');
 });
 state.colorLegend=sorted;
 $('railLegendItems').innerHTML=sorted.map(info=>`<span title="${esc(info.basis)}"><i style="--rail:${info.color}"></i>${esc(info.label)}</span>`).join('')||'<span>当前筛选没有匹配线路</span>';
}
// The mobile browser toolbar and keyboard change viewport height while the
// page scrolls. Keep the embedded map's layout height for this screen width.
// A rotation or split-screen width change gets a fresh measurement.
function stabilizeMobileMap(){
 const frame=$('map').closest('.map-frame');
 const mobile=matchMedia('(max-width:960px) and (pointer:coarse)');
 let width;
 function measure(){
  const next=mobile.matches?document.documentElement.clientWidth:0;
  if(width===next)return;
  width=next;
  frame.style.removeProperty('--mobile-map-height');
  if(width)frame.style.setProperty('--mobile-map-height',Math.round(innerHeight*.59)+'px');
 }
 measure();
 window.addEventListener('resize',measure);
 mobile.addEventListener('change',measure);
}
function setupMap() {
 stabilizeMobileMap();
 // The container ResizeObserver below handles actual layout changes.
 map=L.map('map',{trackResize:false,preferCanvas:true,zoomAnimation:true,zoomAnimationThreshold:4,zoomControl:false,zoomSnap:0,zoomDelta:.25,scrollWheelZoom:false,inertiaMaxSpeed:850,inertiaDeceleration:2200,minZoom:4,maxZoom:18,maxBounds:[[22,119],[49,156.3]],maxBoundsViscosity:.8}).fitBounds(NATIONAL,{padding:[8,8]});
 for(const [name,z] of [['railLand',150],['railBase',200],['railContext',325],['railRoutes',350],['railInfrastructure',300],['railStations',450],['railBoundaries',475]])map.createPane(name).style.zIndex=z;
 map.getPane('railContext').style.pointerEvents='none';
 // A continuous zoom scales the previous raster between refreshes. Keep
 // enough real painted margin for a .35-level zoom even at a corner anchor.
 // Casing uses the projected Leaflet path, preserving the source vertices.
 const AtlasCanvas=L.Canvas.extend({
  _fillStroke(ctx,layer){
   if(this._drawing&&layer.options.opacity&&map.getZoom()>=8){
    ctx.strokeStyle='rgba(255,255,252,.92)';ctx.lineWidth=layer.options.weight+1.6;ctx.lineJoin=ctx.lineCap='round';ctx.stroke();
   }
   L.Canvas.prototype._fillStroke.call(this,ctx,layer);
  }
 });
 railRenderer=new AtlasCanvas({pane:'railRoutes',padding:.3});
 contextRenderer=L.canvas({pane:'railContext',padding:.3});
 state.boundaryMarkers=L.layerGroup().addTo(map);
 infra=L.tileLayer('https://{s}.tiles.openrailwaymap.org/standard/{z}/{x}/{y}.png',{subdomains:'abc',pane:'railInfrastructure',opacity:0,minZoom:6,maxNativeZoom:19,maxZoom:18,attribution:'<a href="https://www.openrailwaymap.org/">OpenRailwayMap</a> · © <a href="https://www.openstreetmap.org/copyright">OSM</a>'});
 // A failed image also counts as a completed Leaflet tile. Keep the local
 // routes visible and clickable until the visible grid has actually loaded.
 infra.on('load',()=>{
  if(!map.hasLayer(infra)||map.getZoom()<6)return;
  const tiles=Object.values(infra._tiles).filter(t=>t.current);
  if(!tiles.length)return;
  state.facilities=tiles.every(t=>t.el.complete&&t.el.naturalWidth>0)?'ready':'error';
  infra.setOpacity(state.facilities==='ready'?1:0);
  if(state.facilities==='error')toast('在线设施图未能完整载入，已保留本地线路。');
  syncInfrastructure();stationLabels?.schedule();
 });
 $('infrastructure').addEventListener('change',()=>{
  if($('infrastructure').checked){explorer?.clearFocus();map.closePopup();}
  syncInfrastructure();updateDetailLevel();stationLabels?.schedule();
 });
 $('showSubway').addEventListener('change',()=>{
  map.closePopup();
  $('stationResults').replaceChildren();
  renderSelection();
  refreshDetailStops();updateURL();
 });
 map.on('zoomend',()=>{
  for(const layer of state.layers.values())layer.setStyle(railStyle);
  state.contextLayer?.setStyle(contextStyle);
  facilityColorOverlay?.setStyle(railStyle);
  syncInfrastructure();
 });
 map.on('zoomend',updateDetailLevel);
 map.on('camerarefresh',()=>{if(state.routeFilters){
  // Reproject existing paths during a gesture. Only replace the clipped
  // geometry when a new viewport extends beyond the padded detail buffer.
  const replace=state.detailStatus==='detail'&&!renderedBounds?.contains(map.getBounds().pad(railRenderer.options.padding));
  if(replace){
   for(const layer of state.layers.values())map.removeLayer(layer);
   state.layers.clear();
  }
  map.fire('viewreset');
  if(replace)renderRoutes(true);
  // Leaflet 1.9.4 normally defers Canvas paint another frame. Complete this
  // refreshed buffer now so a continuous gesture never paints a blank frame.
  for(const renderer of [railRenderer,contextRenderer]){
   if(!renderer._ctx)continue;
   L.Util.cancelAnimFrame(renderer._redrawRequest);renderer._redraw();
  }
  stationLabels?.schedule();
 }});
 map.on('moveend',()=>{
  if(state.network&&state.detailStatus==='detail')renderRoutes();
 });
 $('resetView').addEventListener('click',showAllLines);
 map.on('dragstart zoomstart',()=>homeView=false);
 const container=map.getContainer();
 const observer=new ResizeObserver(()=>{
  const size=map.getSize();
  if(size.x===container.clientWidth&&size.y===container.clientHeight)return;
  map.invalidateSize({pan:true,animate:false});
  if(homeView)fitHome();
 });
 observer.observe(container);
 camera=createCamera(map);
 streets=createStreetMap(map,summary=>{state.basemap=summary;});
 stationLabels=createStationLabels(map,()=>state.stationPool,summary=>{state.stationLabels=summary;$('stationDensity').textContent=`站名：${summary.mode} · ${summary.count} 站${summary.pinnedNames.length?' · 常驻 '+summary.pinnedNames.length+' 站':''}`;},()=>state.annotationStations,()=>[...state.layers.values()].flatMap(layer=>layer.getLayers()),railColorInfo);
 tools=setupTools({map,camera,streets,home:fitHome,fit:()=>{if(!explorer?.fitActive())fitDisplayed();},
  closeCard:()=>explorer?.closeCard(),refresh:()=>renderRoutes(true),redraw:()=>stationLabels.schedule(),toast});
 $('map').closest('.map-frame').querySelector('.rail-legend').addEventListener('toggle',()=>stationLabels.schedule());
 $('railGrade').addEventListener('change',()=>{$('railLine').value='';changeRouteFilters();});
 for(const id of ['railLine','railMetro'])$(id).addEventListener('change',changeRouteFilters);
 $('clearRailFilters').onclick=()=>{
  clearRouteFilters();renderSelection();updateURL();
  map.invalidateSize({pan:true,animate:false});
 };
 map.attributionControl.addAttribution('<a href="https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N02-2025.html">N02-25（加工）</a> · © <a href="https://www.openstreetmap.org/copyright">OSM</a> · <a href="https://www.naturalearthdata.com/">Natural Earth</a>');
}

function fitHome() {
 camera.fitBounds(NATIONAL,{padding:[8,8],reset:true});homeView=true;
}
function updateTools(){
 const line=explorer?.activeGroup();
 const filtered=routeFilters?.active(state.routeFilters||{});
 const fit=$('fitView');
 fit.hidden=!state.displayed.length||!(line||state.selected||filtered);
 fit.textContent=line?'定位线路':state.selected?'定位票券':'定位筛选';
 fit.title=line?'定位 '+line.label:state.selected?'定位本券覆盖范围':'定位当前筛选结果';
 if(state.isolated&&line)$('mapState').textContent='单线查看 · '+line.label;
 else if(state.mapCaption)$('mapState').textContent=state.mapCaption;
 stationLabels?.schedule();
}
function showAllLines() {
 const center=map.getCenter(),zoom=map.getZoom(),closingPass=!!state.selected;
 homeView=false;
 state.selected=null;state.active=null;
 $('showSubway').checked=true;
 clearRouteFilters();$('infrastructure').checked=false;
 if($('railOperatorPicker'))$('railOperatorPicker').open=false;
 map.closePopup();
 $('stationSearch').value='';$('stationResults').innerHTML='';
 // Clearing filters and closing the details can change the map's dimensions.
 // Restore the center after those controls have changed layout.
 renderSelection();renderList();
 renderDetail();
 map.invalidateSize({pan:false});
 camera.setView(center,zoom,undefined,{reset:true});
 updateURL();updateDetailLevel();
 if(closingPass)goToMap();
}
function refreshStationPool() {
 const visible=explorer?.focused(state.displayed)??state.displayed;
 const routes=new Map();for(const f of visible){const p=f.properties;routes.set(p.operator+'|'+p.name,p);}
 const pass=state.passes.find(p=>p.id===state.selected);
 state.pinnedStations=officialStationPins(pass,state.stations).filter(pin=>subwayVisible()||!subways.forStation(pin.station));
 state.companyStations=companyStationPins(state.companyBoundaries,state.displayed,state.stations);
 state.stationPool=state.routeFilters?.metro?routeFilters.metroStations(state.routeFilters.metro)
  .filter(s=>routes.has(s[3]+'|'+s[4])).map(s=>Object.assign(s.slice(0,5),{metroEnd:s[5]})):state.stations.filter(s=>{
  const p=routes.get(s[3]+'|'+s[4]);if(!p)return false;
  if(pass?.routeStationKeys&&(!pass.routeOverridesOnly||pass.routeFeatureKeys.has(s[3]+'|'+s[4]))){
   if(!pass.routeStationKeys.has(s[3]+'|'+s[4]+'|'+s[0]))return false;
   if(pass.routeOverridesOnly)return true;
  }
  return !pass||pass.selectors.some(a=>a.operators.includes(p.operator)&&(!a.kinds||a.kinds.includes(p.kind))&&(!a.lines||a.lines.some(n=>p.name.includes(n)))&&(!a.lineNames||a.lineNames.includes(p.name))&&(!a.exclude||!a.exclude.some(n=>p.name.includes(n)))&&(!a.bbox||(s[2]>=a.bbox[0]&&s[2]<=a.bbox[2]&&s[1]>=a.bbox[1]&&s[1]<=a.bbox[3])));
 });
 // A station complex keeps its diamond on a connecting line, even when
 // the actual company interface is on a different track. Do not add this
 // contextual marker to the pass's own list of applicable boundaries.
 const junctions=state.isolated?companyStationPins(state.companyBoundaries,visible,state.stations):[...state.companyStations];
 const known=new Set(junctions.map(p=>p.name));
 for(const b of state.companyBoundaries){
  if(known.has(b.name))continue;
  const station=state.stationPool.find(s=>s[0]===b.name&&Math.hypot(s[1]-b.lat,(s[2]-b.lon)*.82)<.006);
  if(station)junctions.push({station,name:b.name,role:'company',companyJunction:true,
   note:'本站的 JR 运营局界位于'+b.sides.map(s=>s.operator+' · '+s.line).join('与')+'的交接处，不代表当前所选线路或票券在此止用。'});
 }
 state.annotationStations=stationAnnotations(state.pinnedStations,junctions);
 refreshLineStops(state,explorer);
 state.boundaryMarkers.clearLayers();
 for(const pin of state.annotationStations.filter(pin=>['boundary','terminus'].includes(pin.role)||isCompanyPin(pin))){
  const boundary=pin.role==='boundary',company=pin.boundaryKind==='company';
  // Visible symbols share the station canvas and its zoom transform.
  // This transparent target only supplies the existing tooltip and popup.
  L.circleMarker([pin.station[1],pin.station[2]],{pane:'railBoundaries',bubblingMouseEvents:false,radius:isCompanyPin(pin)?8.5:boundary?6.5:4.5,stroke:false,fill:true,fillOpacity:0})
   .bindTooltip(`${esc(pin.name)} · ${company?'本券止于公司局界':isCompanyPin(pin)?(boundary?'JR 公司运营局界（本券适用边界）':'JR 公司运营局界（不等于票券边界）'):boundary?'指定线路适用边界':'已含铁路端点'}`)
   .on('click',e=>explorer?.mapClick(e,pin)).addTo(state.boundaryMarkers);
 }
 stationLabels?.schedule();
}

function subwayVisible() {return $('showSubway').checked;}
function visibleNetwork(features) {
 return subwayVisible()?features:features.filter(feature=>!subways.forFeature(feature));
}

function syncInfrastructure() {
 const filtered=Boolean(state.selected||routeFilters?.active(state.routeFilters||{}));
 const unavailable=filtered||!!state.isolated||!subwayVisible();
 $('infrastructure').disabled=unavailable;
 if(unavailable)$('infrastructure').checked=false;
 const detailed=!filtered&&$('infrastructure').checked;
 const requested=detailed&&map.getZoom()>=6;
 if(!requested){
  if(map.hasLayer(infra))map.removeLayer(infra);
  state.facilities='off';
 }else if(!map.hasLayer(infra)){
  state.facilities='loading';
  infra.setOpacity(0).addTo(map);
 }
 const showDetailed=state.facilities==='ready';
 for(const layer of state.layers.values()) {
  if(showDetailed&&map.hasLayer(layer))map.removeLayer(layer);
  else if(!showDetailed&&!map.hasLayer(layer))layer.addTo(map);
 }
 // The external raster may classify the shared three-rail corridor as a
 // conventional line. Paint the source Seikan geometry above that raster,
 // along with the subway colors from the same passenger atlas.
 if(showDetailed&&state.paintFeatures.length) {
  if(facilityPaintFeatures!==state.paintFeatures){
   if(facilityColorOverlay)map.removeLayer(facilityColorOverlay);
   facilityPaintFeatures=state.paintFeatures;
   facilityColorOverlay=L.geoJSON({type:'FeatureCollection',features:state.paintFeatures.filter(f=>isSeikanShared(f)||subways.forFeature(f))},{pane:'railRoutes',renderer:railRenderer,style:railStyle,interactive:false,smoothFactor:state.detailStatus==='detail'?.15:1});
  }
  facilityColorOverlay?.addTo(map);
 } else if(facilityColorOverlay&&map.hasLayer(facilityColorOverlay))map.removeLayer(facilityColorOverlay);
 state.facilityColorOverlay=facilityColorOverlay;
 const hint=$('infrastructureHint');
 if(!subwayVisible())hint.textContent='设施原图含地铁，已暂停显示';
 else if(state.isolated)hint.textContent='仅显示所选线路';
 else if(filtered)hint.textContent=$('contextMode').value==='off'?'未匹配线路已隐藏':'原色为匹配线路 · 灰色为其余线路';
 else if(detailed&&!requested)hint.textContent='放大地图以显示详细设施';
 else if(state.facilities==='loading')hint.textContent='设施载入中，暂显本地线路';
 else if(state.facilities==='error')hint.textContent='设施加载失败，已显示本地线路';
 else hint.textContent='原图含货运、站场、专用与停用设施';
 $('railContextLegend').hidden=!!state.isolated||!filtered||$('contextMode').value==='off';
 $('railContextLegend').querySelector('i').style.opacity=$('contextMode').value==='original'?.8:.36;
 // The optional raster has its own grade palette and cannot inherit our
 // company colors. Do not show a company legend for that separate layer.
 $('railLegendItems').hidden=showDetailed;
 $('railLegendNote').textContent=showDetailed?'当前显示 OpenRailwayMap 设施原图，叠绘地铁线路色与青函新干线红色。其余设施见原图等级图例。':'JR 普速橙黄色、新干线红色；私铁按运营方、地铁按线路着色。蓝色菱形表示运营局界。';
}
function fitDisplayed() {
 map.invalidateSize({pan:true,animate:false});
 const bounds=L.latLngBounds([]);
 for(const f of state.displayed)bounds.extend(featureBounds(f));
 if(!bounds.isValid())return;
 for(const pin of state.pinnedStations)bounds.extend([pin.station[1],pin.station[2]]);
 camera.fitBounds(bounds,{paddingTopLeft:[36,map.getSize().x<=650?96:58],paddingBottomRight:[36,60],maxZoom:12});
}
function startingFare(pass){
 const amounts=pass.price?.variants.map(v=>v.amountJPY).filter(Number.isFinite)??[];
 return amounts.length&&pass.status==='current'?'<span>¥'+Math.min(...amounts).toLocaleString('ja-JP')+' 起</span>':'';
}
function renderList() {
  const q=$('passSearch').value.trim().toLocaleLowerCase(),region=$('regionFilter').value,group=$('operatorFilter').value;
  const list=state.passes.filter(p=>(!q||[p.name,p.en,p.issuer,p.scope,...p.regions].join(' ').toLocaleLowerCase().includes(q))&&(!region||p.regions.includes(region))&&(!group||matchesPassOperator(p,group))&&($('showEnded').checked||p.status==='current'));
  $('resultCount').textContent=`${list.length} 种匹配票券`;
  $('passList').innerHTML=list.length?list.map(p=>`<button type="button" class="pass-card ${state.selected===p.id?'selected':''}" data-pass="${p.id}" aria-pressed="${state.selected===p.id}" style="--pass-color:#26746c"><span class="card-top"><span>${esc(p.issuer)}</span>${p.status==='ended'?'<span class="badge">已停售 / 已结束</span>':''}${p.domestic?'<span class="badge">不限国籍</span>':''}${p.audit?.status==='partial'?'<span class="badge">范围待核</span>':''}</span><h3>${esc(p.name)}</h3><p class="english">${esc(p.en)}</p><span class="card-bottom"><strong>${esc(duration(p))}${startingFare(p)}</strong><span>${esc(p.regions.slice(0,2).join(' · '))} <span class="card-arrow">↗</span></span></span></button>`).join(''):'<p class="no-results">没有匹配的票券。可试试地区、运营商或勾选历史票券。</p>';
}
function updateURL() {
 const url=new URL(location.href);url.searchParams.delete('passes');
 for(const key of ['view','contextMode','densityMode','baseMode','names','focus','only','facilities'])url.searchParams.delete(key);
 const filter=readRouteFilters();
 for(const [name,value] of [['pass',state.selected],['grade',filter.grade],['line',filter.line],['metro',filter.metro]])value?url.searchParams.set(name,value):url.searchParams.delete(name);
 if(subwayVisible())url.searchParams.delete('subway');else url.searchParams.set('subway','off');
 const encoded=operatorPicker?.urlValues()||{include:filter.operators,exclude:[]};
 for(const name of ['operator','excludeOperator'])url.searchParams.delete(name);
 for(const op of encoded.include)url.searchParams.append('operator',op);
 for(const op of encoded.exclude)url.searchParams.append('excludeOperator',op);
 history.replaceState(null,'',url.pathname+url.search+url.hash);
}
function featureBounds(feature) {
 if(geometryBounds.has(feature))return geometryBounds.get(feature);
 let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
 const visit=coords=>{if(typeof coords[0]==='number'){minX=Math.min(minX,coords[0]);minY=Math.min(minY,coords[1]);maxX=Math.max(maxX,coords[0]);maxY=Math.max(maxY,coords[1]);}else for(const child of coords)visit(child);};
 if(feature.bbox)[minX,minY,maxX,maxY]=feature.bbox;else visit(feature.geometry.coordinates);
 const bounds=L.latLngBounds([[minY,minX],[maxY,maxX]]);geometryBounds.set(feature,bounds);return bounds;
}
// Keep exact source vertices; only omit whole off-screen chunks. Adjacent
// chunks share their endpoint, so no segment is cut or newly connected.
const railChunks=new WeakMap();
export function windowFeature(feature,view) {
 let chunks=railChunks.get(feature);
 if(!chunks){
  chunks=[];const lines=feature.geometry.type==='LineString'?[feature.geometry.coordinates]:feature.geometry.coordinates;
  for(const line of lines)for(let start=0;start<line.length-1;start+=127){
   const points=line.slice(start,start+128),bbox=[Infinity,Infinity,-Infinity,-Infinity];
   for(const p of points){bbox[0]=Math.min(bbox[0],p[0]);bbox[1]=Math.min(bbox[1],p[1]);bbox[2]=Math.max(bbox[2],p[0]);bbox[3]=Math.max(bbox[3],p[1]);}
   chunks.push({points,bbox});
  }
  railChunks.set(feature,chunks);
 }
 const coordinates=chunks.filter(({bbox:b})=>b[2]>=view[0]&&b[0]<=view[2]&&b[3]>=view[1]&&b[1]<=view[3]).map(c=>c.points);
 return {...feature,geometry:{type:'MultiLineString',coordinates},sourceFeature:feature};
}

function renderRoutes(force=false) {
 if(!state.routeFilters)return;
 const detail=state.detailStatus==='detail',view=map.getBounds();
 // The cache must cover the renderer's padded buffer, not just today's
 // visible rectangle, so the next wheel gesture cannot reveal a data hole.
 if(!force&&renderedBounds?.contains(view.pad(railRenderer.options.padding)))return;
 renderedBounds=detail?view.pad(.35):null;state.paintBounds=renderedBounds;
 for(const layer of state.layers.values())map.removeLayer(layer);state.layers.clear();
 if(state.contextLayer){map.removeLayer(state.contextLayer);state.contextLayer=null;}
 const context=!state.isolated&&$('contextMode').value!=='off'&&Boolean(state.selected||routeFilters.active(state.routeFilters||{}));
 const network=visibleNetwork(state.network.features);
 const background=context?(detail?network.filter(f=>featureBounds(f).intersects(renderedBounds)):network):[];
 const limits=renderedBounds&&[renderedBounds.getWest(),renderedBounds.getSouth(),renderedBounds.getEast(),renderedBounds.getNorth()];
 state.paintContextFeatures=detail?background.map(f=>windowFeature(f,limits)):background;
 if(context)state.contextLayer=L.geoJSON({type:'FeatureCollection',features:state.paintContextFeatures},{pane:'railContext',renderer:contextRenderer,smoothFactor:detail?.15:1,style:contextStyle,interactive:false}).addTo(map);
 const visible=explorer?.focused(state.displayed)??state.displayed;
 const features=detail?visible.filter(f=>featureBounds(f).intersects(renderedBounds)):visible;
 const pass=state.passes.find(p=>p.id===state.selected);
 const b=renderedBounds;state.paintFeatures=detail?features.map(f=>windowFeature(f,[b.getWest(),b.getSouth(),b.getEast(),b.getNorth()])):features;
 const rank=f=>gradeOf(f)==='highspeed'?2:subways.forFeature(f)?1:0;
 const ordered=[...state.paintFeatures].sort((a,b)=>rank(a)-rank(b));
 const layer=L.geoJSON({type:'FeatureCollection',features:ordered},{pane:'railRoutes',renderer:railRenderer,smoothFactor:detail?.15:1,style:railStyle,interactive:false,onEachFeature:(f,l)=>{l.feature=f.sourceFeature||f;}}).addTo(map);
 state.layers.set(pass?.id||'filtered',layer);syncInfrastructure();explorer?.repaint();
}
async function updateDetailLevel() {
 if(!state.routeFilters)return;
 const revision=++detailRevision,wanted=map.getZoom()>=10;
 const pass=state.passes.find(p=>p.id===state.selected);
 const needsRanges=pass?.overviewRouteFeatures&&!pass.detailRouteFeatures;
 if(wanted&&(!state.detailNetwork||needsRanges)){
  $('lineDetailStatus').textContent='精细线路载入中…';
  detailPromise??=json('assets/data/jprail/network-detail.geojson').then(n=>state.detailNetwork=n)
   .catch(err=>{detailPromise=null;throw err;});
  if(needsRanges)rangeRequest??=json('assets/data/jprail/pass-ranges-detail.json').then(ranges=>{
   for(const p of state.passes)if(ranges[p.id]){
    p.detailRouteFeatures=ranges[p.id].features;p.detailRouteStationKeys=new Set(ranges[p.id].stationKeys);
   }
  }).catch(err=>{rangeRequest=null;throw err;});
  try{await Promise.all([detailPromise,needsRanges?rangeRequest:null]);}
  catch{if(revision===detailRevision&&map.getZoom()>=10)$('lineDetailStatus').textContent='精细线路读取失败，缩放后重试';return;}
  if(revision!==detailRevision||pass?.id!==(state.selected||undefined))return;
 }
 const useDetail=map.getZoom()>=10&&Boolean(state.detailNetwork),next=useDetail?'detail':'overview';
 $('lineDetailStatus').textContent=useDetail?'线路：原始精细轨迹':'线路：全国概览';
 if(state.detailStatus===next&&(!useDetail||!pass?.detailRouteFeatures||pass.routeFeatures===pass.detailRouteFeatures))return;
 state.detailStatus=next;state.network=useDetail?state.detailNetwork:state.overviewNetwork;
 for(const p of state.passes)if(p.overviewRouteFeatures){p.routeFeatures=useDetail&&p.detailRouteFeatures?p.detailRouteFeatures:p.overviewRouteFeatures;p.routeStationKeys=useDetail&&p.detailRouteStationKeys?p.detailRouteStationKeys:p.overviewRouteStationKeys;}
 renderSelection(true);
}
function renderSelection(keepFocus=false) {
 if(!keepFocus)explorer?.reset();
 const pass=state.passes.find(p=>p.id===state.selected);
 const requested=readRouteFilters();
 // Keep the last committed selection while a new metropolitan area downloads.
 const filter=requested.metro&&!metros.metros[requested.metro]?state.routeFilters:requested;
 state.routeFilters=filter;
 $('selectedPasses').innerHTML=pass?`<button class="selected-chip" type="button" data-focus="${pass.id}" style="--pass-color:#26746c">${esc(pass.name)}</button>`:`<span>${routeFilters?.active(filter)?'线路浏览 · 不叠加 Pass':'全国客运铁路'}</span>`;
 $('clearSelection').hidden=!state.selected;
 if(!state.network)return;
 const coverage=pass?coverageFeatures(state.network,pass):state.network.features;state.passCoverage=pass?coverage:[];
 const features=routeFilters.apply(visibleNetwork(coverage),filter,state.detailStatus);
 state.displayed=features;renderColorLegend(explorer?.focused(features)??features);refreshStationPool();
 renderRoutes(true);
 const metro=routeFilters.metros.get(filter.metro),family=routeFilters.families.get(filter.line);
 const title=pass?pass.name:[metro?.label,family?.label||ROUTE_GRADES[filter.grade]].filter(Boolean).join(' · ')||'全国客运铁路';
 const hiddenSubway=!subwayVisible()&&(pass?.subwayCities?.length||requestsSubway(filter));
 state.mapCaption=`${title} · ${hiddenSubway?'地铁已隐藏':features.length+' 个匹配线路组'+(features.length?'':filter.metro&&filter.grade==='highspeed'?'，都市圈不含新干线，请调整筛选条件':'，请调整筛选条件')}`;
 explorer?.directory(features,keepFocus);updateTools();
 if(filter.operators.length){
  const holder=$('selectedPasses');holder.replaceChildren();
  for(const op of filter.operators){
   const chip=document.createElement('button');chip.className='selected-chip';
   chip.textContent=(JR_OPERATORS[op]||subways.operatorLabels.get(op)||op)+' ×';
   chip.onclick=()=>{operatorPicker.set(filter.operators.filter(other=>other!==op));changeRouteFilters();};
   holder.append(chip);
  }
 }
 $('clearRailFilters').hidden=!routeFilters.active(filter);
 $('railLineField').hidden=filter.grade!=='main';
 const notes=[];
 if(routeFilters.active(filter))notes.push('线路浏览模式 · 不叠加 Pass；运营方多选取并集，与等级／都市圈取交集。');
 if(filter.grade==='main')notes.push('本线按正式路名归组，含转交区段；不补画已缺失的铁路。');
 if(filter.grade==='branch')notes.push('地方／其他线指本线、新干线之外的 JR 普速线，包含都市通勤线；不是票价分类。');
 if(filter.grade==='private')notes.push('私铁线按现运营方筛选，包含第三部门及接收的原本线路段。');
 if(filter.grade==='subway')notes.push('地铁等级收录九市十套系统，按各线自身颜色显示。');
 if(metro)notes.push(`${metro.label}：新干线仅作灰色参考；${metro.circles.map(c=>c.label+'站周边约 '+c.km+' km').join('、')}内的完整站间区段，着色在车站收尾，为浏览示意，不表示票券边界。`);
 $('railFilterNote').textContent=notes.join(' ');$('railFilterNote').hidden=!notes.length;
}
function fitPass(id) {
 if(state.displayed.length)fitDisplayed();
 else toast(state.passCoverage.length?'请开启「显示地铁」以定位本券范围。':'当前 Pass 没有已记录的匹配线路。');
}
function showPass(id,fit=true) {
 map.closePopup();
 clearRouteFilters();if($('railOperatorPicker'))$('railOperatorPicker').open=false;
 if(fit&&state.passes.find(pass=>pass.id===id)?.subwayCities?.length)$('showSubway').checked=true;
 homeView=false;state.selected=id;state.active=id;renderSelection();renderList();renderDetail();updateURL();if(fit){fitPass(id);updateDetailLevel();}
 if(fit&&matchMedia('(max-width:960px)').matches)requestAnimationFrame(()=>{
  if(state.selected===id&&state.active===id)goToMap();
 });
}
function renderPinnedStops(p) {
 const info=p.stationPins;if(!info)return '';
 const pins=info.stations,company=pins.filter(pin=>pin.boundaryKind==='company');
 return `<section class="detail-section"><h4>适用边界与铁路端点</h4><div class="boundary-stations">${pins.map(pin=>`<button type="button" data-boundary="${esc(pin.name)}" title="${esc(pin.note)}" class="${pin.role} ${pin.boundaryKind||''}">${esc(pin.name)}</button>`).join('')}</div>${company.length?`<p class="company-boundary-note">本券止于公司局界：${esc(company.map(pin=>pin.name).join('、'))}。所有局界统一使用蓝色菱形；本券是否到此止用以本段及站点说明为准。</p>`:''}<p style="font-size:10px;margin-top:8px">蓝色菱形：公司运营局界；粗圆圈：非局界适用边界；细圆圈：已含铁路端点。限制与通过条件见车站提示。站名始终显示；同站其他线路的范围可能不同。</p><a href="${esc(info.source)}" target="_blank" rel="noopener" style="font-size:10px">官方范围来源 ↗</a></section>`;
}
function renderCompanyStops() {
 if(!state.companyStations.length)return '';
 return `<section class="detail-section"><h4>图示 JR 运营局界</h4><div class="boundary-stations">${state.companyStations.map(p=>`<button type="button" class="junction" data-junction="${esc(p.name)}" title="${esc(p.note)}">${esc(p.name)}</button>`).join('')}</div><p style="font-size:10px">蓝色菱形表示图示线路的公司运营交接点。全国图与跨局 Pass 同样显示；它本身不表示票券边界。</p></section>`;
}
function renderAudit(p) {
 const audit=p.audit;if(!audit)return '';
 return `<section class="detail-section ${audit.status==='partial'?'restriction-box':''}"><h4>范围核对 · ${esc(audit.checked)}</h4><p>${audit.status==='partial'?'尚有未核实项目，不能将当前高亮视作完整可乘清单。':'已按官方产品与使用范围资料逐券整理。'}</p>${audit.issues.length?`<ul>${audit.issues.map(i=>`<li>${esc(i)}</li>`).join('')}</ul>`:''}<a href="assets/data/jprail/pass-audit.json" target="_blank" rel="noopener">逐券来源与核对记录 ↗</a></section>`;
}
function renderPrice(p) {
 const price=p.price;if(!price)return '';
 const rows=price.variants.map(v=>`<tr><td>${esc(typeof v.duration==='number'?v.duration+' 日':v.duration)}</td><td>${v.amountJPY===null?'无现行售价':'¥'+v.amountJPY.toLocaleString('ja-JP')}</td></tr>`).join('');
 return `<section class="price-section pass-block" aria-label="成人日元票价"><h3>价格</h3><div class="fare-label">${esc(price.label??(price.historical?'历史票价 · 普通车厢':'成人票价 · 普通车厢'))} · JPY</div><table aria-label="各有效时长票价"><tbody>${rows}</tbody></table><p>${esc(price.note)}</p><a href="${esc(price.source)}" target="_blank" rel="noopener">官方票价 ↗</a>${price.channelSource?` · <a href="${esc(price.channelSource)}" target="_blank" rel="noopener">渠道价差 ↗</a>`:''}<p>票价核查 ${esc(price.checked)} · 以购买时官方售价为准</p></section>`;
}
function renderUsage(p) {
 return `<section class="pass-block">
  <h3>使用须知</h3>
  <dl class="detail-period">
   <div><dt>购买资格</dt><dd>${esc(p.eligibility)}</dd></div>
   <div><dt>销售 / 兑换</dt><dd>${esc(p.sales)}</dd></div>
   <div><dt>使用期间</dt><dd>${esc(p.use)}</dd></div>
   <div><dt>有效时长</dt><dd>${esc(duration(p))} · ${p.continuous?'连续使用':'可非连续使用'}（日本时间）</dd></div>
  </dl>
  ${p.exceptions.length?`<div class="restriction-box"><h4>乘车限制</h4><ul>${p.exceptions.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>`:''}
  <h4>附带权益</h4><p>${esc(p.extras)}</p>
  <h4>估算有效期</h4>
  <div class="date-check">
   <label class="sr-only" for="startDate">起始日期</label><input type="date" id="startDate" value="${currentDateJST()}">
   <label class="sr-only" for="durationChoice">有效时长</label>
   <select id="durationChoice">${p.durations.map((d,i)=>`<option value="${i}">${esc(typeof d==='number'?d+' 日':d)}</option>`).join('')}</select>
  </div>
  <p class="date-result" id="dateResult"></p><small>仅计算日历有效期，购票资格和余票请向发行方确认。</small>
 </section>`;
}

// Station and geometry requests may finish after the user has edited the dates.
// Only replace controls which actually depend on those requests.
function refreshDetailStops(){
 if(!state.active||!$('passStops'))return;
 const p=state.passes.find(p=>p.id===state.active);
 $('passStops').innerHTML=renderPinnedStops(p)+renderCompanyStops();
 for(const button of $('passStops').querySelectorAll('button')){
  const pin=button.dataset.boundary
   ?state.pinnedStations.find(x=>x.name===button.dataset.boundary)
   :state.companyStations.find(x=>x.name===button.dataset.junction);
  button.disabled=!pin;
  if(pin)button.onclick=()=>{
   explorer.clearFocus();
   goToMap();
   camera.setView([pin.station[1],pin.station[2]],13);
   explorer.pinCard(pin);
  };
 }
}
function goToMap(){
 if(matchMedia('(max-width:960px)').matches)document.querySelector('.map-frame').scrollIntoView({block:'start'});
}
function renderDetail() {
 const p=state.passes.find(p=>p.id===state.active);
 const line=explorer?.activeGroup();
 const panel=$('detailPanel'),visible=Boolean(p||line),changed=panel.hidden===visible;
 panel.setAttribute('aria-label',line?'所选线路简介':'所选 Pass 详情');
 panel.hidden=!visible;panel.classList.toggle('has-selection',visible);
 panel.closest('.workspace').classList.toggle('has-detail',visible);
 if(changed)map.invalidateSize({pan:true,animate:false});
 if(line){
  renderLine({line,esc,linePopup,railColorInfo,exit:()=>explorer.clearFocus()});
  bindExpand(panel);return;
 }
 if(!p){$('passDetail').replaceChildren();return;}
 panel.classList.remove('expanded');panel.scrollTop=0;
 const scopeLink=p.scopeSource?`<p class="detail-sources"><a href="${esc(p.scopeSource)}" target="_blank" rel="noopener">官方适用范围图 ↗</a></p>`:'';
 $('passDetail').innerHTML=`
  <div class="detail-top"><span class="eyebrow">${esc(p.issuer)}</span>
   <button class="expand-sheet" id="expandDetail" aria-expanded="false">展开详情</button>
   <button id="closeDetail" type="button" aria-label="关闭票券并显示全部线路">×</button>
  </div>
  <h2>${esc(p.name)}</h2><p class="detail-en">${esc(p.en)}</p>
  ${p.status==='ended'?'<p class="ended-note">此产品已停售或当季已结束，请勿将历史资料当作当前可购票券。</p>':''}
  ${renderPrice(p)}
  ${renderUsage(p)}
  <section class="pass-block"><h3>适用列车</h3><p>${esc(p.trains)}</p></section>
  <section class="pass-block">
   <h3>适用范围</h3>
   <p>${esc(p.scope)}</p>${p.note?`<p>${esc(p.note)}</p>`:''}
   <span class="precision-tag">范围示意 · 请核对官方区间和限制</span>
   <div class="route-count">票券范围 ${state.passCoverage.length} 个运营商 / 线路组
    <div><button class="detail-fit" type="button" id="fitPass">在地图查看</button>
    <button class="detail-fit" type="button" id="passRoutes">查看适用线路</button>
    <button class="detail-fit" type="button" id="removePass">移除</button></div>
   </div>
   <div id="passStops"></div>
   ${renderAudit(p)}${scopeLink}
  </section>
  <a class="official-link" href="${esc(p.source)}" target="_blank" rel="noopener">官方产品 ↗</a>
  <p class="detail-sources">来源核查：${esc(p.checked)}</p>`;
 refreshDetailStops();
 $('passRoutes').onclick=()=>{
  if($('filterToggle').getAttribute('aria-expanded')==='false')$('filterToggle').click();
  const menu=$('railResults').parentElement;
  menu.open=true;menu.scrollIntoView({block:'center'});$('routeQuery').focus();
 };
 bindExpand(panel);
 $('closeDetail').onclick=showAllLines;
 $('fitPass').onclick=()=>{explorer.clearFocus();goToMap();fitPass(p.id);};
 $('removePass').onclick=showAllLines;
 $('startDate').onchange=()=>renderDate(p);$('durationChoice').onchange=()=>renderDate(p);renderDate(p);
}
function bindExpand(panel){
 $('expandDetail').onclick=()=>{
  const expanded=panel.classList.toggle('expanded');
  $('expandDetail').setAttribute('aria-expanded',expanded);
  $('expandDetail').textContent=expanded?'收起详情':'展开详情';
  panel.scrollIntoView({block:'start'});
 };
}
function renderDate(p) {
 const start=$('startDate').value,d=p.durations[Number($('durationChoice').value)];if(!start){$('dateResult').textContent='请选择起始日期';return;}
 if(p.status==='ended'){$('dateResult').textContent='历史票券：不推定现在仍可使用，请核对已购票面。';return;}
 if(typeof d!=='number'){
  const hours=d.match(/(\d+)\s*小时/)?.[1];
  $('dateResult').textContent=hours?`按本券启用规则开始计时，连续 ${hours} 小时；以实际票面为准。`:'当日有效；京阪按 03:00 起的交通日规则使用。';return;
 }
 if(!p.continuous){$('dateResult').textContent=`有效期内任选 ${d} 日；终止日期须核对票面。`;return;}
 const date=new Date(start+'T12:00:00Z');date.setUTCDate(date.getUTCDate()+d-1);const end=date.toISOString().slice(0,10);
 $('dateResult').textContent=`${start} — ${end}（日本时间）${p.use.includes('03:00')?'；结束时刻按次日 02:59 计算':''}`;
 if(p.activationEnd&&start>p.activationEnd)$('dateResult').textContent+='，超出已记录启用截止日。';
 if(p.useEnd&&end>p.useEnd)$('dateResult').textContent+='，超出已记录使用截止日。';
 if(p.seasons&&!p.seasons.some(s=>start>=s.start&&end<=s.end))$('dateResult').textContent+='，不在已公布季节的使用期内。';
}
async function json(path) {const r=await fetch(path,{cache:'no-cache'});if(!r.ok)throw new Error(`${r.status}`);return r.json();}
async function start() {
 if(!window.L){$('mapState').textContent='地图组件加载失败，请刷新页面。';return;}
 const controls=document.querySelectorAll('.rail-filter-bar,.catalog,#resetView,.map-layer-controls');
 for(const el of controls)el.inert=true;
 setupMap();
 ['passSearch','regionFilter','operatorFilter','showEnded'].forEach(id=>$(id).addEventListener(id==='passSearch'?'input':'change',renderList));
 $('passList').addEventListener('click',e=>{const card=e.target.closest('[data-pass]');if(card)showPass(card.dataset.pass);});
 $('selectedPasses').addEventListener('click',e=>{
  const c=e.target.closest('[data-focus]');if(!c)return;
  $('detailPanel').scrollTop=0;
  if(matchMedia('(max-width:960px)').matches)$('detailPanel').scrollIntoView({block:'start'});
 });
 $('clearSelection').onclick=showAllLines;
 $('aboutBtn').onclick=()=>$('aboutDialog').showModal();$('closeAbout').onclick=()=>$('aboutDialog').close();
 try {
 const [catalog,network,land,ranges,palette,companies,filterData,subwayLines,subwayPasses,subwayRanges]=await Promise.all([
  json('assets/data/jprail/passes.json'),json('assets/data/jprail/network.geojson'),json('assets/data/jprail/japan.geojson'),
  json('assets/data/jprail/pass-ranges.json'),json('assets/data/jprail/operator-colors.json'),json('assets/data/jprail/company-boundaries.json'),
  json('assets/data/jprail/line-filters.json'),json('assets/data/jprail/subway-lines.json'),
  json('assets/data/jprail/subway-passes.json'),json('assets/data/jprail/subway-pass-ranges.json'),
 ]);
 state.companyBoundaries=companies.boundaries;
  state.palette=palette;railColors=createRailColors(palette);
  subways=createSubways(subwayLines);
  routeFilters=createRouteFilters(filterData,railColors,metros,subways);
  operatorPicker=createOperatorPicker($('railOperator'),$('railOperatorPicker'),railColors,network,subways,changeRouteFilters);
  for(const pass of catalog.passes)if(ranges[pass.id]){pass.routeFeatures=pass.overviewRouteFeatures=ranges[pass.id].features;pass.routeStationKeys=pass.overviewRouteStationKeys=new Set(ranges[pass.id].stationKeys);pass.routeOverridesOnly=Boolean(ranges[pass.id].partial);pass.routeFeatureKeys=new Set(pass.routeFeatures.map(f=>f.properties.operator+'|'+f.properties.name));}
  for(const pass of catalog.passes)if(pass.subwaySystemIds){
   pass.subwayCities=subways.citiesFor(pass.subwaySystemIds);
   pass.selectors.push(...subways.selectorsFor(pass.subwaySystemIds));
  }
  const cityPasses=subways.products(subwayPasses);
  // These short sections use the same source geometry and endpoints at both zoom levels.
  for(const pass of cityPasses){
   const range=subwayRanges[pass.id];
   if(!range)continue;
   pass.routeFeatures=pass.overviewRouteFeatures=pass.detailRouteFeatures=range.features;
   pass.routeStationKeys=pass.overviewRouteStationKeys=pass.detailRouteStationKeys=new Set(range.stationKeys);
   pass.routeOverridesOnly=true;
   pass.routeFeatureKeys=new Set(range.features.map(({properties:p})=>p.operator+'|'+p.name));
  }
  state.passes=[...catalog.passes,...cityPasses];
  matchesPassOperator=createPassOperatorFilter($('operatorFilter'),state.passes,railColors,subways);
  state.network=state.overviewNetwork=network;$('coverageNote').textContent=catalog.coverageNote;
  L.geoJSON(land,{pane:'railLand',interactive:false,style:{color:'#b9c9b5',weight:1,fillColor:'#f7f5e9',fillOpacity:1}}).addTo(map);
  for(const [value,label] of Object.entries(ROUTE_GRADES))$('railGrade').append(new Option(label,value));
  for(const family of filterData.families)$('railLine').append(new Option(family.label,family.id));
  for(const metro of filterData.metros)$('railMetro').append(new Option(metro.label,metro.id));
  $('catalogCount').textContent=`${state.passes.filter(p=>p.status==='current').length} 种现行`;
  $('dataDate').textContent=`铁路核对 ${catalog.checked} · 地铁 ${subwayPasses.checked}`;
  const regions=['全国','北海道','东北','关东','甲信越','东海','北陆','关西','中国','四国','九州'];
  for(const region of regions){const option=document.createElement('option');option.value=region;option.textContent=region;$('regionFilter').append(option);}
  const params=new URLSearchParams(location.search);
  explorer=createExplorer({map,camera,state,subways,railColors,routeFilters,railColorInfo,featureBounds,renderDetail,canSelect,esc,changeRouteFilters,operatorPicker,updateTools,goToMap,redraw:()=>{renderColorLegend(explorer.focused(state.displayed));renderRoutes(true);refreshStationPool();}});
  if(routeFilters.metros.has(params.get('metro'))){
   try{await loadMetros();}catch{params.delete('metro');toast('都市圈读取失败，请重新选择。');}
  }
  $('showSubway').checked=params.get('subway')!=='off';
  if([...$('railGrade').options].some(x=>x.value===params.get('grade')))$('railGrade').value=params.get('grade');
  operatorPicker.restore(params.getAll('operator'),params.getAll('excludeOperator'));
  if($('railGrade').value==='main'&&routeFilters.families.has(params.get('line')))$('railLine').value=params.get('line');
  if(routeFilters.metros.has(params.get('metro')))$('railMetro').value=params.get('metro');
  renderList();
  const id=params.get('pass')||(params.get('passes')||'').split(',')[0];
  if(!routeFilters.active(readRouteFilters())&&state.passes.some(p=>p.id===id))showPass(id,false);else renderSelection();
  refreshDetailStops();updateURL();
  const restored=restoreTools(params,camera);
  if(restored)homeView=false;
  else if(state.selected||routeFilters.active(readRouteFilters())){homeView=false;fitDisplayed();}
  explorer.restore(params,restored);updateDetailLevel();
  tools.startHistory();
  for(const el of controls)el.inert=false;
  window.JPRail={state,map,camera,streets,windowFeature,coverageFeatures,gradeOf,railStyle,contextStyle,railColorInfo,railColors,routeFilters,matchesRailFilters,subways};

 } catch(e) {for(const el of controls)el.inert=false;$('passList').innerHTML='<p class="no-results">数据加载失败，请刷新页面或检查本地文件是否完整。</p>';$('resultCount').textContent='目录读取失败';$('mapState').textContent='铁路数据加载失败；在线设施图仍可浏览';console.error('JPRail data load:',e);}
 if(!explorer)return;
 try{state.stations=await json('assets/data/jprail/stations.json');explorer.indexStations();
  refreshStationPool();
  refreshDetailStops();
 }catch(error){state.stationError=true;$('stationSearch').placeholder='车站数据暂不可用';refreshLineStops(state,explorer);console.warn(error);}
}

start();
