// City gateways and major interchanges, for overview labels (not a ridership ranking).
const HUBS=new Map('東京 大阪 札幌 博多 名古屋 仙台 広島 新潟 金沢 高松 鹿児島中央 函館 釧路 旭川 新青森 青森 盛岡 秋田 山形 福島 郡山 長野 高崎 大宮 宇都宮 水戸 上野 新宿 品川 横浜 小田原 静岡 浜松 豊橋 岐阜 富山 福井 米原 京都 新大阪 神戸 三ノ宮 姫路 岡山 倉敷 福山 新山口 鳥取 松江 松山 徳島 高知 小倉 長崎 佐世保 佐賀 熊本 大分 宮崎 渋谷 池袋 新橋 千葉 西船橋 船橋 柏 川崎 大船 八王子 立川 甲府 大垣 敦賀 津 大津 奈良 和歌山 久留米'.split(' ').map((name,rank)=>[name,rank]));
// Qualify homonyms against the intended city, using the existing N02 station
// coordinates. Osaka's Fukushima and Kyoto's Ogura are not these regional hubs.
const HUB_CENTRES={'高松':[34.35056,134.04533],'福島':[37.75432,140.45993],'郡山':[37.39814,140.38887],'大宮':[35.90644,139.62437],'福井':[36.06219,136.22338],'神戸':[34.67922,135.17822],'松山':[33.83988,132.75099],'小倉':[33.88693,130.8833],'長崎':[32.75242,129.86869]};
export function isMajorStation(s) {
 const centre=HUB_CENTRES[s[0]];
 return HUBS.has(s[0])&&(!centre||(Math.abs(s[1]-centre[0])<.02&&Math.abs(s[2]-centre[1])<.02));
}
const outerPin=pin=>pin&&['boundary','terminus'].includes(pin.role);
export const isCompanyPin=pin=>Boolean(pin&&(pin.boundaryKind==='company'||pin.companyJunction||pin.role==='company'));
const pinColor=pin=>isCompanyPin(pin)?'#116979':pin.role==='restriction'?'#986321':pin.role==='terminus'?'#405859':'#126958';
const compare=new Intl.Collator('ja').compare;
const cells=box=>{const out=[];for(let x=Math.floor(box[0]/64);x<=Math.floor(box[2]/64);x++)for(let y=Math.floor(box[1]/64);y<=Math.floor(box[3]/64);y++)out.push(x+','+y);return out;};
function crossesBox([ax,ay,bx,by],box) {
 let start=0,end=1;
 for(const [p,q] of [[ax-bx,ax-box[0]],[bx-ax,box[2]-ax],[ay-by,ay-box[1]],[by-ay,box[3]-ay]]) {
  if(!p){if(q<0)return false;continue;}
  const t=q/p;if(p<0)start=Math.max(start,t);else end=Math.min(end,t);if(start>end)return false;
 }
 return true;
}
// Keep label halos and framed key-station names off railway strokes. Testing
// actual segments also avoids treating a large line bounding box as occupied.
// Reuse the exact clipped screen paths already projected by Leaflet.
function railCollisionIndex(map,layers) {
 const grid=new Map(),size=map.getSize(),delta=map.layerPointToContainerPoint(L.point(0,0));
 for(const layer of layers) {
  for(const part of layer._parts||[]) {
   const points=part.map(p=>p.add(delta));
   for(let i=1;i<points.length;i++) {
    const p=points[i-1],q=points[i];if(Math.max(p.x,q.x)<-8||Math.min(p.x,q.x)>size.x+8||Math.max(p.y,q.y)<-8||Math.min(p.y,q.y)>size.y+8)continue;
    const segment=[p.x,p.y,q.x,q.y],box=[Math.max(-8,Math.min(p.x,q.x)),Math.max(-8,Math.min(p.y,q.y)),Math.min(size.x+8,Math.max(p.x,q.x)),Math.min(size.y+8,Math.max(p.y,q.y))];
    for(const key of cells(box)){if(!grid.has(key))grid.set(key,[]);grid.get(key).push(segment);}
   }
  }
 }
 return box=>{const padded=[box[0]-2,box[1]-2,box[2]+2,box[3]+2];return cells(padded).some(key=>(grid.get(key)||[]).some(segment=>crossesBox(segment,padded)));};
}
export function createStationLabels(map,getStations,onRender,getPins=()=>[],getLayers=()=>[],colorInfo) {
 const Labels=L.Layer.extend({
  onAdd(m) {
   this.canvas=L.DomUtil.create('canvas','station-label-canvas leaflet-zoom-animated',m.getPane('railStations'));
   this.canvas.setAttribute('aria-label','车站名称；概览双圈表示主要站，蓝色菱形统一表示公司局界，近距离恢复普通站点并逐步显示小站名，适用边界与重要限制站名始终显示');
   this.widths=new Map();this.sortBuilds=0;
   m.on('moveend zoomend resize',this.schedule,this);m.on('zoomanim',this.animate,this);m.on('zoom',this.followZoom,this);this.schedule();
  },
  onRemove(m) {m.off('moveend zoomend resize',this.schedule,this);m.off('zoomanim',this.animate,this);m.off('zoom',this.followZoom,this);cancelAnimationFrame(this.frame);this.canvas.remove();},
  schedule() {cancelAnimationFrame(this.frame);this.frame=requestAnimationFrame(()=>this.draw());},
  followZoom() {this.animate({center:map.getCenter(),zoom:map.getZoom()});},
  animate(event) {
   if(!this.anchor)return;
   const offset=map.project(this.anchor,event.zoom).subtract(map.project(event.center,event.zoom)).add(map.getSize().divideBy(2)).add(map.containerPointToLayerPoint([0,0]));
   L.DomUtil.setTransform(this.canvas,offset,map.getZoomScale(event.zoom,this.drawZoom));
  },
  draw() {
   const started=performance.now(),pool=getStations(),pins=getPins();
   const density=document.getElementById('densityMode').value;
   const hubsOnly=map.getZoom()<(density==='sparse'?12:density==='dense'?6:7)||density==='off';
   if(pool!==this.pool||pins!==this.pins||hubsOnly!==this.hubsOnly) {
    this.hubsOnly=hubsOnly;
    this.pool=pool;this.pins=pins;this.sortBuilds++;
    const pinned=new Map(pins.map(p=>[p.station[0],p.station]));
    const available=pool.filter(s=>{
     if(hubsOnly&&!isMajorStation(s)&&!s.metroEnd)return false;
     const t=pinned.get(s[0]);return !t||Math.hypot(s[1]-t[1],(s[2]-t[2])*.82)>=.0055;
    });
    this.items=[...pins.map(pin=>({s:pin.station,pin,hub:true,major:isMajorStation(pin.station)})),...available.map(s=>({s,hub:isMajorStation(s)||Boolean(s.metroEnd),major:isMajorStation(s),pin:null}))]
     .sort((a,b)=>Number(isCompanyPin(b.pin))-Number(isCompanyPin(a.pin))||({boundary:3,restriction:2,terminus:1}[b.pin?.role]||0)-({boundary:3,restriction:2,terminus:1}[a.pin?.role]||0)||Number(Boolean(b.pin))-Number(Boolean(a.pin))||Number(b.hub)-Number(a.hub)||(HUBS.get(a.s[0])??999)-(HUBS.get(b.s[0])??999)||compare(a.s[0],b.s[0]));
   }
   const size=map.getSize(),ratio=Math.min(devicePixelRatio||1,2),z=map.getZoom(),all=z>=(density==="dense"?14:16)&&density!=="sparse"&&density!=="off",emphasizeHubs=z<12,bounds=map.getBounds();
   const canvas=this.canvas;canvas.width=size.x*ratio;canvas.height=size.y*ratio;canvas.style.width=size.x+'px';canvas.style.height=size.y+'px';
   L.DomUtil.setPosition(canvas,map.containerPointToLayerPoint([0,0]));
   this.anchor=map.containerPointToLatLng([0,0]);this.drawZoom=z;
   const ctx=canvas.getContext('2d');ctx.scale(ratio,ratio);ctx.textBaseline='middle';ctx.lineJoin='round';
   const anchors=new Map(),anchorGap=z<9?28:z<12?22:12;
   const nearAnchor=p=>{const x=Math.floor(p.x/anchorGap),y=Math.floor(p.y/anchorGap);for(let i=x-1;i<=x+1;i++)for(let j=y-1;j<=y+1;j++)if((anchors.get(i+','+j)||[]).some(q=>Math.hypot(p.x-q.x,p.y-q.y)<anchorGap))return true;return false;};
   const occupied=new Map(),names=[],texts=[],pinnedNames=[],boundaryNames=[],companyNames=[],pinnedBoxes=[],targets=[],dots=new Map(),layers=getLayers(),crossesRail=railCollisionIndex(map,layers);
   // One symbol per visible station complex, even when several platforms or
   // companies share its name. These come only from the currently allowed
   // station pool; selecting a pass never introduces out-of-range hubs.
   const diamonds=new Map(pins.filter(isCompanyPin).map(p=>[p.name,map.latLngToContainerPoint([p.station[1],p.station[2]])]));
   const majorStations=new Map(),majorSymbols=[],majorLabelNames=[];
   for(const item of this.items)if(emphasizeHubs&&item.major&&!outerPin(item.pin)&&!isCompanyPin(item.pin)&&!majorStations.has(item.s[0])&&bounds.contains([item.s[1],item.s[2]])) {
    const p=map.latLngToContainerPoint([item.s[1],item.s[2]]);
    if(diamonds.has(item.s[0])||[...diamonds.values()].some(d=>d.distanceTo(p)<16))continue;
    if(z<8&&majorSymbols.some(m=>Math.hypot(m.x-p.x,m.y-p.y)<(z<7?28:16)))continue;
    majorStations.set(item.s[0],item);
    majorSymbols.push({name:item.s[0],x:p.x,y:p.y,radius:5.4});
   }
   const pinSymbols=pins.filter(pin=>outerPin(pin)||isCompanyPin(pin)).filter(pin=>bounds.contains([pin.station[1],pin.station[2]])).map(pin=>{
    const p=map.latLngToContainerPoint([pin.station[1],pin.station[2]]);
    return {name:pin.name,x:p.x,y:p.y,role:pin.role,junction:pin.companyJunction,diamond:isCompanyPin(pin),major:majorSymbols.some(m=>m.name===pin.name),company:pin.boundaryKind==='company',color:pinColor(pin),radius:pin.role==='boundary'?6.5:4.5};
   });
   const symbolBoxes=[...majorSymbols,...pinSymbols].map(p=>{const r=p.diamond?10:p.radius+2;return [p.x-r,p.y-r,p.x+r,p.y+r];});
   const mapRect=map.getContainer().getBoundingClientRect();
   const uiBoxes=[...map.getContainer().closest('.map-frame').querySelectorAll('.leaflet-control,.map-layer-controls,.map-actions,#layerPanel,#lineFocus,.rail-legend')]
    .filter(el=>el.getClientRects().length).map(el=>{const b=el.getBoundingClientRect();return [b.left-mapRect.left-4,b.top-mapRect.top-4,b.right-mapRect.left+4,b.bottom-mapRect.top+4];});
   const intersects=(a,b)=>a[0]<b[2]&&a[2]>b[0]&&a[1]<b[3]&&a[3]>b[1];
   const protectedOverlap=box=>uiBoxes.some(b=>intersects(box,b))||pinnedBoxes.some(p=>intersects(box,p.box))||symbolBoxes.some(b=>intersects(box,b));
   for(const box of [...uiBoxes,...symbolBoxes])for(const key of cells(box)){if(!occupied.has(key))occupied.set(key,[]);occupied.get(key).push(box);}
   const overlap=box=>cells(box).some(k=>(occupied.get(k)||[]).some(b=>box[0]<b[2]&&box[2]>b[0]&&box[1]<b[3]&&box[3]>b[1]));
   for(const item of this.items) {
    const {s,hub,pin,major}=item,largeSymbol=emphasizeHubs&&major&&!outerPin(pin)&&!isCompanyPin(pin);
    if(largeSymbol&&!pin&&majorStations.get(s[0])!==item)continue;
    if(!pin&&density==='off')continue;
    if(s[1]<bounds.getSouth()||s[1]>bounds.getNorth()||s[2]<bounds.getWest()||s[2]>bounds.getEast())continue;
    const point=map.latLngToContainerPoint([s[1],s[2]]),same=dots.get(s[0])||[];
    if(!pin&&same.some(t=>Math.hypot(t[1]-s[1],(t[2]-s[2])*.82)<.0055))continue;
    if(!pin&&!hub&&!all&&nearAnchor(point))continue;
    const text=s[0],font=pin?.role==='boundary'?13:hub?12:11,weight=pin?.role==='boundary'?750:largeSymbol?700:pin?.role==='terminus'?650:hub?600:400;
    ctx.font=`${weight} ${font}px -apple-system, "PingFang SC", sans-serif`;
    const widthKey=weight+'|'+font+'|'+text;if(!this.widths.has(widthKey))this.widths.set(widthKey,ctx.measureText(text).width);
    const w=this.widths.get(widthKey),space=pin?3:z<9?14:z<12?8:3,gap=isCompanyPin(pin)?14:outerPin(pin)?12:largeSymbol?10:6;
    let x=point.x+6,y=point.y,box,best,score=Infinity;
    const positions=[0,-16,16,-28,28,-44,44,...(pin?[-60,60,-84,84,-110,110]:[])].flatMap(d=>[[gap,d],[-w-gap-2,d],[-w/2,d||-16]]);
    const consider=(dx,dy)=>{
     const px=Math.max(3,Math.min(size.x-w-3,point.x+dx)),py=Math.max(font/2+4,Math.min(size.y-font/2-4,point.y+dy));
     const candidate=[px-space,py-font/2-space,px+w+space,py+font/2+space];
     const penalty=Number(overlap(candidate))*100+Number(crossesRail([px-3,py-font/2-3,px+w+3,py+font/2+3]))*1000+Number(protectedOverlap(candidate))*10000;
     if(penalty<score){score=penalty;best=[px,py,candidate];}return !penalty;
    };
    for(const [dx,dy] of positions)if(consider(dx,dy))break;
    // At national zoom many endpoints can occupy one small city. Search the
    // remaining viewport instead of hiding names under controls or each other.
    if(pin&&score>0){
     const grid=[];
     for(let py=font/2+7;py<size.y-font/2-7;py+=font+9)for(let px=7;px<size.x-w-7;px+=Math.max(32,w/2+8))grid.push([px-point.x,py-point.y]);
     grid.sort((a,b)=>a[0]*a[0]+a[1]*a[1]-b[0]*b[0]-b[1]*b[1]);
     for(const [dx,dy] of grid)if(consider(dx,dy))break;
    }
    [x,y,box]=best;
    if(!pin&&((!all&&overlap(box))||protectedOverlap(box)))continue;
    same.push(s);dots.set(s[0],same);targets.push({x:point.x,y:point.y,box,s});
    if(pin)pinnedBoxes.push({name:s[0],role:pin.role,box});
    for(const k of cells(box)){if(!occupied.has(k))occupied.set(k,[]);occupied.get(k).push(box);}
    const color=pin?pinColor(pin):hub?'#143b40':'#405859';
    if(pin) {
     ctx.beginPath();ctx.moveTo(point.x,point.y);ctx.lineTo(Math.max(x,Math.min(x+w,point.x)),y);ctx.strokeStyle=color;ctx.lineWidth=.8;ctx.stroke();
    }
    if(pin&&score<1000) {
     ctx.fillStyle='#fffefa';ctx.fillRect(x-2,y-font/2-3,w+4,font+6);ctx.strokeStyle=color;ctx.strokeRect(x-2,y-font/2-3,w+4,font+6);
    }
    if(!largeSymbol&&!outerPin(pin)&&!isCompanyPin(pin)){ctx.beginPath();ctx.arc(point.x,point.y,pin?3.4:hub?2.6:1.8,0,Math.PI*2);ctx.fillStyle='#fffefa';ctx.fill();ctx.lineWidth=pin?1.5:1;ctx.strokeStyle=color;ctx.stroke();}
    if(score<1000){ctx.lineWidth=3.5;ctx.strokeStyle='#fffefa';ctx.strokeText(text,x,y);}ctx.fillStyle=color;ctx.fillText(text,x,y);
    const anchorKey=Math.floor(point.x/anchorGap)+','+Math.floor(point.y/anchorGap);if(!anchors.has(anchorKey))anchors.set(anchorKey,[]);anchors.get(anchorKey).push(point);
    names.push(s[0]);texts.push(text);if(major)majorLabelNames.push(s[0]);if(pin)pinnedNames.push(s[0]);if(pin?.role==='boundary')boundaryNames.push(s[0]);if(pin?.boundaryKind==='company'||pin?.companyJunction)companyNames.push(s[0]);
   }
   const routeLabels=[];
   if(z>=10&&document.getElementById('showLineNames').checked&&!document.getElementById('infrastructure').checked){
    ctx.font='600 12px sans-serif';
    const used=new Set(),delta=map.layerPointToContainerPoint(L.point(0,0));
    for(const layer of layers){
     const info=colorInfo(layer.feature),title=info.name?info.id.split(':').pop()+' '+info.name:layer.feature.properties.name;
     if(used.has(title)||layer.options.opacity===0)continue;
     const width=ctx.measureText(title).width;
     outer:for(const part of layer._parts||[]){
      for(let i=0;i+1<part.length;i++){
       const a=part[i].add(delta);let j=i+1;
       while(j<part.length&&a.distanceTo(part[j].add(delta))<width+8)j++;
       if(j===part.length)break;
       const b=part[j].add(delta),dx=b.x-a.x,dy=b.y-a.y;
       let angle=Math.atan2(dy,dx);if(Math.abs(angle)>Math.PI/2)angle+=Math.PI;
       const x=(a.x+b.x)/2+Math.sin(angle)*15,y=(a.y+b.y)/2-Math.cos(angle)*15;
       const rx=Math.abs(Math.cos(angle))*width/2+10,ry=Math.abs(Math.sin(angle))*width/2+10,box=[x-rx,y-ry,x+rx,y+ry];
       if(x<rx||x>size.x-rx||y<ry||y>size.y-ry||overlap(box)||routeLabels.some(t=>Math.hypot(x-t.x,y-t.y)<100))continue;
       // Check the rotated text in short sections so it never masks a curve
       // or a neighbouring railway, even when the chord itself is clear.
       let blocked=false;
       for(let u=-width/2;u<=width/2;u+=5){
        const px=x+Math.cos(angle)*u,py=y+Math.sin(angle)*u;
        if(crossesRail([px-8,py-8,px+8,py+8])){blocked=true;break;}
       }
       if(blocked)continue;
       ctx.save();ctx.translate(x,y);ctx.rotate(angle);ctx.textAlign='center';ctx.strokeStyle='#fff';ctx.lineWidth=4;
       ctx.strokeText(title,0,0);ctx.fillStyle='#203f40';ctx.fillText(title,0,0);
       ctx.fillStyle=info.color;ctx.fillRect(-width/2,7,width,2);ctx.restore();
       used.add(title);routeLabels.push({x,y,title});break outer;
      }
     }
    }
   }
   // Paint symbols even if a crowded overview has no room for their labels.
   // The outer/inner dark rings differ from a pass boundary's green ring;
   // actual boundary pins and their always-visible names keep their priority.
   for(const p of majorSymbols) {
    ctx.beginPath();ctx.arc(p.x,p.y,p.radius,0,Math.PI*2);ctx.fillStyle='#fffefa';ctx.fill();ctx.strokeStyle='#143b40';ctx.lineWidth=1.7;ctx.stroke();
    ctx.beginPath();ctx.arc(p.x,p.y,2.5,0,Math.PI*2);ctx.lineWidth=1.2;ctx.stroke();
   }
   // A single coordinate, paint and transform keeps both rings concentric
   // throughout wheel, pinch, button zooms and drags, including fractional zoom.
   for(const p of pinSymbols.sort((a,b)=>Number(a.diamond)-Number(b.diamond))) {
    ctx.save();ctx.strokeStyle=p.color;ctx.fillStyle='#fffefa';
    if(!p.major&&!p.diamond){ctx.beginPath();ctx.arc(p.x,p.y,3.4,0,Math.PI*2);ctx.fill();ctx.lineWidth=1.5;ctx.stroke();}
    if(['boundary','terminus'].includes(p.role)&&!p.diamond){
     ctx.setLineDash([]);ctx.lineWidth=p.role==='boundary'?2.2:1.5;
     ctx.beginPath();ctx.arc(p.x,p.y,p.radius,0,Math.PI*2);ctx.stroke();
    }
    if(p.diamond){ctx.setLineDash([]);ctx.strokeStyle='#116979';ctx.lineWidth=1.5;ctx.beginPath();ctx.moveTo(p.x,p.y-8.5);ctx.lineTo(p.x+8.5,p.y);ctx.lineTo(p.x,p.y+8.5);ctx.lineTo(p.x-8.5,p.y);ctx.closePath();ctx.fill();ctx.stroke();}
    ctx.restore();
   }
   onRender({targets,routeLabels,count:names.length,names,texts,pinnedNames,boundaryNames,companyNames,pinnedBoxes,uiBoxes,pinSymbols,majorNames:majorSymbols.map(p=>p.name),majorSymbols,majorLabelNames,sortBuilds:this.sortBuilds,renderMs:performance.now()-started,mode:density==='off'?'仅边界与标记':all?'当前视野全部车站':z<7?'主要枢纽':'区域车站'});
  }
 });
 return new Labels().addTo(map);
}
