const RadarMaps = (() => {
    const el = id => document.getElementById(id);
    const noData = {label:"资料不足",color:"#505964"};
    const levels = [
        {label:"暂无预警",color:"#456878"},
        {label:"黄波",color:"#d3a52c"},
        {label:"红波",color:"#c53849"}
    ];
    const svg = (tag, attrs) => {
        const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
        for (const [key,value] of Object.entries(attrs)) node.setAttribute(key,value);
        return node;
    };
    const shapes = new Map();
    const impactLabels = new Map();
    let selected, data, failedMirror, busy=false, info=new Map();
    const isArchivePage = () => Boolean(el("analysis-status"));
    const formatTime = at => new Date(at).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai"})+"（北京时间）";
    function select(name) {
        selected=name;
        el("district-detail").textContent=name+" · "+(info.get(name)?.description || "资料不足");
    }
    async function loadMap() {
        const response=await fetch("assets/data/vacation-shenzhen.json");
        if (!response.ok) throw Error("地图加载失败");
        const geometry=await response.json();
        const project=([lon,lat])=>[(lon-113.73)*580+10,(22.88-lat)*630+40];
        const centers={"罗湖区":[114.14,22.59],"福田区":[114.055,22.545],"南山区":[113.94,22.57],"宝安区":[113.86,22.68],"龙岗区":[114.22,22.73],"大鹏新区":[114.49,22.58],"盐田区":[114.28,22.61],"龙华区":[114.04,22.69],"坪山区":[114.36,22.70],"光明区":[113.94,22.77]};
        for(const feature of geometry.features) for(const [index,poly] of feature.geometry.coordinates.entries()){
            let name=feature.properties.name;
            if(name==="龙岗区" && Math.min(...poly[0].map(p=>p[0]))>114.33) name="大鹏新区";
            const d=poly.map(ring=>"M"+ring.map(p=>project(p).map(v=>v.toFixed(1)).join(",")).join("L")+"Z").join("");
            const path=svg("path",{d,stroke:"#c8d5db","stroke-width":1,"fill-rule":"evenodd",fill:noData.color});
            el("district-map").append(path);
            if(feature.properties.offshorePolygons?.includes(index)) {
                path.setAttribute("fill",levels[0].color);
                path.setAttribute("data-offshore","");
                path.setAttribute("aria-hidden","true");
                continue;
            }
            path.addEventListener("click",()=>select(name));
            if(!shapes.has(name))shapes.set(name,[]);
            shapes.get(name).push(path);
        }
        for(const [name,center] of Object.entries(centers)){
            const [x,y]=project(center);
            const arrow=svg("polygon",{
                class:"district-motion","data-district":name,points:"0,-9 6,-2 2,-2 2,8 -2,8 -2,-2 -6,-2",
                fill:"#fff",stroke:"#102131","stroke-width":1.5,"stroke-linejoin":"round",
                "pointer-events":"none","aria-hidden":"true",display:"none"
            });
            const label=svg("text",{x,y});label.textContent=name;
            el("district-map").append(arrow,label);
            const impact=svg("text",{class:"district-impact","data-district":name,"aria-hidden":"true"});
            const lead=svg("tspan",{x,y:y+13}),outcome=svg("tspan",{x,y:y+25});
            impact.append(lead,outcome);
            el("district-map").append(impact);
            impactLabels.set(name,{impact,lead,outcome,arrow,x,y});
            const path=shapes.get(name)[0];path.setAttribute("tabindex","0");path.setAttribute("role","button");
            path.addEventListener("focus",()=>select(name));
            path.addEventListener("keydown",e=>{if(["Enter"," "].includes(e.key)){e.preventDefault();select(name);}});
        }
        render();
    }
    function arrowCoordinates(track,arrowMinutes) {
        if (track.arrow) {
            const [x1,y1,x2,y2]=track.arrow;
            const scale=60/(arrowMinutes || 30);
            return {x1,y1,x2:x1+(x2-x1)*scale,y2:y1+(y2-y1)*scale};
        }
        const {x,y,vx,vy}=track;
        const length=Math.hypot(vx,vy);
        if (!Number.isFinite(length) || length===0) return null;
        const dx=vx/length,dy=vy/length;
        const footprint=track.box || track.footprint;
        const padding=track.box ? 3 : 0;
        let offset=10;
        if (footprint) {
            const [left,top,width,height]=footprint;
            // Follow the velocity ray to the forward edge before drawing the arrow.
            const edgeX=dx>=0 ? left+width+padding : left-padding;
            const edgeY=dy>=0 ? top+height+padding : top-padding;
            const distanceX=dx===0 ? Infinity : (edgeX-x)/dx;
            const distanceY=dy===0 ? Infinity : (edgeY-y)/dy;
            offset=Math.max(0,Math.min(distanceX,distanceY))+4;
        }
        const x1=x+offset*dx,y1=y+offset*dy;
        return {x1,y1,x2:x1+60*vx,y2:y1+60*vy};
    }
    function intersects(a,b) {
        return a[0]<b[2] && a[2]>b[0] && a[1]<b[3] && a[3]>b[1];
    }
    function contains(bounds,box) {
        return bounds[0]<=box[0] && bounds[1]<=box[1] && box[2]<=bounds[2] && box[3]<=bounds[3];
    }
    function fitArrow({x1,y1,x2,y2},box,view) {
        if (box[2]-box[0]>view[2]-view[0] || box[3]-box[1]>view[3]-view[1]) return null;
        const dx=Math.min(Math.max(0,view[0]-box[0]),view[2]-box[2]);
        const dy=Math.min(Math.max(0,view[1]-box[1]),view[3]-box[3]);
        return {coords:{x1:x1+dx,y1:y1+dy,x2:x2+dx,y2:y2+dy},
            box:[box[0]+dx,box[1]+dy,box[2]+dx,box[3]+dy]};
    }
    function placeSpeedLabel(coords,text,view,obstacles) {
        const {x1,y1,x2,y2}=coords;
        const [left,top,right,bottom]=view;
        const textWidth=text.length*4.8;
        const halfWidth=textWidth/2+2,halfHeight=7;
        const midX=(x1+x2)/2,midY=(y1+y2)/2;
        const candidates=[
            {x:Math.max(x1,x2)+7+halfWidth,y:midY,dx:0,dy:halfHeight*2,nx:1,ny:0,forward:x2-x1},
            {x:Math.min(x1,x2)-7-halfWidth,y:midY,dx:0,dy:halfHeight*2,nx:-1,ny:0,forward:x1-x2},
            {x:midX,y:Math.max(y1,y2)+7+halfHeight,dx:halfWidth,dy:0,nx:0,ny:1,forward:y2-y1},
            {x:midX,y:Math.min(y1,y2)-7-halfHeight,dx:halfWidth,dy:0,nx:0,ny:-1,forward:y1-y2}
        ];
        candidates.sort((a,b)=>b.forward-a.forward);
        for (const distance of [0,14,28]) for (const offset of [0,-1,1,-2,2]) {
            for (const candidate of candidates) {
                const x=Math.max(left+halfWidth,Math.min(right-halfWidth,candidate.x+offset*candidate.dx+distance*candidate.nx));
                const y=Math.max(top+halfHeight,Math.min(bottom-halfHeight,candidate.y+offset*candidate.dy+distance*candidate.ny));
                const box=[x-halfWidth,y-halfHeight,x+halfWidth,y+halfHeight];
                if (!contains(view,box) || obstacles.some(other=>intersects(box,other))) continue;
                obstacles.push(box);
                const label=svg("text",{
                    class:"radar-speed",x,y,fill:"#000",stroke:"#fff","stroke-width":2,"paint-order":"stroke",
                    "font-size":8,"font-family":"monospace","text-anchor":"middle","dominant-baseline":"central",
                    textLength:textWidth,lengthAdjust:"spacingAndGlyphs"
                });
                label.textContent=text;
                return label;
            }
        }
        return null;
    }
    function drawVectors(radar) {
        const overlay=el("vectors");overlay.replaceChildren();
        el("radar-compact-note").hidden=true;
        if(!radar || !radar.km_pixel)return;
        const [width,height]=radar.image_size || [radar.grid_size,radar.grid_size];
        const [left,top,viewWidth,viewHeight]=radar.image_view || [0,0,width,height];
        const crop=[left,top,left+viewWidth,top+viewHeight];
        const view=[crop[0]+2,crop[1]+2,crop[2]-2,crop[3]-2];
        const defs=svg("defs",{});
        const marker=svg("marker",{id:"radar-arrow-head",viewBox:"0 0 6 6",refX:5,refY:3,markerWidth:4,markerHeight:4,orient:"auto"});
        marker.append(svg("path",{d:"M0 0 L6 3 L0 6 Z",fill:"#000"}));
        defs.append(marker);
        overlay.append(defs);
        const tracks=[...(radar.system_vectors || []),...(radar.vectors || []),...(radar.core_vectors || [])];
        const arrows=[];
        const prepared = Array.isArray(radar.annotations);
        const leaders=svg("g",{"aria-hidden":"true"});
        const motionText = text => text === "移向、移速待定" || text === "移速待定" ? "待定"
            : text === "近似静止 · 0 km/h" ? "≈0" : text;
        const speedLabel = (x,y,speed) => {
            const wide=/[⺀-￯]/.test(speed);
            const label=svg("text",{
                class:"radar-speed",x,y,fill:"#000",stroke:"#fff","stroke-width":2,"paint-order":"stroke",
                "font-size":8,"font-family":wide ? "sans-serif" : "monospace",
                "text-anchor":"middle","dominant-baseline":"central"
            });
            label.textContent=speed;
            return label;
        };
        const renderArrow = (coords, speed, label, connector, uncertain) => {
            if (connector) {
                const [x1,y1,x2,y2]=connector;
                leaders.append(svg("line",{x1,y1,x2,y2,stroke:"#444","stroke-width":.7,class:"radar-connector"}));
            }
            if (label) overlay.append(label);
            if (!coords) return;
            const line=svg("line",{...coords,stroke:"#000","stroke-width":1.8,"marker-end":"url(#radar-arrow-head)"});
            if (uncertain) line.setAttribute("stroke-dasharray","3 2");
            if (speed) {
                const title=svg("title",{});title.textContent=speed;line.append(title);
            }
            overlay.append(line);
        };
        for (const track of tracks) {
            if (track.outline) {
                overlay.append(svg("polygon",{points:track.outline.map(point=>point.join(",")).join(" "),
                    fill:"none",stroke:"#000","stroke-width":1.7,"stroke-dasharray":"6 3","stroke-linejoin":"round"}));
            } else if (track.box) {
                const [x,y,w,h]=track.box;
                overlay.append(svg("rect",{x:x-3,y:y-3,width:w+6,height:h+6,rx:3,fill:"none",stroke:"#000","stroke-width":1.7,"stroke-dasharray":"6 3"}));
            }
            if (prepared) continue;
            const coords=arrowCoordinates(track,radar.arrow_minutes);
            if (!coords) continue;
            const {x1,y1,x2,y2}=coords;
            const box=[Math.min(x1,x2)-6,Math.min(y1,y2)-6,Math.max(x1,x2)+6,Math.max(y1,y2)+6];
            let echoBox=box;
            if (track.outline) {
                const x=track.outline.map(point=>point[0]),y=track.outline.map(point=>point[1]);
                echoBox=[Math.min(...x),Math.min(...y),Math.max(...x),Math.max(...y)];
            } else if (track.box || track.footprint) {
                const [x,y,w,h]=track.box || track.footprint;
                echoBox=[x,y,x+w,y+h];
            }
            if ((x1===x2 && y1===y2) || !intersects(crop,echoBox)) continue;
            const placed=fitArrow(coords,box,view);
            if (placed) arrows.push({...placed,speed:track.speed,approximate:track.approximate,
                uncertain:track.direction_reliable == null ? track.uncertain || track.approximate : !track.direction_reliable});
        }
        overlay.append(leaders);
        if (prepared) {
            for (const {arrow, label:[x,y], speed, connector, uncertain, direction_only} of radar.annotations) {
                const coords=arrow ? {x1:arrow[0],y1:arrow[1],x2:arrow[2],y2:arrow[3]} : null;
                const text=motionText(speed);
                renderArrow(coords,text,speedLabel(x,y,text),connector,uncertain ?? speed.startsWith("≈"));
                if (direction_only) el("radar-compact-note").hidden=false;
            }
        } else {
            const obstacles=[];
            for (const {coords,speed,box,approximate,uncertain} of arrows) {
                if (obstacles.some(other=>intersects(box,other))) continue;
                obstacles.push(box);
                const text=Number.isFinite(speed) ? (approximate ? "≈"+Math.round(speed) : speed)+" km/h" : "";
                renderArrow(coords,text,text ? placeSpeedLabel(coords,text,view,obstacles) : null,null,uncertain);
            }
        }
        if(radar.bounds) for(const [lon,lat,name] of [[114.06,22.55,"深圳"],[114.17,22.30,"香港"]]){
            const [west,south,east,north]=radar.bounds;
            const x=(lon-west)/(east-west)*width,y=(north-lat)/(north-south)*height;
            overlay.append(svg("circle",{cx:x,cy:y,r:2,fill:"white"}));
            const label=svg("text",{x:x+3,y,fill:"white","font-size":10});label.textContent=name;overlay.append(label);
        }
        // Published snapshots can still carry an older, numbered annotation format.
        const oldCallouts=radar.annotation_callouts || [];
        if (!oldCallouts.length) return;
        const paddedBounds=node=>{
            const {x,y,width,height}=node.getBBox();
            return [x-2,y-3,x+width+2,y+height+3];
        };
        const used=Array.from(overlay.querySelectorAll(".radar-speed,line[marker-end]"),paddedBounds);
        const echoAreas=Array.from(overlay.querySelectorAll(":scope > polygon,:scope > rect"),paddedBounds);
        for (const track of tracks) if (track.footprint && !track.outline && !track.box) {
            const [x,y,w,h]=track.footprint;
            echoAreas.push([x-2,y-2,x+w+2,y+h+2]);
        }
        for (const {point:[px,py],anchor:[ax,ay],speed:oldSpeed,direction,uncertain} of oldCallouts) {
            const speed=motionText(oldSpeed);
            const textWidth=Array.from(speed).reduce((width,char)=>width+(/[⺀-￯]/.test(char) ? 8 : 4.8),0);
            const halfWidth=textWidth/2+(direction ? 12 : 3),halfHeight=7;
            const clamp=(n,low,high)=>Math.min(Math.max(n,low),high);
            const left=view[0]+halfWidth,right=view[2]-halfWidth,top=view[1]+halfHeight,bottom=view[3]-halfHeight;
            const cx=clamp(px,left,right),cy=clamp(py,top,bottom);
            const positions=[[cx,cy]];
            for (let y=top;y<=bottom;y+=8) for (let x=left;x<=right;x+=8) positions.push([x,y]);
            positions.sort((a,b)=>Math.hypot(a[0]-cx,a[1]-cy)-Math.hypot(b[0]-cx,b[1]-cy));
            const labelBox=([x,y])=>[x-halfWidth,y-halfHeight,x+halfWidth,y+halfHeight];
            const clear=positions.filter(position=>!used.some(box=>intersects(box,labelBox(position))));
            const outsideEcho=speed==="待定" && clear.find(position=>!echoAreas.some(box=>intersects(box,labelBox(position))));
            const [x,y]=outsideEcho || clear[0] || positions[0];
            used.push(labelBox([x,y]));
            const iconX=x-halfWidth+9;
            let coords=null;
            if (direction) {
                const [dx,dy]=direction;
                coords={x1:iconX-5.5*dx,y1:y-5.5*dy,x2:iconX+5.5*dx,y2:y+5.5*dy};
                el("radar-compact-note").hidden=false;
            }
            const connector=Math.hypot(x-ax,y-ay)>7 ? [ax,ay,x,y-halfHeight*Math.sign(y-ay)] : null;
            renderArrow(coords,speed,speedLabel(x+(direction ? 9 : 0),y,speed),connector,uncertain);
        }
    }
    function render(){
        const radar=data?.radar || {}, at=Date.parse(radar.observed_at), now=Date.now();
        const archived=isArchivePage(), issued=Date.parse(data?.generated_at);
        const reference=archived ? Number.isFinite(issued) ? issued : at : now;
        const expiry=radar.valid_until ? Date.parse(radar.valid_until) : at+25*60000;
        const fresh=now>=at && now<expiry && !["disabled","source_error"].includes(data?.status);
        const showAnalysis=archived ? Number.isFinite(at) : fresh;
        if (archived) el("analysis-status").textContent=showAnalysis ? "上次分析时间 "+formatTime(reference) : "暂无已保存的雷达分析";
        const [west,south,east,north]=radar.bounds || [111.68321,19.98259,116.66013,24.58614];
        el("basemap").style.display=radar.product==="ASCN" ? "none" : "";
        el("radar-heading").textContent=radar.image?.startsWith("https://www.hko.gov.hk/") ? "香港天文台雷达" : "华南雷达拼图";
        el("basemap").setAttribute("viewBox",`${west} ${-north} ${east-west} ${north-south}`);
        const image=el("scan"),remote=radar.image;
        const [width,height]=radar.image_size || [radar.grid_size || 475,radar.grid_size || 475];
        const view=radar.image_view || [0,0,width,height];
        el("scan-view-note").textContent=radar.image_view
            ? "视图覆盖深圳周边约 200 公里半径。黄波及以上参与外推。"
            : "";
        const raster=el("radar-raster");
        for (const layer of [raster,el("vectors")]) layer.setAttribute("viewBox",view.join(" "));
        const mirror=radar.display_image==="assets/data/radar-latest.webp"
            ? radar.display_image+"?scan="+encodeURIComponent(radar.observed_at) : "";
        const useMirror=mirror && failedMirror!==mirror && radar.image_view;
        for (const [key,value] of Object.entries(useMirror
            ? {x:view[0],y:view[1],width:view[2],height:view[3]} : {x:0,y:0,width,height})) {
            image.setAttribute(key,value);
        }
        const url=useMirror ? mirror : remote;
        const validImage=showAnalysis && (useMirror || typeof remote==="string" &&
            (remote.startsWith("https://image.nmc.cn/product/") || remote.startsWith("https://www.hko.gov.hk/wxinfo/radars/R4_GIS_rad_256/")));
        if (validImage) {
            if (image.getAttribute("href") !== url) {
                raster.removeAttribute("hidden");
                el("scan-error").textContent="";
                image.setAttribute("href",url);
            }
        } else {
            raster.setAttribute("hidden","");
            image.removeAttribute("href");
            el("scan-error").textContent="暂无有效回波图";
        }
        drawVectors(validImage && !raster.hasAttribute("hidden") ? radar : null);
        el("scan-time").textContent=Number.isFinite(at)?"观测时间 "+formatTime(at):"";
        for(const [name,paths] of shapes){
            const available=showAnalysis && radar.districts?.includes(name);
            const notices=available && (archived || Date.parse(data.valid_until)>now)
                ? (data.notices||[]).filter(n=>n.district===name && (archived || Date.parse(n.arrival_end)>now))
                : [];
            const coverage=available && radar.coverage?.[name];
            const yellowWet=coverage || radar.wet_districts?.includes(name) || radar.core_wet?.includes(name);
            const current=!available ? 0 : radar.red_wet?.includes(name) ? 2 : yellowWet ? 1 : 0;
            const forecasts=notices.filter(n=>!n.ongoing).map(notice=>({
                notice,level:notice.echo_color==="red" ? 2 : 1,start:Date.parse(notice.arrival_start)
            })).filter(entry=>entry.level>current);
            const next=forecasts.sort((a,b)=>b.level-a.level || a.start-b.start)[0];
            const displayed=next?.level || current;
            const level=available ? levels[displayed] : noData;
            const eta=Math.ceil((next?.start-reference)/60000);
            const {impact,lead,outcome,arrow,x,y}=impactLabels.get(name);
            impact.classList.toggle("is-ongoing",!next && current>0);
            if (Number.isFinite(eta)) {
                lead.textContent=eta>0 ? `预计 ${eta} 分钟后` : "预计即将";
                outcome.textContent="受影响";
            } else {
                lead.textContent=next ? "预计移入" : current ? "影响中" : "";
                outcome.textContent="";
            }
            const color=[null,"yellow","red"][displayed];
            const bearing=available && radar.district_motion?.[color]?.[next ? "forecast" : "current"]?.[name];
            const hasBearing=Number.isFinite(bearing);
            arrow.setAttribute("display",hasBearing ? "inline" : "none");
            if (hasBearing) arrow.setAttribute("transform",`translate(${x} ${y-21}) rotate(${bearing})`);
            const direction=hasBearing && ["北","东北","东","东南","南","西南","西","西北"][
                Math.round(bearing/45)%8];
            const description=[
                next && level.label+" · "+lead.textContent+outcome.textContent,
                current && levels[current].label+"影响中",
                coverage==="持续覆盖" || coverage==="回波再次覆盖" ? coverage : "",
                direction && "风暴向"+direction+"移动",
                ...forecasts.map(({notice})=>notice.message)
            ].filter(Boolean).join("。") || level.label;
            info.set(name,{description});
            for (const path of paths) {
                path.setAttribute("fill",level.color);
                path.setAttribute("aria-label",name+" · "+description);
                if (next) {
                    path.setAttribute("stroke-dasharray","4 2");
                    path.setAttribute("stroke-width","2");
                } else {
                    path.removeAttribute("stroke-dasharray");
                    path.setAttribute("stroke-width","1");
                }
            }
        }
        if(selected)select(selected);
        if (el("signals")) el("signals").textContent=fresh?(data.official_signals||[]).join(" · "):"";
    }
    function display(snapshot){
        data=isArchivePage() && snapshot?.last_analysis ? snapshot.last_analysis : snapshot;
        if(!el("scan")){
            el("radar-maps").innerHTML=`<div class="maps">
            <figure><h2 id="radar-heading">华南雷达拼图</h2><div class="plot"><svg id="basemap" preserveAspectRatio="none" aria-hidden="true"><image href="assets/data/radar-coast.svg" x="110" y="-26" width="8" height="8"/></svg><svg id="radar-raster" role="img" aria-label="华南降水雷达拼图" hidden><image id="scan"/></svg><svg id="vectors" viewBox="0 0 475 475" aria-label="回波移动方向与速度"></svg><span id="scan-error"></span></div><figcaption><span id="scan-time"></span><br><span id="scan-view-note"></span><br>图内箭头表示预计 1 小时位移。虚线箭头表示移向不确定，≈ 表示估算移速。<span id="radar-compact-note" hidden>短箭头仅示移向。</span></figcaption></figure>
            <figure><h2>深圳分区预警</h2><div class="plot"><svg id="district-map" viewBox="0 0 540 395" role="img" aria-label="深圳十区降水外推预警"></svg></div><figcaption><div class="legend" id="legend"></div><p>白色箭头指向风暴移动方向。红波优先显示，离岛不计入预警。虚线表示回波预计移入，分钟数${isArchivePage() ? "从上次分析时刻起算" : "从当前时刻起算"}。</p><p id="district-detail" aria-live="polite">选择分区查看详情</p></figcaption></figure>
        </div>`;
    el("scan").onerror=()=>{
        const href=el("scan").getAttribute("href");
        if (href?.startsWith("assets/data/radar-latest.webp?")) {
            failedMirror=href;
            render();
            return;
        }
        el("radar-raster").setAttribute("hidden","");
        drawVectors(null);
        el("scan-error").textContent="回波图暂不可用";
    };
    for(const {label,color} of [noData,...levels]){const item=document.createElement("span"),chip=document.createElement("i");chip.style.background=color;item.append(chip,label);el("legend").append(item);}
            loadMap().catch(()=>{el("district-detail").textContent="分区边界加载失败";});
        }
        render();
    }
    if (el("analysis-status")) {
        let poll;

        async function refresh() {
            if (busy) return;
            clearTimeout(poll);
            busy = true;
            try {
                const snapshot = await WeatherData.load(["THUNDER_ALERT_CONFIG"]);
                display(snapshot.THUNDER_ALERT_CONFIG);
            } catch {
                if (!data) display(null);
            } finally {
                busy = false;
                poll = setTimeout(() => {
                    if (!document.hidden) refresh();
                }, 60000);
            }
        }

        refresh();
        document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
    }
    return {display};
})();
