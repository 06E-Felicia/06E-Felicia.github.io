import {JR_OPERATORS,isSeikanShared} from './jprail-colors.js?v=20261113-seikan18';

export const ROUTE_GRADES = {
 highspeed:'新干线',main:'本线（含转交区段）',branch:'地方／其他 JR 线',private:'私铁线',subway:'地铁'
};
const OPERATOR_GROUPS = [
 ['jr','JR 六家公司'],['private','私铁／第三部门／公营铁路'],['subway','地铁'],
];
const key = f => f.properties.operator+'|'+f.properties.name;
const rad = Math.PI/180,KM=111.195;

export function createRouteFilters(data,colors,metroRanges,subways) {
 const families=new Map(data.families.map(f=>[f.id,f])),metros=new Map(data.metros.map(m=>[m.id,m]));
 const members=new Map();
 for(const family of data.families){
  for(const op of Object.keys(JR_OPERATORS))for(const name of family.jrNames)members.set(op+'|'+name,family);
  for(const [op,name] of family.transfers)members.set(op+'|'+name,family);
 }
 const familyOf=f=>members.get(key(f));
 const highspeed=f=>f.properties.kind==='1'||isSeikanShared(f);
 const gradeOf=f=>{
  if(subways.forFeature(f))return 'subway';
  if(!colors.isRailway(f))return null;
  if(highspeed(f))return 'highspeed';
  if(familyOf(f))return 'main';
  return Object.hasOwn(JR_OPERATORS,f.properties.operator)?'branch':'private';
 };
 const matchesOperator=(feature,value)=>{
  if(subways.forFeature(feature))return value==='subway'||value===feature.properties.operator;
  return colors.matchesOperator(feature,value);
 };
 const active=f=>Boolean(f.grade||f.line||f.metro||f.operators?.length);
 const matches=(feature,filter={})=>{
  if(!active(filter))return true;
  const op=colors.operatorOf(feature.properties.operator),grade=gradeOf(feature);
  if(!grade||(filter.metro&&grade==='highspeed'))return false;
  if(filter.operators?.length&&!filter.operators.some(value=>matchesOperator(feature,value)))return false;
  if(filter.grade==='private'){
   // Transferred main-line sections remain eligible as private railways.
   if(Object.hasOwn(JR_OPERATORS,op)||grade==='highspeed'||grade==='subway')return false;
  }else if(filter.grade&&grade!==filter.grade)return false;
  return !filter.line||familyOf(feature)?.id===filter.line;
 };
 const contains=(lng,lat,metroId)=>{
  const metro=metros.get(metroId);if(!metro)return true;
  return metro.circles.some(c=>((lng-c.lng)*KM*Math.cos(c.lat*rad))**2+((lat-c.lat)*KM)**2<=c.km**2+1e-7);
 };
 const metroRange=(id,level='overview')=>metroRanges.metros[id]?.[level]||[];
 const metroStations=id=>metroRanges.metros[id]?.stations||[];
 const apply=(features,filter,level='overview')=>{
  if(!metros.has(filter.metro))return features.filter(f=>matches(f,filter));
  const keys=new Set(features.map(key));
  return metroRange(filter.metro,level).filter(f=>keys.has(key(f))&&matches(f,filter));
 };
 return {data,families,metros,familyOf,gradeOf,highspeed,active,matches,contains,apply,metroRange,metroStations};
}

