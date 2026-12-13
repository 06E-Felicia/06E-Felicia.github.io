const trackKey = (operator, name) => operator + '|' + name;

export function createSubways({systems, basis}) {
 const tracks = new Map();
 const byId = new Map(systems.map(system => [system.id, system]));
 const cities = new Map(systems.map(system => [system.city, system]));
 const operatorLabels = new Map(systems.map(system => [system.operator, system.name]));

 for (const system of systems) {
  for (const line of system.lines) {
   const info = {
    id: `subway:${system.id}:${line.code}`,
    label: `${system.name} ${line.code} ${line.name}`,
    color: line.color, basis, source: system.source, name: line.name,
    operator: system.name,
   };
   for (const track of line.tracks) tracks.set(trackKey(system.operator, track), info);
  }
 }

 const forFeature = ({properties}) => tracks.get(trackKey(properties.operator, properties.name));
 const forStation = station => tracks.get(trackKey(station[3], station[4]));
 const citiesFor = ids => [...new Set(ids.map(id => byId.get(id).city))];
 const selectorsFor = (ids, excluded = []) => ids.map(id => {
  const {operator, lines} = byId.get(id);
  return {
   operators: [operator],
   lineNames: lines.flatMap(line => line.tracks).filter(track => !excluded.includes(track)),
  };
 });

 function products({passes, checked}) {
  return passes.map(product => {
   const networks = product.systemIds.map(id => byId.get(id));
   const issuer = networks.map(system => system.name).join('／');
   const exceptions = product.exceptions ?? ['其他运营方的直通线路需另购票。'];
   const options = product.fares.map(([duration, amountJPY]) => ({duration, amountJPY}));
   const pins = (product.boundaryStops ?? []).map(name => ({
    name, operator: networks[0].operator, role: 'boundary',
    note: '该券地铁适用区间边界。',
   }));
   return {
    ...product, issuer, checked, continuous: true,
    group: '地铁', status: 'current', subwayCities: citiesFor(product.systemIds),
    regions: [...new Set(networks.map(system => system.region))],
    durations: options.map(option => option.duration),
    selectors: product.sections && !product.fullLinesExcept ? [] : selectorsFor(product.systemIds, product.fullLinesExcept),
    scope: product.scope ?? issuer + '全线。',
    note: '地图显示本券的地铁范围，其他交通权益见使用须知和官方范围。',
    trains: '在适用区间内可不限次数乘坐地铁。',
    exceptions,
    eligibility: product.eligibility ?? '一般乘客均可购买。',
    extras: product.extras ?? '以官方产品条款为准。',
    price: {
     checked, source: product.source, variants: options,
     label: product.priceLabel ?? '成人票价', note: product.priceNote ?? '以购票时官方价格为准。',
    },
    stationPins: pins.length ? {stations: pins, source: product.scopeSource ?? product.source} : null,
   };
  });
 }

 return {forFeature, forStation, selectorsFor, citiesFor, products, cities, operatorLabels};
}
