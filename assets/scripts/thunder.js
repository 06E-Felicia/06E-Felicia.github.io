const ThunderAlerts = (() => {
    let config = {}, defaultMode = "auto", returnFocus = null;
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
        const scanExpiry = config.radar?.valid_until ? Date.parse(config.radar.valid_until) : scan + 25 * 60000;
        return scan <= now.getTime() && now.getTime() < scanExpiry
            && defaultMode !== "off" && config.status === "radar_nowcast" && config.enabled === true && Array.isArray(config.notices)
            && config.notices.some(n => n.district && Date.parse(n.arrival_end) > now.getTime())
            && generated <= now.getTime() && now.getTime() < expiry && now.getTime() - generated < 45 * 60000;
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
        const priority = notice => (notice.echo_color === "red" ? 4 : notice.echo_color === "yellow" ? 2 : 0)
            + Number(Boolean(notice.ongoing));
        const notices = [...config.notices].sort((a,b) => priority(b)-priority(a));
        for (const notice of notices) {
            if (notice.district && Date.parse(notice.arrival_end) <= Date.now()) continue;
            const heading = document.createElement("h3"), message = document.createElement("p");
            const minutesLeft = Math.floor((Date.parse(notice.arrival_start) - Date.now()) / 60000);
            const grade = notice.echo_color === "red" ? " · 红波"
                : notice.echo_color === "yellow" ? " · 黄波"
                : notice.core ? " · 强回波核心" : "";
            heading.textContent = notice.district && Number.isFinite(minutesLeft)
                ? notice.district + grade + (minutesLeft >= 60 ? " · 提前一小时以上" : " · 临近降水")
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
        RadarMaps.display(config);
        if (overlay().style.display !== "flex") returnFocus = document.activeElement;
        overlay().style.display = "flex";
        document.getElementById("thunder-close").focus();
        return true;
    }
    function refreshRadar() {
        if (overlay().style.display === "flex" && valid()) {
            renderNotices();
            RadarMaps.display(config);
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
