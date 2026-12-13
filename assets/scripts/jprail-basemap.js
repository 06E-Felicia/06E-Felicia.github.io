// Keep one WebGL surface for both online styles. Switching to the local
// outline cancels all outstanding work, including the bridge's resize work.
export function createStreetMap(map,onStatus) {
 const statusEl=document.getElementById('basemapStatus'),retry=document.getElementById('retryBasemap');
 const picker=document.getElementById('baseMode');
 const requested=new URLSearchParams(location.search).get('baseMode');
 if([...picker.options].some(o=>o.value===requested))picker.value=requested;
 let mode=picker.value,layer,gl,timeout,attempt=0,tiles=0,status,request,styles;
 const caption=()=>mode==='light'?'轻简底图':mode==='street'?'街道底图':'纯铁路图';
 function report(next,message){
  if(status===next&&message===statusEl.textContent)return;
  status=next;statusEl.textContent=message;retry.hidden=next!=='error';
  onStatus({status,tiles,message});
 }
 function dispose(){
  attempt++;clearTimeout(timeout);request?.abort();
  if(layer&&map.hasLayer(layer))map.removeLayer(layer);
  gl=layer=null;tiles=0;
 }
 function makeStyles(street){
  const light=structuredClone(street);
  for(const item of light.layers){
   const paint=item.paint??={};
   if(item.id==='background')paint['background-color']='#fcfaf4';
   if(item.id==='water')paint['fill-color']='#d6e9ed';
   if(item.type==='line')paint['line-opacity']=['interpolate',['linear'],['zoom'],6,0.12,13,0.4,16,0.65];
   if(item.type==='fill'&&item.id!=='water')paint['fill-opacity']=0.28;
   if(item.type==='symbol'){
    if(!/^label_(city|city_capital|state)$/.test(item.id))item.layout={...item.layout,visibility:'none'};
    paint['text-color']='#687f86';paint['text-opacity']=0.66;
   }
  }
  return {street,light};
 }
 function applyStyle(){
  if(!layer?.styleReady)return;
  if(layer.styleMode===mode)return;
  const previous=styles[layer.styleMode].layers;
  for(const [i,item] of styles[mode].layers.entries()){
   for(const field of ['paint','layout']){
    const before=previous[i][field]||{},after=item[field]||{};
    for(const key of new Set([...Object.keys(before),...Object.keys(after)])){
     if(JSON.stringify(before[key])===JSON.stringify(after[key]))continue;
     if(field==='paint')gl.setPaintProperty(item.id,key,after[key]??null);
     else gl.setLayoutProperty(item.id,key,after[key]??null);
    }
   }
  }
  layer.styleMode=mode;
 }
 async function load(){
  dispose();
  if(mode==='rail'){report('ready',caption());return;}
  const token=attempt;
  report('loading','正在加载底图…');
  try{
   if(!window.maplibregl||!window.L.MaplibreGL||maplibregl.supported?.()===false)throw new Error('无法使用 WebGL，已显示本地轮廓');
   request=new AbortController();
   timeout=setTimeout(()=>{
    if(token!==attempt||status==='ready')return;
    report('error','底图响应较慢，线路仍可浏览');
   },12000);
   if(!styles){
    const response=await fetch('assets/data/jprail/streets-style.json',{signal:request.signal});
    if(!response.ok)throw new Error('底图样式读取失败');
    const style=await response.json();
    if(token!==attempt)return;
    styles=makeStyles(style);
   }
   // The upstream bridge schedules a second camera jump after every resize,
   // even after removal. Size and place the surface in the same layout pass.
   const Bridge=L.MaplibreGL.extend({
    // jumpTo updates GL's camera before its pixels reach the canvas. Keep
    // the *last rendered* image in Leaflet coordinates until the next paint.
    onAdd(m){
     L.MaplibreGL.prototype.onAdd.call(this,m);
     this._glMap.getCanvas().style.transformOrigin='0 0';
     this._painted=()=>{
      const g=this._glMap;if(!g||!this._map)return;
      const center=g.getCenter();
      this._frame={center:L.latLng(center.lat,center.lng),zoom:g.getZoom()+1};
      this._align();
     };
     this._glMap.on('render',this._painted);
     m.on('zoom move resize',this._align,this);
     this._painted();
    },
    onRemove(m){
     m.off('zoom move resize',this._align,this);
     this._glMap?.off('render',this._painted);
     this._frame=null;
     L.MaplibreGL.prototype.onRemove.call(this,m);
    },
    _align(){
     const m=this._map,f=this._frame;
     if(!f||!m||m._animatingZoom)return;
     const scale=m.getZoomScale(m.getZoom(),f.zoom);
     const origin=m.project(f.center).subtract(m.getPixelOrigin()).subtract(L.DomUtil.getPosition(this._container));
     const half=this.getSize().multiplyBy(scale/2);
     L.DomUtil.setTransform(this._glMap.getCanvas(),origin.subtract(half),scale);
    },
    _update(){
     L.MaplibreGL.prototype._update.call(this);
     this._align();
    },
    _resize(){
     if(!this._map||!this._glMap)return;
     this._resizeContainer();
     this._glMap.resize();
     this._update();
    },
    _transitionEnd(){
     if(this._map&&this._glMap)this._zoomEnd();
    }
   });
   maplibregl.setWorkerCount(1);
   layer=new Bridge({style:structuredClone(styles[mode]),pane:'railBase',padding:.15,updateInterval:32,trackResize:false,
    interactive:false,renderWorldCopies:true,fadeDuration:0,localIdeographFontFamily:'Hiragino Kaku Gothic ProN, PingFang SC, sans-serif',attributionControl:false});
   layer.styleMode=mode;
   layer.addTo(map);
   gl=layer.getMaplibreMap();
   const container=layer.getContainer();
   container.classList.add('street-surface');
   const ready=()=>{
    if(token!==attempt||status==='ready'||!tiles)return;
    // Wait for a painted viewport rather than exposing a mostly blank map
    // when the first off-screen tile arrives.
    if(!gl.queryRenderedFeatures({layers:['water','landuse_residential','highway_minor','highway_major_inner']}).length)return;
    clearTimeout(timeout);
    container.classList.add('painted');
    report('ready',caption());
   };
   gl.on('style.load',()=>{
    if(token!==attempt)return;
    layer.styleReady=true;applyStyle();
   });
   gl.on('sourcedata',event=>{
    if(token===attempt&&event.sourceId==='openmaptiles'&&event.sourceDataType==='content')tiles++;
   });
   gl.on('render',()=>{
    if(token===attempt&&status!=='ready'&&(gl.areTilesLoaded()||status==='error'))ready();
   });
   gl.on('idle',ready);
   gl.on('error',()=>{
    if(token===attempt&&!tiles&&status==='loading')report('error','街道底图连接失败，线路仍可浏览');
   });
  }catch(error){
   if(token!==attempt)return;
   dispose();report('error',error.message||'街道底图载入失败');
  }
 }
 function setMode(next){
  if(mode===next)return;
  mode=next;
  if(next==='rail'||!gl){load();return;}
  applyStyle();
  if(status==='ready')report('ready',caption());
 }
 retry.addEventListener('click',load);
 map.once('unload',dispose);
 map.attributionControl.addAttribution('<a href="https://openfreemap.org/">OpenFreeMap</a> · <a href="https://openmaptiles.org/">OpenMapTiles</a> · © <a href="https://www.openstreetmap.org/copyright">OSM</a>');
 load();return {setMode,retry:load,getMap:()=>gl,getStatus:()=>({status,tiles})};
}
