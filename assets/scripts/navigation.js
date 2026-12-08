// Shared navigation for all site pages.
function renderSiteNavigation() {
    const nav = document.querySelector("[data-site-nav]");
    if (!nav) return;
    const page = location.pathname.split("/").pop() || "index.html";
    const current = page === "VacationReplay.html" ? "Vacation.html" : page;
    const link = (title, href, topLevel = false) => {
        const active = href === current ? ' aria-current="' + (href === page ? 'page' : 'location') + '"' : "";
        const external = href.startsWith("https://") || href.startsWith("assets/images/");
        return '<a href="' + href + '"' +
            (topLevel ? ' class="nav-item' + (active ? ' active' : '') + '"' : '') + active +
            (external ? ' target="_blank" rel="noopener"' : '') + '>' + title + '</a>';
    };
    const item = (title, href) => '<li>' + link(title, href, true) + '</li>';
    const dropdown = (title, links, alignEnd = false) => {
        const active = links.some(([,href]) => href === current);
        return '<li class="dropdown' + (alignEnd ? ' nav-align-end' : '') + '">' +
            '<button type="button" aria-label="' + title + '" class="nav-item' +
            (active ? ' active' : '') + '">' + title + '</button>' +
            '<div class="dropdown-menu">' + links.map(([label, href]) => link(label, href)).join('') + '</div></li>';
    };

    if (!nav.querySelector(".nav-logo-wrapper")) {
        nav.innerHTML = '<div class="nav-logo-wrapper"><a class="nav-logo" href="index.html" aria-label="返回首页">' +
            '<img src="assets/images/profile_photo.jpg" alt=""></a></div>';
    }
    const menus = document.createElement("div");
    menus.className = "nav-menus";
    menus.innerHTML = '<ul class="nav-group">' +
        item("今日天气", "index.html") +
        item("预报", "forecast.html") +
        item("雷达预警", "nowcast.html") +
        item("官方预警", "warnings.html") +
        item("Flightdat 航班精选", "Flightdat.html") +
        (page === "Feimadat.html" ? item("Feimadat", "Feimadat.html") : "") +
        item("日本铁道pass地图", "JPRail.html") +
        item("放假模拟器", "Vacation.html") +
        dropdown("StormSim", [["StormSim 2.5 Astra", "simulator.html"], ["StormSim 2.5 Sol", "simulator-sol.html"]]) +
        dropdown("卫星云图", [
            ["华南雷达", "https://www.nmc.cn/publish/radar/huanan.html"],
            ["台风卫星云图", "https://www.dapiya.top/satellite/floater/"],
            ["向日葵圆盘图", "https://www.storm-chasers.cn/wp-content/uploads/satimgs/Composite_TVIS_FDLK.jpg"]
        ], true) + '</ul><ul class="nav-group">' +
        dropdown("友情链接", [
            ["台风论坛", "https://www.tyboard.net/"], ["菜园子的气象栈", "https://smca.fun/"],
            ["深圳气象台", "https://weather.sz.gov.cn/"], ["深中气象智能体", "agent.html"]
        ], true) +
        item("支持我们", "assets/images/crazy_thursday.jpg") + '</ul>';
    nav.append(menus);
}

function populateAdditionalLinks() {
    const routes = [
        ["今日天气", "index.html"], ["一周预报", "forecast.html"], ["雷达预警", "nowcast.html"],
        ["官方预警", "warnings.html"], ["Flightdat 航班精选", "Flightdat.html"],
        ["Feimadat", "Feimadat.html"], ["日本铁道pass地图", "JPRail.html"],
        ["放假模拟器", "Vacation.html"], ["StormSim Astra", "simulator.html"],
        ["StormSim Sol", "simulator-sol.html"], ["深中气象智能体", "agent.html"]
    ];
    for (const group of document.querySelectorAll("[data-more-site-links]")) {
        const available = new Set([...group.closest("nav").querySelectorAll("a")].filter(a => !group.contains(a))
            .map(a => a.getAttribute("href")));
        const menu = group.querySelector("div");
        menu.replaceChildren(...routes.filter(([,href]) => !available.has(href)).map(([label,href]) => {
            const link = document.createElement("a");
            link.href = href;
            link.textContent = label;
            return link;
        }));
    }
}

function initDropdownMenus() {
    const items = [...document.querySelectorAll('.nav-bar .dropdown')];
    function closeMenus(except = null) {
        items.forEach(item => {
            if (item === except) return;
            item.classList.remove('is-open');
            item.querySelector('.nav-item').setAttribute('aria-expanded', 'false');
        });
    }
    items.forEach((item, index) => {
        const trigger = item.querySelector('.nav-item'), menu = item.querySelector('.dropdown-menu');
        menu.id ||= `nav-dropdown-${index}`;
        trigger.setAttribute('aria-controls', menu.id);
        trigger.setAttribute('aria-expanded', 'false');
        function openMenu() {
            closeMenus(item);
            item.classList.add('is-open');
            trigger.setAttribute('aria-expanded', 'true');
        }
        // No mouseleave handler: crossing the gap must not close the disclosure.
        item.addEventListener('mouseenter', openMenu);
        trigger.addEventListener('focus', openMenu);
        trigger.addEventListener('click', event => { event.preventDefault(); openMenu(); });
        trigger.addEventListener('keydown', event => {
            if (event.key === ' ' || event.key === 'ArrowDown') {
                event.preventDefault(); openMenu();
                menu.querySelector('a')?.focus();
            }
        });
        menu.addEventListener('click', event => { if (event.target.closest('a')) closeMenus(); });
        item.addEventListener('focusout', event => {
            if (!item.contains(event.relatedTarget)) closeMenus();
        });
    });
    document.addEventListener('click', event => {
        if (!event.target.closest('.nav-bar .dropdown')) closeMenus();
    });
    document.addEventListener('keydown', event => {
        if (event.key !== 'Escape') return;
        const opened = items.find(item => item.classList.contains('is-open'));
        if (opened) {
            // Focusing first avoids a focus handler reopening the dismissed menu.
            opened.querySelector('.nav-item').focus();
            closeMenus();
        }
    });
}

renderSiteNavigation();
populateAdditionalLinks();
initDropdownMenus();

