const $=id=>document.getElementById(id);
const mobile=matchMedia('(max-width:960px)');
export function setupTools({map,camera,streets,home,fit,closeCard,refresh,redraw,toast}){
 const workspace=document.querySelector('.workspace'),catalog=document.querySelector('.catalog');
 const snapshot=()=>({center:map.getCenter(),zoom:map.getZoom()});
 let current=snapshot(),restoring=false,started=false;
 const stack=[];
 function remember(){
  const next=snapshot();
  if(started&&!restoring&&(current.zoom!==next.zoom||map.project(current.center).distanceTo(map.project(next.center))>2)){
   stack.push(current);if(stack.length>24)stack.shift();
  }
  current=next;$('previousView').disabled=!stack.length;
 }
 map.on('moveend',remember);
 $('previousView').onclick=()=>{
  const last=stack.pop();if(!last)return;
  restoring=true;
  try{camera.setView(last.center,last.zoom);remember();}finally{restoring=false;}
 };
 $('homeView').onclick=()=>{map.closePopup();home();};$('fitView').onclick=fit;
 L.control.scale({imperial:false,maxWidth:85}).addTo(map);
 function resize(change){
  restoring=true;
  try{
   const before=snapshot();change();map.invalidateSize({pan:true,animate:false});
   camera.setView(before.center,before.zoom,undefined,{reset:true});redraw();
  }finally{restoring=false;}
 }
 const expandCatalog=$('expandCatalog');
 expandCatalog.onclick=()=>{
  const expanded=catalog.classList.toggle('expanded');
  expandCatalog.textContent=expanded?'收起目录':'展开目录';
  expandCatalog.setAttribute('aria-expanded',expanded);
 };
 $('catalogToggle').onclick=()=>{
  if(mobile.matches){
   workspace.classList.remove('no-catalog');
   catalog.scrollIntoView({block:'start'});$('passSearch').focus({preventScroll:true});return;
  }
  resize(()=>$('catalogToggle').setAttribute('aria-expanded',!workspace.classList.toggle('no-catalog')));
 };
 function toggleFilters(open){
  $('filterToggle').setAttribute('aria-expanded',open);
  workspace.classList.toggle('filters-closed',!open);
 }
 $('filterToggle').onclick=()=>resize(()=>toggleFilters(workspace.classList.contains('filters-closed')));
 mobile.addEventListener('change',()=>{workspace.classList.remove('no-catalog');$('catalogToggle').setAttribute('aria-expanded','true');toggleFilters(true);});
 $('fullMap').onclick=()=>resize(()=>{
  const full=document.body.classList.toggle('atlas-full');
  $('fullMap').setAttribute('aria-pressed',full);$('fullMap').textContent=full?'退出':'全屏';
 });
 const layers=open=>{
  if(open){closeCard();legend.open=false;}
  $('layerPanel').hidden=!open;$('layerToggle').setAttribute('aria-expanded',open);redraw();
 };
 $('layerToggle').onclick=()=>layers($('layerPanel').hidden);
 $('baseMode').onchange=e=>streets.setMode(e.target.value);
 $('contextMode').onchange=()=>{refresh();redraw();};
 $('densityMode').onchange=redraw;$('showLineNames').onchange=redraw;
 for(const [name,lat,lon] of [['东京',35.68,139.76],['大阪',34.69,135.5],['京都',34.99,135.76],['名古屋',35.17,136.88],['札幌',43.068,141.35],['福冈',33.59,130.42]]){
  const button=document.createElement('button');button.textContent=name;
  button.onclick=()=>{layers(false);camera.setView([lat,lon],11);};$('quickCities').append(button);
 }
 $('shareView').onclick=async()=>{
  const url=new URL(location.href),{center,zoom}=snapshot();
  url.searchParams.set('view',[center.lat.toFixed(6),center.lng.toFixed(6),zoom.toFixed(3)].join(','));
  for(const key of ['baseMode','contextMode','densityMode'])url.searchParams.set(key,$(key).value);
  url.searchParams.set('names',Number($('showLineNames').checked));
  if($('infrastructure').checked)url.searchParams.set('facilities','1');
  const focus=$('lineFocus');
  if(focus){url.searchParams.set('focus',focus.dataset.group);url.searchParams.set('only',Number(focus.dataset.only==='true'));}
  try{await navigator.clipboard.writeText(url.href);toast('已复制地图链接');}
  catch{prompt('复制当前地图链接',url.href);}
 };
 const results=$('railResults').parentElement,legend=document.querySelector('.rail-legend');
 legend.addEventListener('toggle',()=>{
  if(legend.open){closeCard();layers(false);}
 });
 document.addEventListener('pointerdown',e=>{
  if(!e.target.closest('#mapInfo')&&!$('mapInfo').hidden)closeCard();
  if(!e.target.closest('#layerPanel,#layerToggle')&&!$('layerPanel').hidden)layers(false);
  if(!results.contains(e.target))results.open=false;
  if(!legend.contains(e.target))legend.open=false;
 });
 document.addEventListener('keydown',e=>{
  if(e.key!=='Escape'||$('aboutDialog').open||!$('mapInfo').hidden||e.defaultPrevented)return;
  if(!$('layerPanel').hidden){layers(false);$('layerToggle').focus();}
  else if(results.open||legend.open)results.open=legend.open=false;
  else if(document.body.classList.contains('atlas-full'))$('fullMap').click();
 });
 return {startHistory(){
  current=snapshot();stack.length=0;$('previousView').disabled=true;started=true;
 }};
}
export function restoreTools(params,camera){
 for(const key of ['baseMode','densityMode','contextMode']){
  const el=$(key),value=params.get(key);
  if(value!==el.value&&[...el.options].some(o=>o.value===value)){el.value=value;el.dispatchEvent(new Event('change'));}
 }
 if(params.get('facilities')==='1'&&!$('infrastructure').disabled)$('infrastructure').click();
 $('showLineNames').checked=params.get('names')!=='0';
 const [lat,lon,z]=(params.get('view')||'').split(',').map(Number);
 if(lat>=22&&lat<=49&&lon>=119&&lon<=156.3&&z>=4&&z<=18){
  camera.setView([lat,lon],z);
  return true;
 }
 return false;
}
