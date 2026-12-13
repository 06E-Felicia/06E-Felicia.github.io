"""Trackpad input paths and non-overlapping responsive JPRail layouts."""
from development.tests.test_jprail_filters import choose_operators, mock_facility_tiles
from pathlib import Path
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
from functools import partial
import importlib.util
import json
import math
import os
import unittest
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[2]

# Track painted circle centres and their real DOM canvas transforms. This
# catches independently transformed outer/inner rings during an animation.
RING_INK_PROBE=r'''(() => {
 for(const key of ['width','height']) {
  const d=Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype,key);
  Object.defineProperty(HTMLCanvasElement.prototype,key,{...d,set(v){this.circleInk=[];d.set.call(this,v);}});
 }
 const p=CanvasRenderingContext2D.prototype,arc=p.arc,begin=p.beginPath,stroke=p.stroke,clear=p.clearRect;
 p.clearRect=function(...a){this.canvas.circleInk=[];return clear.apply(this,a);};
 p.beginPath=function(...a){this.circlePath=[];return begin.apply(this,a);};
 p.arc=function(x,y,r,...a){const t=this.getTransform();(this.circlePath||=[]).push({x:t.a*x+t.c*y+t.e,y:t.b*x+t.d*y+t.f,r});return arc.call(this,x,y,r,...a);};
 p.stroke=function(...a){if(this.globalAlpha>0)(this.canvas.circleInk||=[]).push(...(this.circlePath||[]));return stroke.apply(this,a);};
})();'''

RING_FRAMES=r'''({station,radius,delta})=>new Promise(resolve=>{
 const frames=[],deadline=performance.now()+2500;
 const sample=()=>{
  const m=JPRail.map,b=m.getContainer().getBoundingClientRect(),p=m.latLngToContainerPoint([station[1],station[2]]),ref={x:b.x+p.x,y:b.y+p.y};
  const dots=[...m.getContainer().querySelectorAll('canvas')].flatMap(c=>{
   const box=c.getBoundingClientRect();
   return (c.circleInk||[]).map(d=>({x:box.x+d.x*box.width/c.width,y:box.y+d.y*box.height/c.height,r:d.r,c}));
  });
  const near=(r,point)=>dots.filter(d=>Math.abs(d.r-r)<.01||Math.abs(d.r-Math.round(r))<.01).sort((a,b)=>Math.hypot(a.x-point.x,a.y-point.y)-Math.hypot(b.x-point.x,b.y-point.y))[0];
  const outer=near(radius,ref),inner=outer&&near(3.4,outer);
  if(outer&&inner)frames.push({drift:Math.hypot(outer.x-inner.x,outer.y-inner.y),positionError:Math.hypot(outer.x-ref.x,outer.y-ref.y),sameCanvas:outer.c===inner.c});
  if(performance.now()<deadline&&(!JPRail.camera.whenIdle()||frames.length<3))requestAnimationFrame(sample);
  else resolve(frames);
 };
 const b=JPRail.map.getContainer().getBoundingClientRect();
 document.getElementById('map').dispatchEvent(new WheelEvent('wheel',{ctrlKey:true,deltaY:delta,clientX:b.x+b.width*.55,clientY:b.y+b.height*.45,bubbles:true,cancelable:true}));
 requestAnimationFrame(sample);
})'''

