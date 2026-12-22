// node tests/test_purpose_ui.js — synthetic snapshots only.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(__dirname + '/../skills/tracer/assets/report.html','utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

class Element {
  children = [];
  attrs = {};
  style = {setProperty() {}};
  classList = {add() {}, remove() {}, toggle() {}};
  setAttribute(key,value) { this.attrs[key] = String(value); }
  append(...items) { this.children.push(...items); }
  prepend(...items) { this.children.unshift(...items); }
  replaceChildren(...items) { this.children = items; }
  set textContent(value) { this.replaceChildren(value); }
  get textContent() { return this.children.map(x=>x.textContent ?? x).join(' '); }
  get visibleText() {
    const items = this.tag==='details' && !this.open ? this.children.filter(e=>e.tag==='summary') : this.children;
    return items.map(x=>x.visibleText ?? x).join(' ');
  }
  part(cls) { return this.children.find(x=>x.className===cls); }
  scrollIntoView() { this.scrolled = true; }
  focus() {}
  addEventListener() {}
}

const root = {id:'R1',type:'research',parent:null,title:'Revenue',status:'active',author:'A1',
  detail:'',evidence:[],relations:[],purpose:'Set a price.'};
const child = {...root,parent:root.id,status:'completed'};
const plan = {...child,id:'R1.M1',type:'methodology',title:'Plan',relations:[{type:'plans',target:root.id}]};
const price = {...child,id:'R1.Q1',type:'question',title:'Price',result:'Prices are unchanged.'};
const sales = {...child,id:'R1.Q2',type:'question',title:'Volume',result:'Sales volume is unknown.'};
const source = {...child,id:'R1.F1',type:'finding',title:'Evidence',purpose:'',detail:'Prior finding.'};
const events = [root,plan,price,sales,source,{...root,status:'completed',result:'We cannot explain the change.'}]
  .map((node,i)=>({node,seq:i+1,at:new Date(i*1000).toISOString(),agent:'A1',action:i===5?'finish':'create'}));
const old = {id:'v1',schema_version:1,created_at:new Date(7000).toISOString(),reviewer:'Research reviewer',summary:'Process',
  scores:{quality:89,methodology:0,efficiency:67},agents:[],annotations:[],
  criteria:[{criterion:'breadth',rating:'weak',nodes:[sales.id],reason:'Issue',recommendation:'Broaden the scope.'}],
  methodology:[{commitment:'Compare periods.',percent:0,nodes:[plan.id]}]};
const split = {...old,id:'v2',schema_version:2,methodology_summary:'Plan not followed.',methodology_reviewer:'Methodology reviewer'};
const latest = {...split,id:'v3',schema_version:3,purpose_reviewer:'Purpose reviewer',purpose_summary:'Missing sales volume.',
  purpose_counts:{fulfilled:1,partial:1,unfulfilled:1,unknown:1},
  purpose:[
    {nodes:[price.id],verdict:'fulfilled',reason:'Rates are comparable.',recommendation:''},
    {nodes:[source.id],verdict:'unknown',reason:'No purpose recorded.',recommendation:'State the purpose.'},
    {nodes:[root.id,sales.id],verdict:'partial',reason:'We cannot isolate the effects.',recommendation:'Add sales data.'},
    {nodes:[sales.id,source.id],verdict:'unfulfilled',reason:'We cannot calculate the difference.',recommendation:'Get unit counts.'}
  ]};

function openReport(reviews,hash,phone=false) {
  const ui = new Map(), make = tag=>Object.assign(new Element(),{tag});
  const $ = id=>{ if (!ui.has(id)) ui.set(id,make()); return ui.get(id); };
  const document = {body:make(),getElementById:$,createElement:make,createElementNS:make,addEventListener() {}};
  $('trace-data').textContent = JSON.stringify({events,reviews,live:false});
  $('results').hidden = true;
  Object.assign($('viewport'),{clientWidth:phone?375:960,clientHeight:480});
  return vm.runInNewContext(script + '\n;({$,cards})',{
    document,location:{hash},window:make(),clearInterval,ResizeObserver:class { observe() {} },
    matchMedia:()=>Object.assign(make(),{matches:phone})
  });
}

