(() => {
    const get = id => document.getElementById(id);
    const time = value => new Intl.DateTimeFormat("zh-CN", {
        timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", hourCycle: "h23"
    }).format(value);
    let snapshot, busy = false, failed = false;
    function render() {
        const data = snapshot || {}, radar = data.radar || {};
        const scan = Date.parse(radar.observed_at), age = Date.now() - scan;
        const fresh = age >= 0 && age < 25 * 60000 && data.status !== "source_error" && data.status !== "disabled";
        get("analysis-status").textContent = data.status === "disabled" ? "后台监测已关闭"
            : !fresh ? "暂无有效雷达分析" : "后台分析有效 · 未来两小时"
                + (failed ? " · 刷新失败，正在显示最近快照" : "");
        get("scan-time").textContent = Number.isFinite(scan)
            ? "雷达观测 " + time(scan) + "（北京时间）" : "";
        const cards = [];
        if (fresh) for (const district of radar.districts || []) {
            const forecasts = data.notices?.filter(n => n.district === district && !n.ongoing
                && Date.parse(n.arrival_end) > Date.now() && Date.parse(data.valid_until) > Date.now()) || [];
            const coverage = radar.coverage?.[district];
            const card = document.createElement("article"), heading = document.createElement("h3"), line = document.createElement("p");
            heading.textContent = district;
            const facts = forecasts.map(n => n.message);
            if (coverage) facts.push(coverage);
            if (radar.core_wet?.includes(district)) facts.push("当前强回波核心覆盖");
            if (radar.arrival_basis?.[district]) facts.push("轨迹：" + radar.arrival_basis[district]);
            line.textContent = facts.join(" · ") || "暂无符合条件的移入轨迹";
            card.dataset.active = String(facts.length > 0);
            card.append(heading, line);
            cards.push(card);
        }
        get("districts").replaceChildren(...cards);
        const types = Object.entries(radar.track_types || {}).map(([name, count]) => name + " " + count);
        get("motion").textContent = fresh ? "匹配轨迹：" + (types.join(" · ") || "本时次无稳定匹配") : "等待有效扫描";
        get("signals").textContent = fresh ? (data.official_signals?.join(" · ") ||
            (data.local_source_available ? "本次深圳数据中无相关强天气信号" : "深圳官方信号资料暂不可用")) : "";
        const v = data.verification;
        get("scores").textContent = v ? `完整时段 ${v.cases} · 分区命中 ${v.hits} · 空报 ${v.false_alarms} · 漏报 ${v.misses} · 缺测时段 ${v.incomplete}`
            + (v.hits ? " · 命中平均到时误差 " + Math.round(v.absolute_error_minutes / v.hits) + " 分钟" : " · 暂无可计算到时误差的命中样本")
            : "暂无检验记录";
    }
    async function refresh() {
        if (busy) return;
        busy = true;
        try { snapshot = (await WeatherData.load(["THUNDER_ALERT_CONFIG"])).THUNDER_ALERT_CONFIG; failed = false; }
        catch { failed = true; }
        finally { busy = false; render(); }
    }
    refresh();
    setInterval(() => { if (!document.hidden) refresh(); }, 60000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})();
