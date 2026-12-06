// Deterministic browser-logic tests. Fixtures never enter production config.json.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function browser(iso = '2026-05-20T12:05:00+08:00', stored = null, storageBlocked = false, announcement = false) {
    let clock = Date.parse(iso);
    const elements = new Map(), listeners = {}, intervals = [];
    const document = {
        activeElement: null, hidden: false, body: { style: {} },
        addEventListener: (type, callback) => { listeners[type] = callback; },
        getElementById: id => {
            if (id.startsWith('update-') && !announcement) return null;
            if (!elements.has(id)) elements.set(id, element(id));
            return elements.get(id);
        },
        createElement: tag => element(tag),
        querySelectorAll: () => []
    };
    function element(id) {
        return { id, style: {}, textContent: '', hidden: false, isConnected: true,
            handlers: {}, children: [], classList: { remove() {} },
            addEventListener(type, callback) { this.handlers[type] = callback; },
            append(...children) { this.children.push(...children); },
            replaceChildren() { this.children = []; },
            removeAttribute(name) { delete this[name]; },
            querySelectorAll() { return []; },
            focus() { document.activeElement = this; }
        };
    }
    class TestDate extends Date {
        constructor(...args) { super(...(args.length ? args : [clock])); }
        static now() { return clock; }
    }
    const storage = new Map(stored ? [['shenzhen-thunder-mode-v1', stored]] : []);
    const context = vm.createContext({ RadarMaps: {display(config){ elements.set("map-snapshot", config); }}, Date: TestDate, Intl, AbortController, setTimeout, clearTimeout, document, window: { addEventListener() {} }, console,
        localStorage: {
            getItem(key) { if (storageBlocked) throw Error('blocked'); return storage.get(key); },
            setItem(key, value) { if (storageBlocked) throw Error('blocked'); storage.set(key, value); }
        },
        setInterval(fn, ms) { intervals.push({ fn, ms }); },
        fetch: async () => ({ ok: true, json: async () => context.fixture })
    });
    for (const file of ['weather-data.js', 'thunder.js', 'script.js'])
        vm.runInContext(fs.readFileSync(`assets/scripts/${file}`, 'utf8'), context);
    function snapshot() {
        const date = iso.slice(0, 10);
        return { LIVE_DATA: { t: '28°C', time: 'test' }, MANUAL_CONFIG: { low: '25°C' }, THUNDER_MONITOR_CONFIG: { default_mode: 'auto' },
            ALERT_CONFIG: { enabled: true, title: '测试深圳官方预警', message: '测试', image: '' },
            THUNDER_ALERT_CONFIG: { enabled: true, status: 'radar_nowcast', event_id: 'test',
                generated_at: `${date}T12:05:00+08:00`, valid_until: `${date}T12:49:00+08:00`,
                settings: { default_mode: 'auto' },
                notices: [{title: '福田区', district: '福田区', message: '预计回波到达街道代表点',
                    arrival_start: `${date}T13:07:00+08:00`, arrival_end: `${date}T13:32:00+08:00`}],
                radar: {observed_at: `${date}T12:00:00+08:00`} }
        };
    }
    context.fixture = snapshot();
    vm.runInContext('applyRuntimeConfig(mergeConfig(fixture))', context);
    return {
        run: code => vm.runInContext(code, context),
        el: id => document.getElementById(id), context, storage, intervals, listeners,
        advance(ms) { clock += ms; },
        async backendMode(value) {
            context.fixture.THUNDER_MONITOR_CONFIG.default_mode = value;
            context.fixture.THUNDER_ALERT_CONFIG.settings.default_mode = value;
            context.fixture.THUNDER_ALERT_CONFIG.enabled = value !== 'off';
            await vm.runInContext('refreshPageConfig()', context);
        }
    };
}

