# Flightdat 当前验证摘要

2026-12-08（北京时间）。本轮对照已发布状态、仓库快照、GitHub Actions 公共作业记录和 Flightradar24 官方资料，未重新发起 FR24 采集。

- Flightdat 页面和公开状态 JSON 均返回 HTTP 200。GitHub Actions [#192](https://github.com/06E-Felicia/06E-Felicia.github.io/actions/runs/47974699718) 成功提交快照与状态，最后的完整性检查因上游采集不完整而标红。正式快照见 [提交 f26dfe35 的状态](https://github.com/06E-Felicia/06E-Felicia.github.io/blob/f26dfe35/flightdata/docs/data/status.json)。
- 10:57:18，已验证的 24 小时查看会话取得深圳（SZX）到达榜第一页 100 条。官网请求第 2 页时返回 HTTP 403，诊断为 Cloudflare 挑战、XHR、Inertia、`text/html`。采集器保存已取得的记录并停止余下请求，7 个机场里有 1 个部分更新、0 个完整更新。成都和羽田的最后成功快照仍为前一天 09:24。公开证据无法确定 Cloudflare 命中的具体规则。
- 前一轮 [#191](https://github.com/06E-Felicia/06E-Felicia.github.io/actions/runs/47973693343) 于 10:49:53 在文档请求阶段也遇到 Cloudflare 403。08:59:34 的快照记录了 Cloudflare 429。12 月 7 日 09:24 的 [#188](https://github.com/06E-Felicia/06E-Felicia.github.io/actions/runs/47727860807) 有 7 个完整更新；这些历史结果不能证明目前的访问已经恢复。
- 4 项离线回归通过，覆盖首次拒绝停止后续请求、保留部分数据、记录预检拒绝、以及拦截响应诊断不导出完整响应头或正文。
- [Flightradar24 服务条款第 2.3 条](https://www.flightradar24.com/terms-of-service) 将网站访问限于人工操作，并为正式 API 单列许可。其[公开 API 的 FAQ](https://fr24api.flightradar24.com/docs/faq) 明确说明尚不提供未来时刻表，无法等量替换 Flightdat 现用的当日剩余航班榜。
- 读取了[香港机场管理局公开历史航班接口](https://data.gov.hk/sc-data/dataset/aahk-team1-flight-info/resource/8ba47e17-6e94-4747-bb3a-f6dd7f5756bc)的 12 月 7 日出发样例。HTTP 200，当日有 435 条记录，含时刻、状态、航站楼等。该数据只更新到前一天，可补历史，不能恢复当日榜。需要未来到发班次时，可评估 [FlightAware AeroAPI 的计划到发端点](https://www.flightaware.com/commercial/aeroapi/)，接入前须验证七机场覆盖，并取得允许网站展示及缓存的授权。
- 逐一查阅了 FlightAware 的公开航班榜：[深圳](https://www.flightaware.com/live/airport/ZGSZ)、[北京首都](https://www.flightaware.com/live/airport/ZBAA)、[上海浦东](https://www.flightaware.com/live/airport/ZSPD)、[广州白云](https://www.flightaware.com/live/airport/ZGGG)、[香港](https://www.flightaware.com/live/airport/VHHH)、[成都双流](https://www.flightaware.com/live/airport/ZUUU)、[东京羽田](https://www.flightaware.com/live/airport/RJTT)。七页都有计划出发与在途／计划到达栏目，均标注为次级服务区。公开页面可供人工查阅，不能据此认定 AeroAPI 的 14 个方向均完整覆盖当日剩余班次。正式接入仍需用获授权的 API 验证每个方向及当日截止点。

未修改或上传采集器、工作流及正式数据。
