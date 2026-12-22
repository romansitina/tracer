// node tests/test_node_text.js — synthetic snapshots only.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(__dirname + '/../skills/tracer/assets/report.html','utf8');
assert.match(html,/<html lang="en">/);
assert.match(html,/aria-label="Research timeline"/);
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

class Element {
  children = [];
  style = {setProperty() {}};
  classList = {add() {}, remove() {}, toggle() {}};
  setAttribute() {}
  append(...items) { this.children.push(...items); }
  prepend(...items) { this.children.unshift(...items); }
  replaceChildren(...items) { this.children = items; }
  set textContent(value) { this.replaceChildren(value); }
  get textContent() { return this.children.map(item=>item.textContent ?? item).join(' '); }
  get childElementCount() { return this.children.filter(item=>item instanceof Element).length; }
  focus() {}
  addEventListener() {}
}

const root = {id:'R1', type:'research', title:'Shipping costs', parent:null, author:'A1',
  status:'active', detail:'', evidence:[], relations:[]};
function openReport(nodes, phone=false) {
  const seen = new Set();
  const events = nodes.map((node,i)=>{
    const action = !seen.has(node.id) ? 'create' : node.id==='R1' ? 'finish' : 'update';
    seen.add(node.id);
    return {node, action, seq:i+1, at:new Date(i*1000).toISOString(), agent:'A1'};
  });
  const ui = new Map(), make = tag=>Object.assign(new Element(),{tag});
  const $ = id=>{ if (!ui.has(id)) ui.set(id,make()); return ui.get(id); };
  const document = {body:make(), getElementById:$, createElement:make, createElementNS:make, addEventListener() {}};
  $('trace-data').textContent = JSON.stringify({events, live:false});
  $('results').hidden = true;
  Object.assign($('viewport'), {clientWidth:phone?375:960, clientHeight:480});
  return vm.runInNewContext(script + '\n;({$,cards,go,search})', {
    document, location:{hash:''}, window:make(), clearInterval, ResizeObserver:class { observe() {} },
    matchMedia:()=>Object.assign(make(),{matches:phone})
  });
}

const task = 'Compare rate cards.', purpose = 'We want to reduce costs.', result = 'Savings total $80.';
const child = {...root, parent:root.id, task, purpose};
const types = {R:'research', Q:'question', H:'hypothesis', V:'verification', F:'finding',
               S:'synthesis', RV:'review', C:'conclusion', L:'limitation'};
for (const [code,type] of Object.entries(types)) {
  const node = type==='research' ? {...root,task,purpose} : {...child,type,id:'R1.'+code+'1'};
  const done = {...node, status:'completed',result,detail:result};
  const {$} = openReport(type==='research' ? [node,done] : [root,node,done]);
  const parts = $('inspector').children.filter(e=>e.className?.includes('nodeText'));
  assert.deepEqual(parts.map(e=>e.children.at(-1).textContent),[task,purpose,result],type);
  assert(parts.every(e=>e.children[0].tag==='h3' && e.children[0].textContent));
  assert.match(parts[1].textContent,/^Why/);
  assert.match(parts[2].className,/nodeResult/);
  assert.equal($('inspector').textContent.split(result).length,2);
}

const method = {...child, id:'R1.M1', type:'methodology', status:'completed',
  detail:task, relations:[{type:'plans',target:'R1'}]};
for (const plan of [method,{...method,task:undefined,purpose:undefined}]) {
  const {$} = openReport([root,plan]);
  const text = $('inspector').textContent;
  assert.match(text,/Recorded.*Plan Compare rate cards/);
  assert.equal(text.split(task).length,2);
  assert.equal(text.includes('Why this approach'),!!plan.purpose);
  assert.doesNotMatch(text,/Result|Completed|Confirmed/);
  assert(!$('inspector').children.some(e=>e.className?.includes('nodeResult')));
}

const check = {...child,id:'R1.V1',type:'verification',title:'How do carrier rates differ?',short_title:'Rates'};
const done = {...check,status:'completed',result,evidence:[{source:'Rate card',note:'Effective January.'}]};
for (const phone of [false,true]) {
  const {$,cards,go,search} = openReport([root,check,done],phone);
  const panel = $('inspector');
  const caption = ()=>cards.get(check.id).children.find(e=>e.tag==='strong').textContent;
  const find = value=>{ $('query').value=value; search(); return $('results').childElementCount; };
  assert.equal(caption(),check.short_title);
  assert.match(panel.textContent,/What we’re checking.*Why we’re checking.*Verification result.*Hierarchy/);
  const sources = panel.children.find(e=>e.tag==='details');
  assert(!sources.open && sources.textContent.includes('Effective January.'));
  for (const field of [task,purpose,'SAVINGS']) assert.equal(find(field),1);
  const history = panel.children.at(-1);
  history.children[1].onclick();
  assert.equal(caption(),check.short_title);
  assert.doesNotMatch(panel.textContent,/Verification result|Savings|Rate card/);
  assert.equal(panel.children.at(-1).children.length,2);
  assert.equal($('results').childElementCount,0);
  assert.equal(find(result),0);
  assert.equal($('results').textContent,'No matching nodes');
  go(3);
  assert.equal($('results').childElementCount,1);
  assert(panel.textContent.includes(result));
}

const legacy = {...check, task:undefined, purpose:undefined, detail:'Older note', status:'completed'};
const old = openReport([root,legacy]);
assert.match(old.$('inspector').textContent,/Older note/);
assert.doesNotMatch(old.$('inspector').textContent,/Verification result/);
console.log('Node text, plans, legacy detail, search and replay OK');
