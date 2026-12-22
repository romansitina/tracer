// node tests/test_agents.js — exercise the report's agent filter and replay.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const read = file => fs.readFileSync(__dirname + '/../' + file, 'utf8');
const fixtures = require('./fixtures');
const script = read('skills/tracer/assets/report.html').match(/<script>([\s\S]*?)<\/script>/)[1];

class Element {
  constructor() {
    this.attrs = {};
    this.children = [];
    this.style = {setProperty() {}};
    this.classList = {add() {}, remove() {}, toggle() {}};
  }
  setAttribute(key, value) { this.attrs[key] = String(value); }
  append(...items) {
    this.children.push(...items);
    for (const item of items) if (item instanceof Element) item.parentElement = this;
  }
  replaceChildren(...items) { this.children = []; this.append(...items); }
  prepend() {}
  focus() {}
  addEventListener() {}
}

function openReport(events, hash='') {
  const ui = new Map();
  const document = {
    body:new Element(), addEventListener() {},
    getElementById(id) { if (!ui.has(id)) ui.set(id, new Element()); return ui.get(id); },
    createElement:()=>new Element(), createElementNS:()=>new Element()
  };
  document.getElementById('trace-data').textContent = JSON.stringify({events, live:false});
  document.getElementById('results').hidden = true;
  Object.assign(document.getElementById('viewport'), {clientWidth:960, clientHeight:480});
  return vm.runInNewContext(script + '\n;({$, go, focusAgent, agents, nodes, contributions, cards, positions})', {
    document, location:{hash}, window:new Element(), clearInterval,
    matchMedia:()=>new Element(), ResizeObserver:class { observe() {} }
  });
}

const coordinates = report => [...report.positions].map(([id,{x,y}])=>[id,x,y]);
const role = (report,id) => report.cards.get(id).attrs['data-contribution'];

function replay(events) {
  const report = openReport(events);
  for (const id of report.cards.keys()) assert.equal(role(report,id),'all');
  // Start with the completed report and rewind through every delegation and edit.
  const delegates = events.filter(e=>e.delegation);
  for (let step=events.length; step>=1; step--) {
    report.go(step);
    const layout = coordinates(report);
    const prefix = events.slice(0,step);
    const created = prefix.filter(e=>e.action==='create').map(({node:{id,author}})=>({
      id, author, writers:new Set(prefix.filter(e=>e.node?.id===id).map(e=>e.agent))
    }));
    const agents = [events[0].agent];
    for (const {seq,delegation:{id}} of delegates) {
      assert.equal(report.agents.has(id),seq<=step,`Step ${step}: delegation of ${id}`);
      if (seq<=step) agents.push(id);
    }
    assert.equal(report.contributions.size,created.length);
    for (const {id,author,writers} of created) {
      assert.deepEqual(new Set(report.contributions.get(id)),writers,`Step ${step}: writers of ${id}`);
      assert.equal(report.nodes.get(id).author,author);
    }
    for (const agent of [...agents,'']) {
      report.focusAgent(agent);
      assert.deepEqual(coordinates(report),layout,`Step ${step}: filtering by ${agent} moved cards`);
      assert.equal(report.cards.size,created.length);
      for (const {id,author,writers} of created) {
        const expected = !agent ? 'all' : agent===author ? 'author' : writers.has(agent) ? 'editor' : 'other';
        assert.equal(role(report,id),expected,`Step ${step}: ${agent} on ${id}`);
      }
    }
  }
  return report;
}

const demo = fixtures.chain();
replay(demo);
// A nested delegate links the question to a finding. This adds a second
// editor to the question, without changing the writers of the cited finding.
const question = demo.find(e=>e.node?.id==='R1.Q1' && e.agent==='A2');
const {seq,at,trace_id,node} = question;
replay([...demo.slice(0,seq),
  {seq:seq+1, at, trace_id, agent:'A2', action:'delegate',
    delegation:{id:'A3',parent:'A2',scope:node.id,context:[]}},
  {seq:seq+2, at, trace_id, agent:'A3', action:'link',
    node:{...node,relations:[...node.relations,{type:'reviews',target:'R1.Q1.F1'}]}}
]);

const checkout = fixtures.checkout();
const report = replay(checkout);
// A3 has written findings under H2 but only later edits the hypothesis itself.
const edit = checkout.find(e=>e.agent==='A3' && e.node?.id==='R1.H2').seq;
report.go(edit-1);
const roster = report.$('roster');
report.$('teamButton').onclick();
assert(!roster.hidden);
roster.children.find(option=>option.children.some(item=>item.textContent==='A3')).onclick();
assert(roster.hidden);
for (const step of [edit-1,edit,checkout.length,edit-1]) {
  report.go(step);
  assert.equal(role(report,'R1.H2'),step<edit ? 'other' : 'editor');
  assert.equal(role(report,'R1.H2.F4'),'author');
}
const handoff = checkout.find(e=>e.delegation?.id==='A3').seq;
report.go(handoff-1);
for (const id of report.cards.keys()) assert.equal(role(report,id),'all');
report.go(handoff);
assert(report.$('agentPrev').disabled && report.$('agentNext').disabled);
for (const id of report.cards.keys()) assert.equal(role(report,id),'other');
report.go(edit);
assert.equal(role(report,'R1.H2'),'editor');
report.focusAgent('A1');
assert.equal(role(report,'R1.H2'),'author');
assert.equal(role(report,'R1.H2.F4'),'other');

// An agent link starts at the first contribution. Visit each node once and wrap.
const linked = openReport(checkout,'#agent=A3');
const prev = linked.$('agentPrev'), next = linked.$('agentNext');
assert(!prev.disabled && !next.disabled);
const ids = [...new Set(checkout.filter(e=>e.agent==='A3' && e.node).map(e=>e.node.id))];
const selected = id => assert.equal(linked.cards.get(id).attrs['aria-pressed'],'true',`Expected ${id}`);
for (const id of ids) {
  selected(id);
  next.onclick();
}
selected(ids[0]);
prev.onclick();
selected(ids.at(-1));
linked.$('agentClear').onclick();
assert(linked.$('agentBar').hidden);
for (const id of linked.cards.keys()) assert.equal(role(linked,id),'all');
console.log('Agent contributions, filtering and replay OK');
