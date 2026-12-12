// Optional end-to-end visual check: requires Playwright and Chromium.
// Serves files via intercepted requests, with an isolated synthetic warning.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

(async () => {
    const browser = await chromium.launch({ headless: true,
        ...(process.env.TEST_BROWSER_CHANNEL ? { channel: process.env.TEST_BROWSER_CHANNEL } : {}) });
    try {
        const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
        await context.addInitScript(() => localStorage.setItem('shenzhen-thunder-mode-v1', 'off'));
        const page = await context.newPage();
        const errors = [];
        page.on('pageerror', error => errors.push(error.message));
        await page.clock.install({ time: new Date('2026-05-20T12:05:00+08:00') });
        const fixture = JSON.parse(fs.readFileSync('config.json', 'utf8'));
        fixture.THUNDER_MONITOR_CONFIG.default_mode = 'auto';
        fixture.ALERT_CONFIG = { enabled: true, title: '测试 · 深圳官方预警', message: '浏览器隔离测试，不是真实预警', image: '' };
        fixture.THUNDER_ALERT_CONFIG = {
            enabled: true, status: 'radar_nowcast', event_id: 'test-browser',
            generated_at: '2026-05-20T12:05:00+08:00', valid_until: '2026-05-20T12:49:00+08:00',
            settings: fixture.THUNDER_MONITOR_CONFIG,
            notices: [{ district: '福田区', title: '福田区降水提醒', message: '隔离测试 · 回波预计移入',
                arrival_start: '2026-05-20T13:10:00+08:00', arrival_end: '2026-05-20T13:30:00+08:00' },
                { district: '南山区', echo_color: 'red', message: '红波预计 12:40–12:50 移入。',
                    arrival_start: '2026-05-20T12:40:00+08:00', arrival_end: '2026-05-20T12:50:00+08:00' }],
            radar: { observed_at: '2026-05-20T12:00:00+08:00', product: 'ASCN', image_size: [990,959], image_view: [579,171,294,294],
                km_pixel: 1.36, system_vectors: [{
                    x:720,y:320,vx:.3,vy:-.2,speed:29.4,type:'多单体回波',cells:3,box:[690,300,60,40],
                    outline:[[692,320],[744,298],[752,319],[700,341]],arrow:[754,306,763,300]
                }],
                core_vectors: [
                    {x:640,y:320,vx:0,vy:-.25,speed:20.4,type:'强回波核心',footprint:[630,315,20,10]},
                    {x:751,y:300,vx:.2,vy:-.2,speed:23.1},
                    {arrow:[590,184,583,170],speed:77.7},
                    {arrow:[594,340,580,340],speed:81.1},
                    {arrow:[856,370,875,370],speed:82.2},
                    {arrow:[804,445,804,466],speed:83.3},
                    {arrow:[832,452,860,452],speed:37.2}
                ],
                image: 'https://image.nmc.cn/product/test.PNG',
                districts: ['福田区', '南山区', '罗湖区', '龙华区', '宝安区'],
                district_motion: {
                    yellow: {current: {'南山区':135,'龙华区':270}, forecast: {'福田区':45}},
                    red: {current: {'罗湖区':180}, forecast: {'南山区':0}}
                },
                wet_districts: ['南山区', '罗湖区', '龙华区'], red_wet: ['罗湖区'] }
        };
        const root = process.cwd();
        await page.route('**/*', async route => {
            const url = new URL(route.request().url());
            if (url.href === 'https://image.nmc.cn/product/test.PNG')
                return route.fulfill({path: path.resolve('favicon.ico')});
            if (url.origin !== 'http://127.0.0.1:14331') return route.abort();
            if (url.pathname === '/config.json') return route.fulfill({ json: fixture });
            if (url.pathname === '/assets/data/radar-latest.webp')
                return route.fulfill({path: path.resolve('favicon.ico')});
            const file = path.resolve(root, '.' + (url.pathname === '/' ? '/index.html' : url.pathname));
            if (!file.startsWith(root + path.sep) || !fs.existsSync(file)) return route.fulfill({ status: 404, body: '' });
            await route.fulfill({ path: file });
        });
        await page.goto('http://127.0.0.1:14331/');
        await page.locator('#update-overlay').waitFor({ state: 'visible' });
        assert.equal(await page.locator('#thunder-overlay').isVisible(), false);
        assert.equal(await page.locator('#alert-overlay').isVisible(), false);
        assert.ok(await page.locator('#update-title').innerText());
        await page.locator('.update-image-side img').evaluate(image => image.decode());
        assert.equal(await page.locator('#update-close').evaluate(element => element === document.activeElement), true);
        await page.keyboard.press('Tab');
        assert.equal(await page.locator('.update-modal a').first().evaluate(el => el === document.activeElement), true);
        await page.keyboard.press('Shift+Tab');
        assert.equal(await page.locator('#update-close').evaluate(el => el === document.activeElement), true);
        await page.locator('#update-close').click();
        await page.locator('#thunder-overlay').waitFor({ state: 'visible' });
        assert.equal(await page.locator('#thunder-mode, .thunder-control').count(), 0, 'no visitor switch');
        assert.match(await page.locator('#thunder-evidence').innerText(), /福田区 · 提前一小时以上/);
        assert.match(await page.locator('#thunder-evidence').innerText(), /南山区 · 红波/);
        assert.match(await page.locator('#thunder-evidence h3').first().innerText(), /南山区 · 红波/);
        assert.equal(await page.locator('#thunder-overlay .maps figure').count(), 2);
        await page.locator('#thunder-overlay #district-map path').first().waitFor();
        assert.equal(await page.locator('#basemap').isVisible(), false);
        assert.equal(await page.locator('#vectors').getAttribute('viewBox'), '579 171 294 294');
        assert.equal(await page.locator('#radar-raster').getAttribute('viewBox'), '579 171 294 294');
        assert.equal(await page.locator('#scan').getAttribute('width'), '990');
        const arrows = page.locator('#vectors line[marker-end]');
        assert.equal(await arrows.count(), 6);
        assert.equal(await arrows.filter({hasText:"23.1 km/h"}).count(), 0);
        const vector = speed => arrows.filter({hasText:speed+' km/h'}).evaluate(line =>
            ['x1','x2','y1','y2'].map(key => Number(line.getAttribute(key))));
        const coreArrow = await vector(20.4), groupArrow = await vector(29.4);
        assert.equal(coreArrow[0], coreArrow[1]);
        assert.equal(Number(coreArrow[2]), 311);
        assert.equal(Number(coreArrow[3]), 296);
        assert.ok(Number(groupArrow[0]) > 753 || Number(groupArrow[2]) < 297);
        assert.equal(groupArrow[1]-groupArrow[0], 18);
        assert.equal(groupArrow[3]-groupArrow[2], -12);
        for (const [speed,dx,dy] of [[77.7,-14,-28],[81.1,-28,0],[82.2,38,0],[83.3,0,42]]) {
            const [x1,x2,y1,y2]=await vector(speed);
            assert.equal(x2-x1,dx);
            assert.equal(y2-y1,dy);
        }
        assert.ok(await arrows.evaluateAll(lines => lines.every(line => line.getAttribute('stroke') === '#000')));
        assert.equal(await page.locator('#radar-arrow-head path').getAttribute('fill'), '#000');
        const frame = page.locator('#vectors polygon[stroke-dasharray]');
        assert.equal(await frame.count(), 1);
        assert.equal(await frame.getAttribute('stroke'), '#000');
        assert.equal(await frame.getAttribute('points'), '692,320 744,298 752,319 700,341');
        assert.equal(await page.locator('#vectors .radar-speed').count(), 6);
        assert.ok(await page.locator('#vectors').evaluate(overlay => {
            const {x, y, width, height} = overlay.viewBox.baseVal;
            return [...overlay.querySelectorAll('.radar-speed, line')].every(node => {
                const box = node.getBBox(), padding = node.tagName === 'line' ? 6 : 1;
                return box.x - padding >= x && box.y - padding >= y &&
                    box.x + box.width + padding <= x + width && box.y + box.height + padding <= y + height;
            });
        }), 'arrows and speed labels remain inside the radar crop');
        assert.ok(await page.locator('#vectors').evaluate(overlay => {
            const arrows = [...overlay.querySelectorAll('line')].map(line => line.getBBox());
            return [...overlay.querySelectorAll('.radar-speed')].every(label => {
                const text = label.getBBox();
                return arrows.every(arrow => text.x - 1 >= arrow.x + arrow.width + 6 ||
                    text.x + text.width + 1 <= arrow.x - 6 ||
                    text.y - 1 >= arrow.y + arrow.height + 6 ||
                    text.y + text.height + 1 <= arrow.y - 6);
            });
        }), 'speed labels and their outlines avoid all arrow shafts and heads');
        assert.equal(await page.locator('#vectors text').filter({hasText:'40 km/h'}).count(), 0);
        assert.equal(await page.locator('#vectors text, #vectors title').filter({hasText:/多单体回波|强回波核心/}).count(), 0);
        const district = name => page.locator('#district-map path[role="button"][aria-label^="'+name+' ·"]');
        for (const [name, color, forecast] of [
            ['福田区', '#d3a52c', true], ['南山区', '#c53849', true], ['罗湖区', '#c53849', false],
            ['龙华区', '#d3a52c', false], ['宝安区', '#456878', false], ['盐田区', '#505964', false]
        ]) {
            assert.equal(await district(name).getAttribute('fill'), color);
            assert.equal(await district(name).getAttribute('stroke-dasharray'), forecast ? '4 2' : null);
        }
        const islands = page.locator('#district-map path[data-offshore]');
        assert.equal(await islands.count(), 4);
        assert.ok(await islands.evaluateAll(paths => paths.every(p =>
            p.getAttribute('fill') === '#456878' && !p.hasAttribute('stroke-dasharray') &&
            !p.hasAttribute('role') && p.getAttribute('aria-hidden') === 'true')));
        await district('南山区').focus();
        const impact = name => page.locator('#district-map .district-impact[data-district="'+name+'"]');
        assert.equal(await impact('南山区').textContent(), '预计 40 分钟后受影响');
        assert.equal(await impact('福田区').textContent(), '预计 70 分钟后受影响');
        assert.equal(await impact('罗湖区').textContent(), '影响中');
        assert.equal(await impact('龙华区').textContent(), '影响中');
        assert.equal(await impact('宝安区').textContent(), '');
        const arrow = name => page.locator('#district-map .district-motion[data-district="'+name+'"]');
        for (const [name, bearing] of [['福田区',45],['南山区',0],['罗湖区',180],['龙华区',270]]) {
            assert.equal(await arrow(name).isVisible(), true);
            assert.ok((await arrow(name).getAttribute('transform')).endsWith('rotate('+bearing+')'));
        }
        assert.equal(await arrow('宝安区').isVisible(), false);
        assert.equal(await arrow('盐田区').isVisible(), false);
        assert.match(await page.locator('#district-detail').innerText(), /红波 · 预计 40 分钟后受影响.*黄波影响中/);
        assert.equal(await impact('罗湖区').evaluate(node=>getComputedStyle(node).fontWeight), '900');
        assert.equal(await impact('南山区').evaluate(node=>getComputedStyle(node).fontWeight), '600');
        assert.match(await page.locator('#district-detail').innerText(), /风暴向北移动/);
        assert.equal(await page.locator('#nowcast-status').count(), 0);
        assert.equal(await page.getByRole('link', {name:'预报',exact:true}).getAttribute('href'), 'forecast.html');
        await page.setViewportSize({ width: 390, height: 844 });
        await page.reload();
        await page.locator('#update-overlay').waitFor({ state: 'visible' });
        assert.equal(await page.locator('.update-modal').evaluate(el => {const r=el.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight&&el.scrollWidth<=el.clientWidth;}),true);
        await page.keyboard.press('Escape');
        await page.locator('#thunder-overlay').waitFor({ state: 'visible' });
        await page.clock.runFor(1000);
        const fits = await page.locator('.thunder-modal').evaluate(el => {
            const rect = el.getBoundingClientRect();
            return rect.left >= 0 && rect.right <= innerWidth && rect.bottom <= innerHeight
                && el.scrollWidth <= el.clientWidth;
        });
        assert.equal(fits, true, 'thunder modal must fit the mobile viewport');
        await page.locator('#thunder-close').click();
        assert.equal(await page.locator('#alert-overlay').isVisible(), true);
        await page.getByRole('button', { name: '我知道了 (点击关闭)' }).click();
        fixture.THUNDER_MONITOR_CONFIG.default_mode = 'off';
        fixture.THUNDER_ALERT_CONFIG.enabled = false;
        await page.evaluate(() => refreshPageConfig());
        assert.equal(await page.locator('#thunder-overlay').isVisible(), false);
        assert.equal(await page.locator('#alert-overlay').isVisible(), true);
        await page.getByRole('button', { name: '我知道了 (点击关闭)' }).click();
        fixture.THUNDER_MONITOR_CONFIG.default_mode = 'on';
        fixture.THUNDER_ALERT_CONFIG.enabled = true;
        await page.evaluate(() => refreshPageConfig());
        assert.equal(await page.locator('#thunder-overlay').isVisible(), true);
        await page.clock.runFor(14 * 60000);
        assert.equal(await page.locator('#thunder-overlay').isVisible(), true);
        assert.match(await page.locator('#thunder-evidence').innerText(), /福田区 · 临近降水/);
        assert.equal(await impact('南山区').textContent(), '预计 40 分钟后受影响');
        await page.clock.runFor(30 * 60000);
        assert.equal(await page.locator('#thunder-overlay').isVisible(), false);
        assert.equal(await page.locator('#alert-overlay').isVisible(), true);

        const lastAnalysis=fixture.THUNDER_ALERT_CONFIG;
        lastAnalysis.radar.display_image='assets/data/radar-latest.webp';
        fixture.THUNDER_ALERT_CONFIG={status:'source_error',radar:{},last_analysis:lastAnalysis};
        await page.clock.fastForward(48*3600000);
        await page.goto('http://127.0.0.1:14331/nowcast.html');
        await page.locator('#radar-raster').waitFor({state:'visible'});
        await page.locator('#district-map path').first().waitFor();
        assert.match(await page.locator('#analysis-status').innerText(), /上次分析时间.*12:05/);
        assert.match(await page.locator('#scan').getAttribute('href'), /^assets\/data\/radar-latest\.webp\?scan=/);
        assert.equal(await page.locator('#scan').getAttribute('x'),'579');
        assert.equal(await page.locator('#scan').getAttribute('width'),'294');
        assert.equal(await impact('南山区').textContent(), '预计 40 分钟后受影响');
        assert.match(await page.locator('#radar-maps figure:last-child figcaption').last().innerText(), /从雷达观测时刻起算/);
        assert.equal(await arrows.count(), 6);
        assert.equal(await arrows.filter({hasText:"23.1 km/h"}).count(), 0);
        lastAnalysis.radar.annotations = [
            {arrow:[590,205,615,183],label:[638,205],speed:'≈31 km/h',connector:null},
            {arrow:[615,233,642,215],label:[660,235],speed:'37 km/h',connector:null},
            {arrow:[675,255,702,235],label:[729,255],speed:'≈47 km/h',connector:null,uncertain:false},
            {arrow:null,label:[835,195],speed:'待定',connector:null,uncertain:true},
            {arrow:null,label:[706,325],speed:'≈0',connector:null}
        ];
        lastAnalysis.radar.annotation_callouts = [
            {number:1,point:[645,250],anchor:[645,250],speed:'≈29 km/h',direction:[1,0],uncertain:true}
        ];
        await page.reload();
        await arrows.first().waitFor();
        assert.equal(await arrows.filter({hasText:'≈31 km/h'}).getAttribute('stroke-dasharray'),'3 2');
        assert.equal(await arrows.filter({hasText:'37 km/h'}).getAttribute('stroke-dasharray'),null);
        assert.equal(await arrows.filter({hasText:'≈47 km/h'}).getAttribute('stroke-dasharray'),null);
        assert.equal(await page.locator('#radar-callouts').count(),0);
        assert.equal(await arrows.filter({hasText:'≈29 km/h'}).getAttribute('stroke-dasharray'),'3 2');
        for (const text of ['≈29 km/h','待定','≈0']) {
            const label=page.locator('#vectors text.radar-speed').filter({hasText:text});
            assert.equal(await label.count(),1);
            assert.ok(await label.evaluate(node=>{
                const b=node.getBBox(),v=node.ownerSVGElement.viewBox.baseVal;
                return v.x<b.x && v.y<b.y && b.x+b.width<v.x+v.width && b.y+b.height<v.y+v.height;
            }));
        }
        assert.deepEqual(errors, []);
        console.log('PASS: desktop/mobile layout, no visitor controls, old local preference ignored, backend modes, popup queue, lead classification and radar expiry; no page JS errors.');
    } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
