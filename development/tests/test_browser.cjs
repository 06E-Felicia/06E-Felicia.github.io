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
                arrival_start: '2026-05-20T13:10:00+08:00', arrival_end: '2026-05-20T13:30:00+08:00' }],
            radar: { observed_at: '2026-05-20T12:00:00+08:00', product: 'ASCN', image_size: [990,959], image_view: [579,171,294,294],
                km_pixel: 1.36, system_vectors: [{
                    x:720,y:320,vx:.3,vy:-.2,speed:29.4,type:'多单体回波',cells:3,box:[690,300,60,40]
                }],
                image: 'https://image.nmc.cn/product/test.PNG', districts: ['福田区'] }
        };
        const root = process.cwd();
        await page.route('**/*', async route => {
            const url = new URL(route.request().url());
            if (url.href === 'https://image.nmc.cn/product/test.PNG')
                return route.fulfill({path: path.resolve('favicon.ico')});
            if (url.origin !== 'http://127.0.0.1:14331') return route.abort();
            if (url.pathname === '/config.json') return route.fulfill({ json: fixture });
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
        assert.equal(await page.locator('#thunder-overlay .maps figure').count(), 2);
        await page.locator('#thunder-overlay #district-map path').first().waitFor();
        assert.equal(await page.locator('#basemap').isVisible(), false);
        assert.equal(await page.locator('#vectors').getAttribute('viewBox'), '579 171 294 294');
        assert.equal(await page.locator('#radar-raster').getAttribute('viewBox'), '579 171 294 294');
        assert.equal(await page.locator('#scan').getAttribute('width'), '990');
        assert.equal(await page.locator('#vectors line[marker-end]').getAttribute('x2'), '729');
        assert.equal(await page.locator('#vectors rect[stroke-dasharray]').count(), 1);
        assert.equal(await page.locator('#vectors text').filter({hasText:'多单体回波'}).count(), 1);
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
        await page.clock.runFor(30 * 60000);
        assert.equal(await page.locator('#thunder-overlay').isVisible(), false);
        assert.equal(await page.locator('#alert-overlay').isVisible(), true);
        assert.deepEqual(errors, []);
        console.log('PASS: desktop/mobile layout, no visitor controls, old local preference ignored, backend modes, popup queue, lead classification and radar expiry; no page JS errors.');
    } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