(async () => {
    const notice = browser(undefined, null, false, true);
    await notice.run('initPage()');
    assert.equal(notice.el('update-overlay').style.display, 'flex');
    assert.equal(notice.el('thunder-overlay').style.display, 'none');
    assert.equal(notice.el('alert-overlay').style.display, 'none');
    await notice.backendMode('on');
    assert.equal(notice.el('update-overlay').style.display, 'flex', 'weather refresh must not jump past the announcement');
    assert.equal(notice.el('thunder-overlay').style.display, 'none');
    notice.run('closeUpdateAnnouncement()');
    assert.equal(notice.el('update-overlay').style.display, 'none');
    assert.equal(notice.el('thunder-overlay').style.display, 'flex');
    notice.run('closeThunderAlert()');
    assert.equal(notice.el('alert-overlay').style.display, 'flex');
    notice.run('checkAndShowAlert()');
    assert.equal(notice.el('update-overlay').style.display, 'none', 'a dismissed announcement does not reopen within this visit');
    const b = browser();
    await b.run('initPage()');
    assert.equal(b.el('thunder-overlay').style.display, 'flex');
    assert.equal(b.el('alert-overlay').style.display, 'none');
    assert.equal(b.el('thunder-evidence').children[1].textContent, '预计回波到达街道代表点');
    assert.equal(b.el('map-snapshot').status, 'radar_nowcast');
    b.run('closeThunderAlert()');
    assert.equal(b.el('alert-overlay').style.display, 'flex');
    await b.run('refreshPageConfig()');
    assert.equal(b.el('thunder-overlay').style.display, 'none', 'same snapshot must not reopen');
    await b.backendMode('off');
    assert.equal(b.run('ThunderAlerts.valid()'), false);
    assert.equal(b.el('alert-overlay').style.display, 'flex');
    assert.equal(b.storage.size, 0, 'backend changes never write browser preferences');
    await b.backendMode('on');
    assert.equal(b.el('thunder-overlay').style.display, 'flex');
    b.advance(44 * 60000);
    b.intervals.find(timer => timer.ms === 1000).fn();
    assert.equal(b.el('thunder-overlay').style.display, 'none');
    assert.equal(b.el('alert-overlay').style.display, 'flex');

    const lead = browser();
    lead.run('checkAndShowAlert()');
    assert.match(lead.el('thunder-evidence').children[0].textContent, /提前一小时/);
    lead.advance(3 * 60000);
    lead.run('ThunderAlerts.refreshRadar()');
    assert.match(lead.el('thunder-evidence').children[0].textContent, /临近降水/);
    lead.context.fixture.THUNDER_ALERT_CONFIG.radar = {};
    lead.run('applyRuntimeConfig(mergeConfig(fixture))');
    assert.equal(lead.run('ThunderAlerts.valid()'), false);
    const october = browser('2026-10-12T12:05:00+08:00', 'on');
    october.run('checkAndShowAlert()');
    assert.equal(october.run('ThunderAlerts.valid()'), true);
    await october.backendMode('on');
    assert.equal(october.run('ThunderAlerts.valid()'), true);
    october.advance(3600000);
    assert.equal(october.run('ThunderAlerts.show()'), false, 'backend ON cannot revive expired data');
    assert.equal(browser(undefined, 'off').run('ThunderAlerts.valid()'), true, 'old local OFF must not override global AUTO');
    const legacy = browser(undefined, 'on');
    await legacy.backendMode('off');
    assert.equal(legacy.run('ThunderAlerts.valid()'), false, 'old local ON must not override global OFF');
    // Even a stale/inconsistent enabled flag cannot override the authoritative mode.
    legacy.context.fixture.THUNDER_ALERT_CONFIG.enabled = true;
    legacy.context.fixture.THUNDER_ALERT_CONFIG.settings.default_mode = 'on';
    legacy.run('applyRuntimeConfig(mergeConfig(fixture))');
    assert.equal(legacy.run('ThunderAlerts.valid()'), false);
    const blocked = browser(undefined, null, true);
    assert.equal(blocked.run('ThunderAlerts.valid()'), true, 'storage is no longer used');
    await blocked.backendMode('off');
    assert.equal(blocked.run('ThunderAlerts.valid()'), false);
    const stale = browser(); stale.advance(46 * 60000);
    assert.equal(stale.run('ThunderAlerts.valid()'), false);
    const future = browser(); future.context.fixture.THUNDER_ALERT_CONFIG.generated_at = '2026-05-20T13:00:00+08:00';
    future.run('applyRuntimeConfig(mergeConfig(fixture))');
    assert.equal(future.run('ThunderAlerts.valid()'), false);

    const radar = browser();
    radar.run('checkAndShowAlert()');
    radar.context.fixture.THUNDER_ALERT_CONFIG.radar = {
        image: 'https://www.hko.gov.hk/wxinfo/radars/R4_GIS_rad_256/test.PNG', observed_at: '2026-05-20T12:00:00+08:00' };
    radar.run('applyRuntimeConfig(mergeConfig(fixture))');
    assert.equal(radar.el('map-snapshot').radar.image, 'https://www.hko.gov.hk/wxinfo/radars/R4_GIS_rad_256/test.PNG');
    radar.context.fixture.THUNDER_ALERT_CONFIG.radar.image = 'https://www.hko.gov.hk/wxinfo/radars/R4_GIS_rad_256/new.PNG';
    radar.run('applyRuntimeConfig(mergeConfig(fixture))');
    assert.equal(radar.el('map-snapshot').radar.image, 'https://www.hko.gov.hk/wxinfo/radars/R4_GIS_rad_256/new.PNG', 'visible radar refreshes without reopening event');

    assert.equal(fs.readFileSync('index.html', 'utf8').includes('thunder-control'), false);
    assert.equal(fs.readFileSync('assets/scripts/thunder.js', 'utf8').includes('localStorage'), false);
    console.log('PASS: backend-only global modes, no browser controls/overrides, popup order, precipitation evidence, expiry, freshness and radar.');
})().catch(error => { console.error(error); process.exitCode = 1; });