@unittest.skipUnless(importlib.util.find_spec('playwright'),'Playwright required')
class TouchAndLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        class Handler(SimpleHTTPRequestHandler):
            def log_message(self,*a):pass
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=str(ROOT)))
        Thread(target=cls.server.serve_forever,daemon=True).start()
        cls.pw=sync_playwright().start();cls.browser=cls.pw.chromium.launch(channel='chrome',headless=True)
        cls.base=os.environ.get('JPRAIL_BASE_URL',f'http://127.0.0.1:{cls.server.server_port}').rstrip('/')

    @classmethod
    def tearDownClass(cls):
        # Each context is already closed. Stop this suite's private driver
        # directly to avoid waiting for a second Chrome close acknowledgement.
        try:cls.pw.stop()
        finally:cls.server.shutdown();cls.server.server_close()

    def page(self,**options):
        context=self.browser.new_context(**options)
        if not os.environ.get('JPRAIL_LIVE_BASEMAP'):
            context.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).hostname==urlsplit(self.base).hostname else r.abort())
        return context,context.new_page()

    def load(self,page,query=''):
        page.goto(self.base+'/JPRail.html'+query,wait_until='domcontentloaded')
        page.wait_for_function('window.JPRail?.state.stations.length>0')
        page.wait_for_function('JPRail.camera.whenIdle()')

    def settle(self,page):
        page.wait_for_function('JPRail.camera.whenIdle()')
        page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')

    def test_atlas_search_tools_and_shared_pass(self):
        context,page=self.page(viewport={'width':1440,'height':900})
        try:
            page.set_default_timeout(8000)
            requests=[]
            page.on('request',lambda r:requests.append(r.url.split('/')[-1]))
            page.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>window.shared=text}})")
            self.load(page,'?pass=japan')
            self.assertEqual(page.locator('[data-junction]').count(),14)
            self.assertNotIn('metro-ranges.json',requests)
            page.locator('#resetView').click()
            for text in ['東京駅','东京','Tokyo Station']:
                page.fill('#stationSearch',text)
                self.assertEqual(page.locator('[data-station]').evaluate_all("(items)=>items.filter(b=>b.firstChild.textContent==='東京').length"),1)
            page.press('#stationSearch','ArrowDown')
            page.press('#stationSearch','Enter')
            page.wait_for_function('JPRail.state.detailStatus==="detail"')
            self.assertNotIn('pass-ranges-detail.json',requests)
            self.assertIn('東京站',page.locator('#mapInfo').inner_text())
            page.locator('#closeMapInfo').click()
            page.locator('#layerToggle').click()
            page.select_option('#baseMode','rail')
            self.assertIsNone(page.evaluate('JPRail.streets.getMap()'))
            page.select_option('#densityMode','sparse')
            page.locator('#layerToggle').click()
            page.locator('#shareView').click()
            url=page.evaluate('window.shared')
            page.goto(url);page.wait_for_function('window.JPRail?.state.stations.length>0')
            self.assertEqual(page.evaluate('JPRail.map.getZoom()'),13)
            self.assertEqual(page.locator('#baseMode').input_value(),'rail')
            self.assertEqual(page.locator('#densityMode').input_value(),'sparse')
            page.locator('#homeView').click()
            self.assertLess(page.evaluate('JPRail.map.getZoom()'),7)
            page.locator('#previousView').click()
            self.assertEqual(page.evaluate('JPRail.map.getZoom()'),13)
            page.locator('#fullMap').click()
            self.assertGreaterEqual(page.locator('#map').bounding_box()['width'],1435)
            page.keyboard.press('Escape')
            self.assertLess(page.locator('#map').bounding_box()['width'],1300)
            page.locator('#catalogToggle').click()
            self.assertFalse(page.locator('.catalog').is_visible())
            page.locator('#catalogToggle').click()
            page.locator('.rail-results summary').click()
            page.fill('#routeQuery','銀座線')
            page.locator('.rail-result-line:visible').first.click()
            self.assertIn('銀座線',page.locator('#lineFocus').inner_text())
        finally:context.close()

    def test_track_at_tokyo_station_takes_priority_over_station(self):
        context,page=self.page(viewport={'width':1440,'height':900})
        try:
            self.load(page,'?view=35.681,139.767,13&baseMode=rail')
            page.wait_for_function('JPRail.state.detailStatus==="detail"')
            self.settle(page)
            x,y,distance=page.evaluate("""()=>{
                const {state:s,map:m}=JPRail,b=m.getContainer().getBoundingClientRect();
                const t=s.stationLabels.targets.find(t=>t.s[0]==='東京');
                const v=m.containerPointToLayerPoint([t.x,t.y]);
                const best=[...s.layers.values()][0].getLayers().map(l=>l.closestLayerPoint(v))
                   .filter(Boolean).sort((a,b)=>a.distance-b.distance)[0];
                const q=m.layerPointToContainerPoint(best);
                return [b.x+q.x,b.y+q.y,best.distance];
            }""")
            self.assertLess(distance,5)
            page.mouse.click(x,y)
            self.assertGreater(page.locator('[data-candidate]').count(),1)
            page.locator('[data-candidate]').filter(has_text='東海道本線').first.click()
            page.wait_for_selector('#lineTech dt')
            self.assertTrue(page.locator('.line-events time').count())
            self.assertFalse(page.locator('#mapInfo').is_visible())
            page.locator('#lineLinks button').first.click()
            self.assertTrue(page.locator('#mapInfo').is_visible())
            self.assertEqual(page.evaluate('JPRail.state.isolated'),'tokaido')
            page.locator('#lineStops summary').click()
            page.locator('#lineStops').get_by_role('button',name='東京',exact=True).click()
            self.assertIn('東京',page.locator('#mapInfo').inner_text())
            self.assertEqual(page.evaluate('JPRail.state.isolated'),'tokaido')
        finally:context.close()

    def test_line_hit_and_isolated_route(self):
        context,page=self.page(viewport={'width':1440,'height':900})
        try:
            page.set_default_timeout(8000)
            self.load(page,'?view=35.68,139.76,13&baseMode=rail')
            page.wait_for_function('JPRail.state.detailStatus==="detail"')
            self.settle(page)
            point=page.evaluate("""()=>{
                const {state:s,map:m}=JPRail,r=m.getContainer().getBoundingClientRect();
                for(const l of [...s.layers.values()][0].getLayers().filter(l=>JPRail.subways.forFeature(l.feature)?.id==="subway:tokyo-metro:G"))for(const part of l._parts)for(const v of part){
                    const p=m.layerPointToContainerPoint(v);
                    if(p.x<150||p.y<100||p.x>r.width-130||p.y>r.height-130)continue;
                    if(s.stationLabels.targets.some(t=>Math.hypot(t.x-p.x,t.y-p.y)<20||
                      (p.x>t.box[0]-3&&p.x<t.box[2]+3&&p.y>t.box[1]-3&&p.y<t.box[3]+3)))continue;
                    return [p.x+r.x,p.y+r.y];
                }
            }""")
            self.assertTrue(point)
            page.mouse.move(*point)
            page.wait_for_selector('.leaflet-tooltip')
            page.mouse.click(*point)
            if page.locator('[data-candidate]').count():page.locator('[data-candidate]').filter(has_text='銀座線').click()
            page.wait_for_function('JPRail.state.isolated==="subway:tokyo-metro:G"')
            page.wait_for_selector('#lineHistory h3')
            self.assertIn('銀座線',page.locator('#passDetail h2').inner_text())
            self.assertEqual(page.locator('#passDetail h3').all_text_contents(),['建设历史','运营历史','现状'])
            self.assertFalse(page.locator('#mapInfo').is_visible())
            for z in [9,12]:
                page.evaluate('z=>JPRail.camera.setView(JPRail.map.getCenter(),z)',z)
                self.settle(page)
                self.assertTrue(page.evaluate("JPRail.state.paintFeatures.length>0&&JPRail.state.paintFeatures.every(f=>JPRail.subways.forFeature(f)?.id===JPRail.state.isolated)"))
            page.locator('#lineFocus').click()
            self.assertIsNone(page.evaluate('JPRail.state.isolated'))
            self.assertFalse(page.locator('#detailPanel').is_visible())
            page.select_option('#railGrade','subway')
            page.locator('#layerToggle').click()
            page.select_option('#contextMode','off')
            self.assertIsNone(page.evaluate('JPRail.state.contextLayer'))
            page.select_option('#contextMode','original')
            self.assertTrue(page.evaluate('JPRail.state.contextLayer.getLayers().every(l=>l.options.opacity===.8)'))
        finally:context.close()

    def test_long_station_list_in_shared_detail_panel(self):
        for width,height in [(390,844),(1440,900)]:
            with self.subTest(width=width):
                context,page=self.page(viewport={'width':width,'height':height},is_mobile=width<600,has_touch=width<600)
                try:
                    page.set_default_timeout(10000)
                    self.load(page,'?view=35.68,139.76,13&baseMode=rail')
                    page.fill('#stationSearch','東海道本線')
                    page.press('#stationSearch','Enter')
                    page.wait_for_selector('#lineHistory h3')
                    self.settle(page)
                    self.assertEqual(page.evaluate('JPRail.state.isolated'),'tokaido')
                    self.assertIn('東海道本線',page.locator('#passDetail h2').inner_text())
                    self.assertIn('1872',page.locator('#lineHistory').inner_text())
                    self.assertEqual(page.evaluate('JPRail.state.paintFeatures.length'),3)
                    self.assertLess(page.evaluate('JPRail.map.getZoom()'),9)
                    self.assertTrue(page.evaluate('JPRail.state.stationLabels.pinSymbols.some(p=>p.name==="東京"&&p.diamond)&&!JPRail.state.stationLabels.majorNames.includes("東京")'))
                    page.locator('#lineStops summary').click()
                    self.assertGreater(len(page.locator('#lineStops p').inner_text().split(' · ')),150)
                    self.assertTrue(page.locator('#detailPanel').evaluate('e=>{e.scrollTop=e.scrollHeight;return e.scrollTop>0}'))
                    page.locator('#closeDetail').click()
                    self.assertTrue(page.locator('#detailPanel').is_hidden())
                    self.assertIsNone(page.evaluate('JPRail.state.isolated'))
                    before=page.evaluate('JPRail.map.getZoom()')
                    page.get_by_role('button',name='放大',exact=True).click()
                    self.settle(page)
                    self.assertAlmostEqual(page.evaluate('JPRail.map.getZoom()'),before+.25)
                finally:context.close()

    def test_pass_and_filters_lock_all_line_selection_paths(self):
        context,page=self.page(viewport={'width':1440,'height':900})
        try:
            for query in ['pass=japan','grade=main&line=tokaido','metro=tokyo','operator=東日本旅客鉄道']:
                self.load(page,'?'+query+'&focus=tokaido&only=1&view=35.68,139.76,13&baseMode=rail')
                self.assertIsNone(page.evaluate('JPRail.state.isolated'))
                self.assertGreater(page.locator('.rail-result-line:disabled').count(),0)
                page.fill('#stationSearch','東海道本線')
                self.assertNotIn('线路 · ',page.locator('#stationResults').inner_text())
                page.fill('#stationSearch','東京駅')
                page.press('#stationSearch','Enter')
                self.assertEqual(page.locator('[data-locate]').count(),0)
                page.locator('#closeMapInfo').click()
                page.evaluate("""()=>{
                   const {map:m,state:s}=JPRail;
                   for(const l of [...s.layers.values()][0].getLayers())for(const part of l._parts){
                    if(!part.length)continue;
                    const layerPoint=part[0];
                    m.fire('click',{layerPoint,containerPoint:m.layerPointToContainerPoint(layerPoint)});
                    return;
                   }
                }""")
                self.assertIsNone(page.evaluate('JPRail.state.isolated'))
                self.assertEqual(page.locator('[data-candidate],#lineHistory').count(),0)
                self.assertFalse(page.locator('#mapInfo').is_visible())
                if 'pass=' in query:
                    self.assertEqual(page.evaluate('JPRail.state.selected'),'japan')
                    self.assertTrue(page.locator('.price-section').is_visible())
            self.load(page,'?focus=tokaido&baseMode=rail')
            page.wait_for_selector('#lineHistory h3')
            page.locator('[data-pass="japan"]').click()
            self.assertIsNone(page.evaluate('JPRail.state.isolated'))
            self.assertEqual(page.locator('#lineHistory').count(),0)
        finally:context.close()

    def test_history_covers_every_selectable_line(self):
        context,page=self.page(viewport={'width':1440,'height':900})
        try:
            self.load(page,'?baseMode=rail')
            data=json.loads((ROOT/'assets/data/jprail/line-history.json').read_text())
            self.assertEqual(set(page.locator('[data-route]').evaluate_all('(xs)=>xs.map(x=>x.dataset.line)')),set(data))
            self.assertEqual(len(data),570)
            for index,(key,row) in enumerate(data.items()):
                self.assertTrue(row['build'] and row['operation'] and row['service'] and row['ref']>0,key)
                self.assertTrue(row['facts'] and all(row['facts'].values()),key)
                self.assertNotIn('events',row,key)
                for field in ('buildEvents','operationEvents'):
                    events=row.get(field,[])
                    self.assertEqual([y for y,_ in events],sorted({y for y,_ in events}),key)
                    self.assertTrue(all(1872<=y<=2026 and text for y,text in events),key)
                operations=row['operation']+''.join(text for _,text in row.get('operationEvents',[]))
                self.assertNotRegex(operations,'段通车|延伸至|首段开业|全线贯通|完成复线化|段开通|站投入使用|日开始营业|段实现电气化',key)
                self.assertFalse(any('直通运行' in text or '单人乘务' in text for _,text in row.get('buildEvents',[])),key)
                page.evaluate('k=>[...document.querySelectorAll("[data-route]")].find(b=>b.dataset.line===k).click()',key)
                if not index:page.wait_for_selector('#lineHistory h3')
                self.assertTrue(page.evaluate('''k=>{
                    const {state:s}=JPRail;
                    return s.isolated===k&&s.stationPool.length>0&&document.querySelector('#lineTech dt')&&
                        document.querySelector('#lineStops button')&&document.querySelectorAll('#passDetail h3').length===3&&
                        [...s.layers.values()].some(g=>g.getLayers().some(l=>l._parts?.length));
                }''',key),key)
        finally:context.close()

    def test_history_separates_extensions_from_train_service(self):
        context,page=self.page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
        try:
            for key,construction,operation in [
                ('東日本旅客鉄道|東北新幹線','延伸至新青森','每小时 320 公里'),
                ('subway:fukuoka:N','延伸至博多','3000A'),
                ('subway:tokyo-metro:G','新站房','1000 系'),
                ('tokaido','丹那隧道','上野东京线')]:
                self.load(page,'?baseMode=rail&focus='+key)
                page.wait_for_selector('#lineHistory h3')
                build,service=page.locator('#lineHistory section').all_text_contents()
                self.assertIn(construction,build,key)
                self.assertNotIn(construction,service,key)
                self.assertIn(operation,service,key)
                self.assertTrue(page.evaluate("document.querySelector('#detailPanel').scrollWidth<=document.querySelector('#detailPanel').clientWidth+1"))
        finally:context.close()

    def test_zoom_matches_last_painted_basemap(self):
        context,page=self.page(viewport={'width':1350,'height':890})
        try:
            self.load(page,'?view=35.68,139.76,11')
            page.wait_for_function('!!JPRail.streets.getMap()')
            page.evaluate("""()=>{
                const {map:m,streets:s}=JPRail,g=s.getMap(),c=g.getCanvas(),b=m.getContainer().getBoundingClientRect();
                const point=m.containerPointToLatLng([b.width*.68,b.height*.6]);
                let last=g.project(point);
                g.on('render',()=>{last=g.project(point)});
                window.measure={frames:0,maxError:0};
                function sample(){
                    const r=c.getBoundingClientRect(),actual=L.point(r.x-b.x+last.x*r.width/c.clientWidth,r.y-b.y+last.y*r.height/c.clientHeight);
                    measure.maxError=Math.max(measure.maxError,actual.distanceTo(m.latLngToContainerPoint(point)));
                    measure.frames++;requestAnimationFrame(sample);
                }
                sample();
            }""")
            for delta in [1.5,-1.5,.23,-.23]:
                page.evaluate('d=>JPRail.camera.zoomBy(d,L.point(235,203))',delta)
                self.settle(page)
            results=page.evaluate('measure')
            self.assertGreater(results['frames'],5)
            self.assertLess(results['maxError'],2,results)
        finally:context.close()

    def test_late_station_and_metro_responses_respect_newer_input(self):
        context,page=self.page(viewport={'width':1440,'height':900})
        try:
            page.set_default_timeout(10000)
            pending=[]
            page.route('**/stations.json',lambda route:pending.append(route))
            page.goto(self.base+'/JPRail.html?pass=japan&baseMode=rail',wait_until='domcontentloaded')
            page.wait_for_function('window.JPRail?.state.selected==="japan"')
            page.locator('#startDate').fill('2026-12-17')
            self.assertTrue(page.locator('#stationSearch').is_disabled())
            pending.pop().continue_()
            page.wait_for_function('JPRail.state.stations.length>10000')
            self.assertEqual(page.locator('#startDate').input_value(),'2026-12-17')
            self.assertEqual(page.locator('[data-junction]').count(),14)
            page.route('**/metro-ranges.json',lambda route:pending.append(route))
            with page.expect_request('**/metro-ranges.json'):page.select_option('#railMetro','tokyo')
            page.locator('[data-pass="hokkaido"]').click()
            with page.expect_response('**/metro-ranges.json'):pending.pop().continue_()
            page.wait_for_function('performance.getEntriesByType("resource").some(e=>e.name.endsWith("metro-ranges.json"))')
            self.settle(page)
            self.assertEqual(page.evaluate('JPRail.state.selected'),'hokkaido')
            self.assertEqual(page.locator('#railMetro').input_value(),'')
            self.assertIn('pass=hokkaido',page.url)
        finally:context.close()

    def test_local_layers_stay_painted_during_continuous_zoom(self):
        context,page=self.page(viewport={'width':1280,'height':850})
        try:
            self.load(page,'?view=35.68,139.76,12&baseMode=rail')
            page.wait_for_function('JPRail.state.detailStatus==="detail"')
            self.settle(page)
            # Sample visible ink only. No screenshot files or frame history.
            for delta in [-1.2,1.2]:
                result=page.evaluate("""delta=>new Promise(resolve=>{
                    const {camera,map}=JPRail,thumb=document.createElement('canvas');
                    thumb.width=128;thumb.height=80;
                    const ctx=thumb.getContext('2d',{willReadFrequently:true}),empty=new Set();
                    let frames=0;
                    function sample(){
                        const b=map.getContainer().getBoundingClientRect();
                        for(const name of ['railLand','railRoutes','railStations']){
                            const c=map.getPane(name).querySelector('canvas');
                            if(!c||!c.width||!c.height){empty.add(name);continue;}
                            const r=c.getBoundingClientRect();
                            ctx.clearRect(0,0,128,80);
                            ctx.drawImage(c,(r.x-b.x)/b.width*128,(r.y-b.y)/b.height*80,r.width/b.width*128,r.height/b.height*80);
                            if(!ctx.getImageData(0,0,128,80).data.some((v,i)=>i%4===3&&v))empty.add(name);
                        }
                        frames++;
                        if(camera.whenIdle()||frames>300)resolve({empty:[...empty],frames,idle:camera.whenIdle()});
                        else requestAnimationFrame(sample);
                    }
                    camera.zoomBy(delta);sample();
                })""",delta)
                self.assertGreater(result['frames'],1)
                self.assertTrue(result['idle'])
                self.assertEqual(result['empty'],[])
        finally:context.close()

    def test_rapid_basemap_changes_cancel_old_callbacks(self):
        context,page=self.page(viewport={'width':1150,'height':768})
        try:
            errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            self.load(page)
            page.wait_for_function('!!JPRail.streets.getMap()')
            self.assertTrue(page.evaluate("""()=>{
                const {streets:s,map:m}=JPRail,gl=s.getMap();
                s.setMode('street');s.setMode('light');
                if(s.getMap()!==gl)return false;
                for(let i=0;i<4;i++){m.fire('resize');s.setMode('rail');s.setMode('street');}
                m.fire('resize');s.setMode('rail');return true;
            }"""))
            self.settle(page)
            self.assertEqual(page.locator('.street-surface').count(),0)
            self.assertFalse(errors)
        finally:context.close()

    def test_zoom_controls_are_reachable(self):
        context,page=self.page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
        try:
            self.load(page)
            self.assertTrue(page.locator('#fitView').is_hidden())
            page.select_option('#railGrade','main')
            self.assertEqual(page.locator('#fitView').inner_text(),'定位筛选')
            self.assertEqual(page.locator('.map-actions button:visible').count(),6)
            for width,height in [(320,640),(390,844),(844,390),(1440,900)]:
                page.set_viewport_size({'width':width,'height':height})
                self.settle(page)
                page.locator('.jprail-zoom').scroll_into_view_if_needed()
                self.assertTrue(page.evaluate("""()=>[...document.querySelectorAll('.jprail-zoom button,.map-actions button:not([hidden])')].every(e=>{
                    const b=e.getBoundingClientRect();return document.elementFromPoint(b.x+b.width/2,b.y+b.height/2)===e
                })"""),width)
        finally:context.close()

    def test_seikan_shared_track_company_interfaces_and_seishun18(self):
        context,page=self.page(viewport={'width':1440,'height':960})
        try:
            self.load(page)
            self.assertEqual(page.locator('.pass-card').evaluate_all('(xs)=>xs.slice(0,2).map(x=>x.dataset.pass)'),['japan','seishun18'])
            self.assertEqual(page.evaluate('JPRail.state.companyStations.length'),14)
            self.assertEqual(page.evaluate('JPRail.state.pinnedStations.length'),0)
            mock_facility_tiles(page)
            page.locator('#infrastructure').check()
            for z in [8,10.5,13]:
                page.evaluate('(z)=>JPRail.camera.setView([41.3,140.4],z)',z);self.settle(page)
                if z>=10:page.wait_for_function('JPRail.state.detailStatus==="detail"')
                page.wait_for_function('JPRail.state.facilities==="ready"')
                self.assertTrue(page.evaluate('JPRail.map.hasLayer(JPRail.state.facilityColorOverlay)'))
                rows=page.evaluate('JPRail.state.facilityColorOverlay.getLayers().filter(l=>l.feature.properties.name==="海峡線").map(l=>[l.feature.properties.name,l.options.color,l.options.weight])')
                self.assertTrue(rows)
                self.assertTrue(all(n=='海峡線' and c.lower()=='#ff0c00' and abs(w-(2.5+(min(z,10)-6)/4+max(0,z-10)*.375))<.01 for n,c,w in rows),rows)
                self.assertEqual(page.evaluate("JPRail.gradeOf({properties:{operator:'北海道旅客鉄道',name:'海峡線',kind:'2',grade:'main'}})"),'highspeed')
            page.locator('#resetView').click();self.settle(page)
            page.locator('[data-pass="japan"]').click();self.settle(page)
            self.assertEqual(page.evaluate('JPRail.state.companyStations.length'),14)
            self.assertFalse(page.evaluate("JPRail.state.pinnedStations.some(p=>p.name==='熱海'&&p.role==='boundary')"))
            page.locator('[data-junction="熱海"]').click();self.settle(page)
            self.assertTrue(page.evaluate("JPRail.state.stationLabels.pinSymbols.some(p=>p.name==='熱海'&&p.junction)"))
            self.assertNotIn('熱海',page.evaluate('JPRail.state.stationLabels.boundaryNames'))
            page.locator('[data-pass="kintetsu1"]').click();self.settle(page)
            self.assertEqual(page.evaluate('JPRail.state.companyStations.length'),0)
            page.locator('[data-pass="seishun18"]').click();self.settle(page)
            self.assertFalse(page.evaluate("JPRail.state.displayed.some(f=>f.properties.kind==='1'||f.properties.name==='海峡線'||f.properties.operator==='道南いさりび鉄道')"))
            self.assertIn('熱海',page.evaluate('JPRail.state.companyStations.map(p=>p.name)'))
            self.assertNotIn('東京',page.evaluate('JPRail.state.companyStations.map(p=>p.name)'),'Tokyo interface in this atlas is Shinkansen only')
            self.assertIn('¥10,000',page.locator('.price-section').inner_text())
            self.assertIn('¥12,050',page.locator('.price-section').inner_text())
            page.locator('#startDate').fill('2026-11-13');page.locator('#startDate').dispatch_event('change')
            self.assertIn('不在已公布季节',page.locator('#dateResult').inner_text())
            page.locator('#startDate').fill('2026-12-11');page.locator('#startDate').dispatch_event('change')
            self.assertNotIn('不在已公布季节',page.locator('#dateResult').inner_text())
        finally:context.close()

    def test_all_company_boundaries_use_one_solid_diamond(self):
        context,page=self.page(viewport={'width':1600,'height':1040},reduced_motion='reduce')
        try:
            # Capture actual Canvas stroke commands, including line dashes;
            # metadata alone would miss the old extra dashed outer circle.
            page.add_init_script(r'''(() => {
              const proto=CanvasRenderingContext2D.prototype;
              for(const method of ['beginPath','moveTo','lineTo','arc','stroke']){
                const original=proto[method];
                proto[method]=function(...args){
                  if(this.canvas.classList.contains('station-label-canvas')){
                    if(method==='beginPath')this.symbolPath=[];
                    else if(method==='stroke'){
                      (this.canvas.symbolInk||=[]).push({path:this.symbolPath||[],dash:this.getLineDash(),color:this.strokeStyle,width:this.lineWidth});
                    }else (this.symbolPath||=[]).push([method,...args]);
                  }
                  return original.apply(this,args);
                };
              }
              const d=Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype,'width');
              Object.defineProperty(HTMLCanvasElement.prototype,'width',{...d,set(v){this.symbolInk=[];d.set.call(this,v);}});
            })();''')
            self.load(page);page.locator('#showEnded').check()
            def inspect():
                self.settle(page)
                result=page.evaluate(r'''()=>{
                  const summary=JPRail.state.stationLabels,ink=document.querySelector('.station-label-canvas').symbolInk||[],issues=[];
                  const near=(a,b)=>Math.abs(a-b)<.02;
                  const expected=JPRail.state.annotationStations.filter(p=>p.companyJunction||p.boundaryKind==='company'||p.role==='company');
                  let count=0;
                  for(const p of summary.pinSymbols.filter(p=>p.company||p.junction||p.role==='company')){
                    count++;
                    const corners=[[p.x,p.y-8.5],[p.x+8.5,p.y],[p.x,p.y+8.5],[p.x-8.5,p.y]];
                    const diamonds=ink.filter(i=>i.path.length===4&&i.path.every((v,j)=>v[0]===(j?'lineTo':'moveTo')&&near(v[1],corners[j][0])&&near(v[2],corners[j][1])));
                    const outer=ink.filter(i=>i.path.some(v=>v[0]==='arc'&&near(v[1],p.x)&&near(v[2],p.y)&&v[3]>3.5));
                    if(!p.diamond||diamonds.length!==1||diamonds[0].color!=='#116979'||diamonds[0].width!==1.5||diamonds[0].dash.length||outer.length||summary.majorNames.includes(p.name))issues.push(p.name);
                  }
                  const inView=expected.filter(p=>JPRail.map.getBounds().contains([p.station[1],p.station[2]]));
                  if(count!==inView.length)issues.push('missing company symbol');
                  return {count,issues};
                }''')
                self.assertEqual(result['issues'],[])
                return result['count']
            visits=inspect()
            ids=page.evaluate("JPRail.state.passes.filter(p=>p.group!=='地铁').map(p=>p.id)");self.assertEqual(len(ids),55)
            for id in ids:
                with self.subTest(pass_id=id):
                    page.locator('[data-pass="'+id+'"]').click();visits+=inspect()
            # Tatsuno is an explicit pass/company boundary absent from the
            # interface catalogue; it must use the same diamond as an internal
            # interface such as Minami-Otari on this cross-company pass.
            page.locator('[data-pass="hokuriku-arch"]').click();self.settle(page)
            pin=page.evaluate("JPRail.state.pinnedStations.find(p=>p.name==='辰野')")
            page.evaluate('(s)=>JPRail.camera.setView([s[1],s[2]],11)',pin['station']);visits+=inspect()
            self.assertTrue(page.evaluate("JPRail.state.stationLabels.pinSymbols.some(p=>p.name==='辰野'&&p.company&&!p.junction&&p.diamond)"))
            page.locator('[data-pass="hokuriku"]').click();self.settle(page)
            pin=page.evaluate("JPRail.state.pinnedStations.find(p=>p.name==='黒部宇奈月温泉')")
            page.evaluate('(s)=>JPRail.camera.setView([s[1],s[2]],11)',pin['station']);visits+=inspect()
            self.assertTrue(page.evaluate("JPRail.state.stationLabels.pinSymbols.some(p=>p.name==='黒部宇奈月温泉'&&p.role==='boundary'&&!p.diamond)"))
            self.assertEqual(page.locator('.boundary-swatch.company').count(),0)
            self.assertIn('所有局界统一使用蓝色菱形',page.locator('.company-boundary-note').inner_text())
            print('solid company diamonds:',visits,'actual symbols across all 55 products',flush=True)
        finally:context.close()

    def test_all_lines_restores_routes_without_moving_the_map(self):
        for width,height in [(1440,900),(390,844)]:
            with self.subTest(viewport=(width,height)):
                context,page=self.page(viewport={'width':width,'height':height})
                try:
                    self.load(page)
                    initial=page.evaluate('''()=>({size:JPRail.map.getSize(),routes:JPRail.state.displayed.map(f=>f.properties.operator+'|'+f.properties.name).sort()})''')
                    def view():
                        return page.evaluate('()=>({center:JPRail.map.getCenter(),zoom:JPRail.map.getZoom()})')
                    def check_view(before):
                        self.assertEqual(view()['zoom'],before['zoom'])
                        for axis in ('lat','lng'):
                            self.assertAlmostEqual(view()['center'][axis],before['center'][axis],places=8)

                    self.assertEqual(page.locator('#resetView').inner_text(),'全部线路')
                    page.locator('#railGrade').select_option('branch')
                    choose_operators(page,'京王電鉄');self.settle(page)
                    page.locator('#stationSearch').fill('京都')
                    page.locator('[data-station]').first.click();self.settle(page)
                    page.evaluate('JPRail.camera.zoomBy(.25)');self.settle(page)
                    before=view()
                    self.assertEqual(before['zoom'],13.25)
                    page.locator('#resetView').click();self.settle(page)
                    check_view(before)
                    self.assertIsNone(page.evaluate('JPRail.state.selected'))
                    self.assertIsNone(page.evaluate('JPRail.state.active'))
                    self.assertFalse(page.locator('#detailPanel').is_visible())
                    self.assertEqual(page.locator('#railGrade').input_value(),'')
                    self.assertEqual(page.locator('#railOperator').input_value(),'')
                    self.assertEqual(page.locator('#stationSearch').input_value(),'')
                    page.locator('.leaflet-popup').wait_for(state='detached')
                    self.assertFalse(page.locator('#infrastructure').is_disabled())
                    self.assertFalse(page.locator('#infrastructure').is_checked())
                    self.assertEqual(page.evaluate('JPRail.state.pinnedStations.length'),0)
                    self.assertEqual(page.evaluate('JPRail.state.boundaryMarkers.getLayers().length'),page.evaluate('JPRail.state.companyStations.length'))
                    self.assertTrue(page.evaluate('''()=>['pass','passes','grade','operator','line','metro'].every(k=>!new URL(location.href).searchParams.has(k))'''))
                    self.assertEqual(page.evaluate("JPRail.state.displayed.map(f=>f.properties.operator+'|'+f.properties.name).sort()"),initial['routes'])
                    self.assertEqual(page.evaluate('JPRail.map.getSize()'),initial['size'])

                    page.locator('[data-pass="subway-tokyo-tourist"]').click()
                    page.evaluate('JPRail.camera.setView([35.6947,139.7242],12.75)')
                    self.settle(page)
                    page.locator('#showSubway').uncheck()
                    before=view()
                    self.assertTrue(page.locator('#detailPanel').is_visible())
                    if width>960:
                        self.assertLess(page.evaluate('JPRail.map.getSize().x'),initial['size']['x'])
                    page.locator('#closeDetail').click();self.settle(page)
                    check_view(before)
                    self.assertIsNone(page.evaluate('JPRail.state.selected'))
                    self.assertFalse(page.evaluate("new URL(location.href).searchParams.has('pass')"))
                    self.assertTrue(page.locator('#showSubway').is_checked())
                    self.assertFalse(page.locator('#detailPanel').is_visible())
                    self.assertEqual(page.evaluate('JPRail.map.getSize()'),initial['size'])
                    self.assertEqual(page.evaluate("JPRail.state.displayed.map(f=>f.properties.operator+'|'+f.properties.name).sort()"),initial['routes'])

                    # Restoring the atlas from facility mode also keeps the view.
                    page.locator('#infrastructure').check()
                    page.locator('#resetView').click();self.settle(page)
                    self.assertFalse(page.locator('#infrastructure').is_checked())
                    page.wait_for_timeout(250)
                    check_view(before)
                finally:context.close()

    def test_endpoint_rings_stay_concentric_during_zoom_and_pan(self):
        context,page=self.page(viewport={'width':1440,'height':960})
        try:
            page.add_init_script(RING_INK_PROBE)
            self.load(page,'?pass=hokuriku')
            total=0;largest=0
            for name in ['黒部宇奈月温泉','九頭竜湖','三国港']:
                pin=page.evaluate('(n)=>JPRail.state.pinnedStations.find(p=>p.name===n)',name)
                radius=6.5 if pin['role']=='boundary' else 4.5
                page.evaluate('(s)=>JPRail.camera.setView([s[1],s[2]],11)',pin['station']);self.settle(page)
                for delta in [-140,100,-80]:
                    frames=page.evaluate(RING_FRAMES,{'station':pin['station'],'radius':radius,'delta':delta})
                    self.assertGreaterEqual(len(frames),3,(name,delta))
                    self.assertTrue(all(f['sameCanvas'] for f in frames),(name,delta,'rings must share their real paint transform'))
                    drift=max(f['drift'] for f in frames);largest=max(largest,drift);total+=len(frames)
                    self.assertLess(drift,.5,(name,delta))
                    self.assertLess(max(f['positionError'] for f in frames),2.5,(name,delta))
                # The standard button and a real drag preserve the same pairing.
                page.get_by_role('button',name='放大',exact=True).click();self.settle(page)
                b=page.locator('#map').bounding_box();x=b['x']+b['width']/2;y=b['y']+b['height']/2
                page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+25,y+20,steps=5);page.mouse.up();self.settle(page)
                frames=page.evaluate(RING_FRAMES,{'station':pin['station'],'radius':radius,'delta':0})
                self.assertTrue(frames);self.assertLess(max(f['drift'] for f in frames),.5)
            self.assertTrue(page.evaluate('JPRail.state.boundaryMarkers.getLayers().every(l=>l.options.stroke===false&&l.options.fillOpacity===0)'))
            print('endpoint ring frames:',total,'max offset:',round(largest,6),flush=True)
        finally:context.close()

    def test_chromium_pinch_has_larger_gain_without_replaying_input(self):
        context,page=self.page(viewport={'width':1440,'height':900})
        try:
            self.load(page)
            page.evaluate("() => {window.events={start:0,end:0};JPRail.map.on('zoomstart',()=>events.start++);JPRail.map.on('zoomend',()=>events.end++);}")
            def gesture(ctrl,values):
                page.evaluate('''([ctrl,values])=>new Promise(resolve=>{
                  JPRail.camera.setView([36,136],8);events={start:0,end:0};const el=document.getElementById('map'),b=el.getBoundingClientRect();
                  window.cancelled=[];values.forEach((deltaY,i)=>setTimeout(()=>{const e=new WheelEvent('wheel',{ctrlKey:ctrl,deltaY,clientX:b.x+b.width*.6,clientY:b.y+b.height*.6,bubbles:true,cancelable:true});el.dispatchEvent(e);cancelled.push(e.defaultPrevented);},i*20));setTimeout(resolve,values.length*20);
                })''',[ctrl,values]);self.settle(page)
                self.assertTrue(page.evaluate('cancelled.every(Boolean)'))
                zoom=page.evaluate('JPRail.map.getZoom()');page.wait_for_timeout(250);self.assertEqual(page.evaluate('JPRail.map.getZoom()'),zoom)
                self.assertEqual(page.evaluate('events'),{'start':1,'end':1})
                return zoom-8
            ordinary=gesture(False,[-10]*8);pinch=gesture(True,[-10]*8)
            self.assertAlmostEqual(ordinary,.1,places=6);self.assertAlmostEqual(pinch,.8,places=6)
            self.assertAlmostEqual(pinch/ordinary,8,places=6)
            self.assertAlmostEqual(gesture(True,[-20,-10,-5,5,10,20]),0,places=6)
            self.assertAlmostEqual(gesture(True,[-12,-8,-4,-2,-1]),.27,places=6)
            page.evaluate('JPRail.camera.setView([36,136],17.95)')
            box=page.locator('#map').bounding_box();page.mouse.move(box['x']+box['width']*.5,box['y']+box['height']*.5)
            page.evaluate("document.getElementById('map').dispatchEvent(new WheelEvent('wheel',{ctrlKey:true,deltaY:-100,bubbles:true,cancelable:true}))")
            self.settle(page);self.assertEqual(page.evaluate('JPRail.map.getZoom()'),18)
            page.evaluate("() => {JPRail.camera.setView([36,136],8);events={start:0,end:0};window.nativeInputs=[];document.getElementById('map').addEventListener('wheel',e=>nativeInputs.push({ctrl:e.ctrlKey,dy:e.deltaY,prevented:e.defaultPrevented}));}")
            box=page.locator('#map').bounding_box()
            context.new_cdp_session(page).send('Input.synthesizePinchGesture',{'x':box['x']+box['width']*.6,'y':box['y']+box['height']*.6,'scaleFactor':1.5,'relativeSpeed':400,'gestureSourceType':'mouse'})
            self.settle(page);inputs=page.evaluate('nativeInputs')
            self.assertGreater(len(inputs),0)
            self.assertTrue(all(e['ctrl'] and e['prevented'] for e in inputs))
            self.assertAlmostEqual(page.evaluate('JPRail.map.getZoom()-8'),-sum(e['dy'] for e in inputs)/100,places=5)
            self.assertEqual(page.evaluate('events'),{'start':1,'end':1})
            self.assertEqual(page.evaluate('visualViewport.scale'),1)
        finally:context.close()

    def test_native_desktop_gesture_uses_scale_once(self):
        context,page=self.page(viewport={'width':1440,'height':900})
        try:
            # Emulate Safari's desktop event capability, not its UA string.
            page.add_init_script("window.ongesturestart=null;Object.defineProperty(navigator,'maxTouchPoints',{get:()=>0});")
            self.load(page)
            page.evaluate('''() => new Promise(resolve=>{
              JPRail.camera.setView([36,136],8);const el=document.getElementById('map'),b=el.getBoundingClientRect();
              const send=(type,scale)=>{const e=new Event(type,{bubbles:true,cancelable:true});Object.assign(e,{scale,clientX:b.x+b.width*.6,clientY:b.y+b.height*.6});el.dispatchEvent(e);};
              send('gesturestart',1);[1.1,1.3,1.2,1.5].forEach((scale,i)=>setTimeout(()=>{send('gesturechange',scale);el.dispatchEvent(new WheelEvent('wheel',{ctrlKey:true,deltaY:-20,bubbles:true,cancelable:true}));},i*25));setTimeout(()=>{send('gestureend',1.5);resolve()},110);
            })''');self.settle(page)
            self.assertAlmostEqual(page.evaluate('JPRail.map.getZoom()'),8+math.log2(1.5),places=6)
            z=page.evaluate('JPRail.map.getZoom()');page.wait_for_timeout(300);self.assertEqual(page.evaluate('JPRail.map.getZoom()'),z)
        finally:context.close()

    def test_desktop_map_gets_height_and_details_never_float_over_it(self):
        context,page=self.page(viewport={'width':1440,'height':900})
        try:
            self.load(page)
            for width,height in [(1440,900),(1680,1050),(1100,844),(961,700)]:
                with self.subTest(size=(width,height)):
                    page.set_viewport_size({'width':width,'height':height});page.locator('[data-pass="hokuriku"]').click();self.settle(page)
                    m=page.locator('.map-frame').bounding_box();d=page.locator('#detailPanel').bounding_box()
                    self.assertLessEqual(page.locator('.masthead').bounding_box()['height'],72)
                    self.assertLessEqual(page.locator('.station-density').bounding_box()['height'],15)
                    self.assertLessEqual(page.locator('.precision-note').bounding_box()['height'],20)
                    self.assertGreaterEqual(m['height'],height-260)
                    self.assertLessEqual(m['x']+m['width'],d['x']+1)
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollHeight-innerHeight'),1)
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth-innerWidth'),1)
                    page.locator('#closeDetail').click();self.settle(page)
                    self.assertFalse(page.locator('#detailPanel').is_visible())
        finally:context.close()

    def test_mobile_scroll_keeps_map_size_and_camera_until_rotation(self):
        context,page=self.page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
        try:
            self.load(page)
            page.wait_for_function('!!JPRail.streets.getMap()')
            self.settle(page)
            page.evaluate('''()=>{
                const m=JPRail.map;
                window.layoutEvents=[];
                JPRail.streets.getMap().on('resize',()=>layoutEvents.push('basemap'));
                m.on('resize zoomstart',e=>layoutEvents.push(e.type));
                window.layoutView=()=>[m.getSize(),m.getCenter(),m.getZoom(),m.getContainer().clientHeight];
            }''')
            before=page.evaluate('layoutView()')
            for i,h in enumerate([825,800,775,760,780,805,826,844]):
                page.evaluate('y=>scrollTo(0,y)',(i if i<4 else 8-i)*40)
                page.set_viewport_size({'width':390,'height':h})
                self.settle(page)
                self.assertEqual(page.evaluate('layoutView()'),before)
            self.assertEqual(page.evaluate('layoutEvents'),[])
            page.set_viewport_size({'width':844,'height':390})
            page.wait_for_function('layoutView()[0].x>700 && layoutView()[0].y<=320')
            page.locator('#fullMap').click()
            self.settle(page)
            self.assertEqual(page.evaluate('layoutView()[0].y'),390)
            page.locator('#fullMap').click()
            self.settle(page)
            self.assertLessEqual(page.evaluate('layoutView()[0].y'),320)
        finally:context.close()

    def test_mobile_details_are_below_map_and_selection_returns_to_map(self):
        context,page=self.page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,device_scale_factor=1)
        try:
            self.load(page)
            for width,height in [(320,640),(390,844),(768,1024),(844,390),(960,700)]:
                with self.subTest(size=(width,height)):
                    page.set_viewport_size({'width':width,'height':height});self.settle(page)
                    before=page.locator('.map-frame').bounding_box()['height']
                    page.locator('[data-pass="hokuriku"]').click();self.settle(page)
                    m=page.locator('.map-frame').bounding_box();d=page.locator('#detailPanel').bounding_box();cat=page.locator('.catalog').bounding_box()
                    self.assertAlmostEqual(m['height'],before,delta=1)
                    self.assertLessEqual(abs(m['y']),2)
                    self.assertGreaterEqual(d['y'],m['y']+m['height'])
                    self.assertLessEqual(d['y']+d['height'],cat['y']+1)
                    self.assertLessEqual(d['height'],height*.5+1)
                    self.assertEqual(page.locator('#detailPanel').evaluate('(e)=>getComputedStyle(e).position'),'static')
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth-innerWidth'),1)
                    # The centre of the map remains a map hit target, not the
                    # description sheet, on portrait and landscape phones.
                    self.assertTrue(page.evaluate('''() => {const b=document.getElementById('map').getBoundingClientRect(),e=document.elementFromPoint(b.x+b.width*.5,b.y+Math.min(b.height*.5,innerHeight*.5));return !e.closest('#detailPanel')&&Boolean(e.closest('#map'));}'''))
                    page.locator('#closeDetail').click();self.settle(page);self.assertFalse(page.locator('#detailPanel').is_visible())
                    self.assertIsNone(page.evaluate('JPRail.state.selected'));page.locator('[data-pass="hokuriku"]').click();self.settle(page)
                    self.assertTrue(page.locator('#detailPanel').is_visible());page.locator('#clearSelection').click();self.settle(page)
            if os.environ.get('JPRAIL_REVIEW_IMAGE'):
                page.set_viewport_size({'width':390,'height':844});page.locator('[data-pass="hokuriku"]').click();self.settle(page);page.wait_for_timeout(600);page.screenshot(path=os.environ['JPRAIL_REVIEW_IMAGE'])
        finally:context.close()

if __name__=='__main__':unittest.main()