// Native details + checkboxes allow mouse, touch and keyboard multi-selection.
// Keep the select as the serializable state (and support old single-op URLs).
export function createOperatorPicker(select,picker,colors,network,subways,onChange) {
 const $=id=>document.getElementById(id),summary=picker.querySelector('summary'),list=$('railOperatorList');
 const ordinary=[...new Set(network.features.filter(colors.isRailway).map(f=>colors.operatorOf(f.properties.operator)))];
 ordinary.sort((a,b)=>a.localeCompare(b,'ja'));
 const members=new Map([
  ['jr',ordinary.filter(op=>Object.hasOwn(JR_OPERATORS,op))],
  ['private',ordinary.filter(op=>!Object.hasOwn(JR_OPERATORS,op))],
  ['subway',[...subways.operatorLabels.keys()]],
 ]);
 const operators=[...members.values()].flat();
 const label=op=>subways.operatorLabels.get(op)??JR_OPERATORS[op]??op;
 select.replaceChildren(new Option('全部运营方',''),
  ...OPERATOR_GROUPS.map(([group,name])=>new Option(name,group)),
  ...operators.map(op=>new Option(label(op),op)));
 const rows=new Map(),groups=new Map();
 for(const [group,name] of OPERATOR_GROUPS){
  const section=document.createElement('fieldset'),legend=document.createElement('legend');legend.textContent=name;section.append(legend);
  for(const op of members.get(group)){
   const row=document.createElement('label'),input=document.createElement('input'),span=document.createElement('span');
   input.type='checkbox';input.value=op;input.dataset.railOperator=op;span.textContent=label(op);
   row.append(input,span);section.append(row);rows.set(op,{row,input});
   input.addEventListener('change',()=>{const next=new Set(expanded());input.checked?next.add(op):next.delete(op);set([...next]);onChange();});
  }
  list.append(section);groups.set(group,section);
 }
 const values=()=>[...select.selectedOptions].map(o=>o.value).filter(Boolean);
 const expand=selection=>{
  const chosen=new Set(selection);
  return [...members].flatMap(([group,targets])=>chosen.has(group)?targets:targets.filter(op=>chosen.has(op)));
 };
 const expanded=()=>expand(values());
 function sync(){
  const selected=new Set(expanded());for(const [op,{input}] of rows)input.checked=selected.has(op);
  const labels=[...selected].map(label);
  summary.querySelector('span').textContent=labels.length===0?'全部运营方':labels.length===1?labels[0]:`已选 ${labels.length} 家运营方`;
  summary.title=labels.join('、')||'全部运营方';
 }
 function set(next){for(const option of select.options)option.selected=next.includes(option.value);sync();}
 function restore(included,excluded){
  const blocked=new Set(excluded.map(colors.operatorOf));
  const selected=expand(included.map(colors.operatorOf));
  set(selected.filter(op=>!blocked.has(op)));
 }
 const urlValues=()=>{
  const selected=new Set(expanded()),include=[],exclude=[];
  for(const [group,targets] of members){
   const chosen=targets.filter(op=>selected.has(op));
   if(chosen.length>targets.length/2){include.push(group);exclude.push(...targets.filter(op=>!selected.has(op)));}
   else include.push(...chosen);
  }
  return {include,exclude};
 };
 $('railOperatorSearch').addEventListener('input',e=>{
  const normalize=s=>s.replace(/\s/g,'').toLocaleLowerCase(),q=normalize(e.target.value);let count=0;
  for(const [op,{row}] of rows){row.hidden=!normalize(op+' '+label(op)).includes(q);if(!row.hidden)count++;}
  for(const section of groups.values())section.hidden=![...section.querySelectorAll('label')].some(row=>!row.hidden);
  $('railOperatorEmpty').hidden=count>0;
 });
 for(const button of picker.querySelectorAll('[data-operator-group]'))button.addEventListener('click',()=>{
  const next=new Set(expanded()),targets=members.get(button.dataset.operatorGroup);
  const remove=targets.every(op=>next.has(op));for(const op of targets)remove?next.delete(op):next.add(op);set([...next]);onChange();
 });
 $('railOperatorClear').addEventListener('click',()=>{set([]);onChange();});
 select.addEventListener('change',()=>{sync();onChange();});
 const positionMenu=()=>{
  if(!picker.open)return;
  const bar=picker.closest('.rail-filter-bar').getBoundingClientRect(),anchor=picker.getBoundingClientRect(),menu=picker.querySelector('.operator-menu');
  const width=Math.min(420,bar.width-16),left=Math.max(bar.left+8,Math.min(anchor.left,bar.right-width-8));
  menu.style.width=width+'px';menu.style.left=(left-anchor.left)+'px';
 };
 picker.addEventListener('toggle',positionMenu);
 new ResizeObserver(positionMenu).observe(picker.closest('.rail-filter-bar'));
 picker.addEventListener('keydown',e=>{if(e.key==='Escape'){picker.open=false;summary.focus();}});
 document.addEventListener('pointerdown',e=>{if(!picker.contains(e.target))picker.open=false;});
 sync();return {values,set,sync,restore,urlValues,operators};
}