for (const phone of [false,true]) {
  const {$,cards} = openReport([latest,split,old],'#review=purpose',phone);
  const content = $('reviewContent'), inspector = $('inspector'), panel = content.part('reviewPurpose');
  const marker = node=>cards.get(node.id).attrs['data-purpose'];
  const back = ()=>inspector.part('reviewBack').onclick();
  const switchTo = id=>{ $('reviewVersion').value=id; $('reviewVersion').onchange(); };
  assert(!$('reviewPanel').hidden && panel.open && panel.scrolled);
  assert.equal(Number($('reviewCount').textContent),1);
  assert.equal($('reviewToggle').attrs['aria-label'],'Research review · 1 issue');
  assert.equal($('reviewHeading').textContent,'1 issue to address');
  assert.equal(content.part('reviewScores').textContent,'Quality 89% Efficiency 67%');
  assert(content.part('reviewMethodology'));
  assert.match(panel.visibleText,/1 unfulfilled.*1 partly fulfilled.*1 unknown.*1 fulfilled/);
  assert.match(panel.visibleText,/1 fulfilled purpose\b/);
  assert.match(panel.visibleText,/Purpose reviewer.*Missing sales volume.*Volume.*Impact.*Get unit counts.*Revenue.*Add sales data.*Evidence/);
  assert(!panel.part('fulfilled').open && !panel.visibleText.includes(price.title));
  assert.equal(marker(root),'partial');
  assert.equal(marker(sales),'unfulfilled');
  assert.equal(cards.get(sales.id).attrs['data-review'],'weak');
  assert.equal(cards.get(root.id).attrs['data-review'],undefined);
  for (const n of [plan,price,source]) assert.equal(marker(n),undefined);
  assert.match(cards.get(root.id).attrs['aria-label'],/Purpose · Partly fulfilled/);

  const row = panel.part('reviewRow');
  assert.match(row.visibleText,/Purpose · .*Set a price.*Impact/);
  row.part('reviewItem').part('reviewLinks').children[0].onclick();
  assert.match(inspector.visibleText,/Sales volume is unknown.*Purpose fulfillment.*Unfulfilled.*We cannot calculate.*Get unit counts/);
  inspector.part('purposeDetail').part('reviewItem').part('reviewLinks').children[1].onclick();
  assert.match(inspector.visibleText,/Prior finding.*Unknown.*No purpose recorded/);
  back();
  assert(content.part('reviewPurpose').open);
  cards.get(price.id).onclick();
  assert.match(inspector.visibleText,/Prices are unchanged.*Fulfilled.*Rates are comparable/);
  assert.doesNotMatch(inspector.visibleText,/Recommendation/);

  $('prev').onclick();
  assert(!inspector.part('purposeDetail'));
  assert.equal(marker(root),undefined);
  assert.equal(marker(sales),undefined);
  back();
  assert.doesNotMatch(content.textContent,/Purpose fulfillment|Get unit counts|Purpose reviewer/);
  $('last').onclick();
  assert.equal(marker(sales),'unfulfilled');
  for (const id of ['v2','v1']) {
    switchTo(id);
    assert(!content.part('reviewPurpose'));
    assert.equal(marker(root),undefined);
    assert.equal(Number($('reviewCount').textContent),id==='v2'?1:2);
  }
  switchTo('v3');
  assert.equal(marker(root),'partial');
  $('reviewClose').onclick();
  assert(!inspector.part('purposeDetail'));
  assert.equal(marker(root),undefined);
}
const clean = openReport([{...latest,criteria:[]}],'#review');
assert(clean.$('reviewCount').hidden);
assert.equal(clean.$('reviewToggle').attrs['aria-label'],'Research review · 0 issues');
assert.match(clean.$('reviewContent').visibleText,/The reviewer found no issues with the research/);
assert(!clean.$('reviewContent').part('reviewPurpose').open);
assert.equal(clean.cards.get(sales.id).attrs['data-purpose'],'unfulfilled');
assert(!openReport([split],'#review=purpose').$('reviewContent').part('reviewPurpose'));
const fulfilled = {...latest,purpose_counts:{fulfilled:4,partial:0,unfulfilled:0,unknown:0},
  purpose:latest.purpose.map(item=>({...item,verdict:'fulfilled'}))};
const all = openReport([fulfilled],'#review=purpose',true).$('reviewContent').part('reviewPurpose');
assert(all.part('fulfilled').open);
assert.match(all.visibleText,/4 fulfilled purposes/);
assert(all.visibleText.includes(price.title));
assert(!all.visibleText.includes('Rates are comparable.'));
console.log('Purpose overview, links, markers, versions, replay and mobile OK');
