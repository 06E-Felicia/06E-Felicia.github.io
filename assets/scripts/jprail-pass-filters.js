import {JR_OPERATORS} from './jprail-colors.js?v=20261113-seikan18';

// Count a joint ticket for each railway company it covers. Keep the main
// product category, except that explicitly included subway networks also
// qualify the ticket for the corresponding city filters.
export function createPassOperatorFilter(select, passes, railColors, subways) {
 const operators = new Map();
 const privateOperators = new Set();
 for (const pass of passes) {
  const names = [
   ...pass.selectors.flatMap(selector => selector.operators),
   ...[...(pass.railSections ?? []), ...(pass.railOverrides ?? [])].map(section => section[0]),
  ];
  const companies = new Set(names.map(railColors.operatorOf));
  operators.set(pass.id, companies);
  if (pass.group === '私铁 / 联合') {
   for (const company of companies) {
    if (railColors.hasPrivateOperator(company)) privateOperators.add(company);
   }
  }
 }

 function addGroup(label, entries) {
  const group = document.createElement('optgroup');
  group.label = label;
  for (const [value, name] of entries) group.append(new Option(name, value));
  select.append(group);
 }

 addGroup('JR', [['JR', 'JR 全部'], ...Object.entries(JR_OPERATORS).map(([id, name]) => ['jr:' + id, name])]);
 addGroup('私铁', [['私铁 / 联合', '私铁／联合全部'],
  ...[...privateOperators].sort((a, b) => a.localeCompare(b, 'ja')).map(id => ['private:' + id, id])]);
 addGroup('地铁', [['subway', '地铁全部'], ...[...subways.cities.keys()].map(city => ['subway:' + city, city + '地铁'])]);

 return (pass, value) => {
  if (!value) return true;
  const [kind, id] = value.split(':', 2);
  switch (kind) {
   case 'jr': return pass.group === 'JR' && operators.get(pass.id).has(id);
   case 'private': return pass.group === '私铁 / 联合' && operators.get(pass.id).has(id);
   case 'subway': return id ? pass.subwayCities?.includes(id) : Boolean(pass.subwayCities?.length);
   default: return pass.group === value;
  }
 };
}
