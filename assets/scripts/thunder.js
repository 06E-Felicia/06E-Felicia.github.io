const ThunderAlerts = (() => {
    let config = {}, defaultMode = "auto", returnFocus = null;
    let failedRadarImage = "";
    const modes = ["auto", "on", "off"];
    const overlay = () => document.getElementById("thunder-overlay");
    const text = (id, value) => { document.getElementById(id).textContent = value; };
    const formatTime = value => new Intl.DateTimeFormat("zh-CN", {
        timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", hourCycle: "h23"
    }).format(new Date(value));
    function valid(now = new Date()) {
        const generated = Date.parse(config.generated_at), expiry = Date.parse(config.valid_until);
        const scan = Date.parse(config.radar?.observed_at);
        return scan <= now.getTime() && now.getTime() - scan < 25 * 60000
            && defaultMode !== "off" && config.status === "radar_nowcast" && config.enabled === true && Array.isArray(config.notices)
            && config.notices.some(n => n.district && Date.parse(n.arrival_end) > now.getTime())
            && generated <= now.getTime() && now.getTime() < expiry && now.getTime() - generated < 45 * 60000;
    }
    function renderStatus() {
        const element = document.getElementById("nowcast-status");
        if (!element) return;
        const totals = config.verification, details = document.getElementById("nowcast-verification");
        if (details) {
            details.hidden = !totals;
            if (totals) text("nowcast-scores", "60–120 分钟雷达回波检验 · "
                + totals.cases + " 个完整时段，分区命中 " + totals.hits + "、空报 " + totals.false_alarms
                + "、漏报 " + totals.misses + "。缺测跳过 " + totals.incomplete + " 个时段。"
                + (totals.hits ? "命中样本平均到时误差约 " + Math.round(totals.absolute_error_minutes / totals.hits) + " 分钟。" : ""));
        }
        const observed = config.radar?.observed_at, age = Date.now() - Date.parse(observed);
        if (defaultMode === "off") element.textContent = "雷达外推已关闭";
        else if (!(age >= 0 && age < 25 * 60000)) element.textContent = "雷达外推暂无新结果";
        else {
            const outcome = valid() ? (Object.keys(config.arrivals || {}).length ? "有回波预计移入" : "区内有强回波或持续降水信号") : config.status === "no_approaching_echo"
                ? "暂无符合条件的移入轨迹" : "等待下一次分析";
            element.textContent = formatTime(observed) + " 雷达外推 · " + outcome;
        }
    }
    function update(value, settings = {}) {
        config = value || {};
        const requestedMode = settings.default_mode ?? config.settings?.default_mode ?? "auto";
        defaultMode = modes.includes(requestedMode) ? requestedMode : "off";
        refreshRadar();
    }
    function hide() {
        overlay().style.display = "none";
        if (returnFocus?.isConnected) returnFocus.focus();
        returnFocus = null;
    }
    function renderNotices() {
        const evidence = document.getElementById("thunder-evidence");
        evidence.replaceChildren();
        for (const notice of config.notices) {
            if (notice.district && Date.parse(notice.arrival_end) <= Date.now()) continue;
            const heading = document.createElement("h3"), message = document.createElement("p");
            const minutesLeft = Math.floor((Date.parse(notice.arrival_start) - Date.now()) / 60000);
            heading.textContent = notice.district && Number.isFinite(minutesLeft)
                ? notice.district + (notice.core ? " · 强回波核心" : "") + (minutesLeft >= 60 ? " · 提前一小时以上" : " · 临近降水")
                : notice.title;
            message.textContent = notice.message;
            evidence.append(heading, message);
        }
        text("thunder-message", "更新时间 " + formatTime(config.generated_at) + "（北京时间）"
            + (config.status === "partial_data" ? " · 部分数据源暂不可用" : ""));
    }
    function show() {
        if (!valid()) { hide(); return false; }
        renderNotices();
        renderRadar();
        if (overlay().style.display !== "flex") returnFocus = document.activeElement;
        overlay().style.display = "flex";
        document.getElementById("thunder-close").focus();
        return true;
    }
    function renderRadar() {
        const image = document.getElementById("thunder-img"), radar = config.radar || {};
        const radarAge = Date.now() - Date.parse(radar.observed_at);
        const radarValid = typeof radar.image === "string" && radar.image.startsWith("https://www.hko.gov.hk/wxinfo/radars/R4_GIS_rad_256/")
            && radar.image !== failedRadarImage
            && Number.isFinite(radarAge) && radarAge >= -300000
            && radarAge <= 45 * 60000;
        image.hidden = !radarValid;
        image.onerror = () => { failedRadarImage = radar.image; image.hidden = true; text("thunder-radar-status", "雷达图片加载失败，请打开官方雷达页核验。"); };
        if (radarValid) { if (image.src !== radar.image) image.src = radar.image; }
        else image.removeAttribute("src");
        text("thunder-radar-status", radarValid ? `香港天文台雷达 · ${formatTime(radar.observed_at)}（最新成功获取时次）`
            : "最新雷达暂时不可用，请打开官方雷达页核验。");
    }
    function refreshRadar() {
        renderStatus();
        if (overlay().style.display === "flex" && valid()) {
            renderNotices();
            renderRadar();
        }
    }
    function expire() {
        if (overlay().style.display === "flex" && !valid()) { hide(); return true; }
        return false;
    }
    overlay().addEventListener("keydown", event => {
        if (event.key === "Escape") { event.preventDefault(); closeThunderAlert(); }
        if (event.key !== "Tab") return;
        const controls = [...overlay().querySelectorAll("a[href], button, summary")]
            .filter(element => element.getClientRects().length > 0);
        const first = controls[0], last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    });
    return { update, show, hide, valid, expire, refreshRadar };
})();
