const RadarMaps = (() => {
    const el = id => document.getElementById(id);
    const colors = {"资料不足":"#505964","暂无预警":"#456878","预计移入":"#d3a52c","当前覆盖":"#dc7533","强回波":"#b93e60"};
    const svg = (tag, attrs) => {
        const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
        for (const [key,value] of Object.entries(attrs)) node.setAttribute(key,value);
        return node;
    };
    const shapes = new Map();
    let selected, data, busy=false, info=new Map();
    function select(name) {
        selected=name;
        el("district-detail").textContent=name+" · "+(info.get(name)?.description || "资料不足");
    }
    async function loadMap() {
        const response=await fetch("assets/data/vacation-shenzhen.json");
        if (!response.ok) throw Error("地图加载失败");
        const geometry=await response.json();
        const project=([lon,lat])=>[(lon-113.73)*580+10,(22.88-lat)*630+40];
        const centers={"罗湖区":[114.14,22.59],"福田区":[114.055,22.545],"南山区":[113.94,22.57],"宝安区":[113.86,22.68],"龙岗区":[114.22,22.73],"大鹏新区":[114.49,22.58],"盐田区":[114.26,22.59],"龙华区":[114.04,22.69],"坪山区":[114.36,22.70],"光明区":[113.94,22.77]};
        for(const feature of geometry.features) for(const poly of feature.geometry.coordinates){
            let name=feature.properties.name;
            if(name==="龙岗区" && Math.min(...poly[0].map(p=>p[0]))>114.33) name="大鹏新区";
            const d=poly.map(ring=>"M"+ring.map(p=>project(p).map(v=>v.toFixed(1)).join(",")).join("L")+"Z").join("");
            const path=svg("path",{d,stroke:"#c8d5db","stroke-width":1,"fill-rule":"evenodd",fill:colors["资料不足"]});
            path.addEventListener("click",()=>select(name));el("district-map").append(path);
            if(!shapes.has(name))shapes.set(name,[]);
            shapes.get(name).push(path);
        }
        for(const [name,center] of Object.entries(centers)){
            const [x,y]=project(center), label=svg("text",{x,y});label.textContent=name;el("district-map").append(label);
            const path=shapes.get(name)[0];path.setAttribute("tabindex","0");path.setAttribute("role","button");
            path.addEventListener("focus",()=>select(name));
            path.addEventListener("keydown",e=>{if(["Enter"," "].includes(e.key)){e.preventDefault();select(name);}});
        }
        render();
    }
    function drawVectors(radar) {
        const overlay=el("vectors");overlay.replaceChildren();
        if(!radar || !radar.km_pixel)return;
        const [width,height]=radar.image_size || [radar.grid_size,radar.grid_size];
        overlay.setAttribute("viewBox",`0 0 ${width} ${height}`);
        const defs=svg("defs",{});overlay.append(defs);
        for(const [key,color] of [["vectors","#ffffff"],["core_vectors","#ff8ebf"]]){
            const marker=svg("marker",{id:key+"-head",viewBox:"0 0 6 6",refX:5,refY:3,markerWidth:4,markerHeight:4,orient:"auto"});
            marker.append(svg("path",{d:"M0 0 L6 3 L0 6 Z",fill:color}));defs.append(marker);
            for(const t of radar[key] || []){
                const coords={x1:t.x,y1:t.y,x2:t.x+30*t.vx,y2:t.y+30*t.vy};
                overlay.append(svg("line",{...coords,stroke:"#142234","stroke-width":3.8}));
                const arrow=svg("line",{...coords,stroke:color,"stroke-width":1.8,"marker-end":"url(#"+key+"-head)"});
                const title=svg("title",{});title.textContent=t.type+" · "+t.speed+" km/h";arrow.append(title);overlay.append(arrow);
            }
        }
        if(radar.bounds) for(const [lon,lat,name] of [[114.06,22.55,"深圳"],[114.17,22.30,"香港"]]){
            const [west,south,east,north]=radar.bounds;
            const x=(lon-west)/(east-west)*width,y=(north-lat)/(north-south)*height;
            overlay.append(svg("circle",{cx:x,cy:y,r:2,fill:"white"}));
            const label=svg("text",{x:x+3,y,fill:"white","font-size":10});label.textContent=name;overlay.append(label);
        }
        const length=20/radar.km_pixel, scaleY=radar.product==="ASCN"?height-140:height-20;
        overlay.append(svg("rect",{x:8,y:scaleY-19,width:66,height:25,rx:3,fill:"#172a3a"}));
        overlay.append(svg("line",{x1:13,x2:13+length,y1:scaleY,y2:scaleY,stroke:"white","stroke-width":2}));
        const scale=svg("text",{x:13,y:scaleY-6,fill:"white","font-size":10});scale.textContent="40 km/h";overlay.append(scale);
    }
    function render(){
        const radar=data?.radar || {}, at=Date.parse(radar.observed_at), now=Date.now();
        const expiry=radar.valid_until ? Date.parse(radar.valid_until) : at+25*60000;
        const fresh=now>=at && now<expiry && !["disabled","source_error"].includes(data?.status);
        if (el("analysis-status")) el("analysis-status").textContent=data?.status==="disabled"?"后台监测已关闭":fresh?"未来两小时降水外推":"暂无有效雷达分析";
        const [west,south,east,north]=radar.bounds || [111.68321,19.98259,116.66013,24.58614];
        el("basemap").style.display=radar.product==="ASCN" ? "none" : "";
        el("radar-heading").textContent=radar.image?.startsWith("https://www.hko.gov.hk/") ? "香港天文台雷达" : "华南雷达拼图";
        el("basemap").setAttribute("viewBox",`${west} ${-north} ${east-west} ${north-south}`);
        const image=el("scan"),url=radar.image;
        if(fresh && typeof url==="string" && (url.startsWith("https://image.nmc.cn/product/") || url.startsWith("https://www.hko.gov.hk/wxinfo/radars/R4_GIS_rad_256/"))){
            if(image.getAttribute("src")!==url){image.hidden=false;el("scan-error").textContent="";image.src=url;}
        }else{image.hidden=true;image.removeAttribute("src");el("scan-error").textContent="暂无有效回波图";}
        drawVectors(fresh && !image.hidden ? radar : null);
        el("scan-time").textContent=Number.isFinite(at)?"观测时间 "+new Date(at).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai"})+"（北京时间）":"";
        for(const [name,paths] of shapes){
            const notices=fresh && Date.parse(data.valid_until)>Date.now()?(data.notices||[]).filter(n=>n.district===name && Date.parse(n.arrival_end)>Date.now()):[];
            const coverage=fresh && radar.coverage?.[name];
            const state=!fresh || !radar.districts?.includes(name)?"资料不足":radar.core_wet?.includes(name)||notices.some(n=>n.core)?"强回波":coverage?"当前覆盖":notices.length?"预计移入":"暂无预警";
            const description=[state,coverage,...notices.map(n=>n.message)].filter(Boolean).join(" · ");
            info.set(name,{description});for(const p of paths){p.setAttribute("fill",colors[state]);p.setAttribute("aria-label",name+" · "+description);}
        }
        if(selected)select(selected);
        if (el("signals")) el("signals").textContent=fresh?(data.official_signals||[]).join(" · "):"";
    }
    function display(snapshot){
        data=snapshot;
        if(!el("scan")){
            el("radar-maps").innerHTML=`<div class="maps">
            <figure><h2 id="radar-heading">华南雷达拼图</h2><div class="plot"><svg id="basemap" preserveAspectRatio="none" aria-hidden="true"><image href="assets/data/radar-coast.svg" x="110" y="-26" width="8" height="8"/></svg><img id="scan" hidden alt="华南降水雷达拼图"><svg id="vectors" viewBox="0 0 475 475" aria-label="回波移动方向与速度"></svg><span id="scan-error"></span></div><figcaption><span id="scan-time"></span><br>箭头长度为按当前速度移动 30 分钟的距离。白色为降水回波，粉色为强回波核心。</figcaption></figure>
            <figure><h2>深圳分区预警</h2><div class="plot"><svg id="district-map" viewBox="0 0 540 395" role="img" aria-label="深圳十区降水外推预警"></svg></div><figcaption><div class="legend" id="legend"></div><p id="district-detail" aria-live="polite">选择分区查看详情</p></figcaption></figure>
        </div>`;
    el("scan").onerror=()=>{el("scan").hidden=true;drawVectors(null);el("scan-error").textContent="回波图暂不可用";};
    for(const [name,color] of Object.entries(colors)){const item=document.createElement("span"),chip=document.createElement("i");chip.style.background=color;item.append(chip,name);el("legend").append(item);}
            loadMap().catch(()=>{el("district-detail").textContent="分区边界加载失败";});
        }
        render();
    }
    async function refresh(){if(busy)return;busy=true;try{data=(await WeatherData.load(["THUNDER_ALERT_CONFIG"])).THUNDER_ALERT_CONFIG;}catch{data=null;}finally{busy=false;display(data);}}
    if(el("analysis-status")){
        refresh();setInterval(refresh,60000);document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh();});
    }
    return {display};
})();
