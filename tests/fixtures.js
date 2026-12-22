// Synthetic event logs for replay, layout and gesture tests.
'use strict';
const types = {R:'research', Q:'question', H:'hypothesis', V:'verification',
               F:'finding', RV:'review', S:'synthesis', C:'conclusion'};

function log(trace_id) {
  const events = [], nodes = new Map();
  function record(agent,action,fields) {
    const seq = events.length + 1;
    events.push({trace_id,seq,at:new Date(seq*1000).toISOString(),agent,action,...fields});
  }
  function delegate(id,scope) {
    record('A1','delegate',{delegation:{id,parent:'A1',scope,context:[]}});
  }
  function add(id,agent='A1',inputs=[],relation='derives_from') {
    const code = id.split('.').at(-1).replace(/\d+$/,'');
    const type = types[code], parent = id==='R1' ? null : id.slice(0,id.lastIndexOf('.'));
    const node = {id,type,parent,author:agent,status:'active',title:type+' '+id,detail:'',evidence:[],
                  relations:inputs.map(target=>({type:relation,target}))};
    nodes.set(id,node);
    record(agent,'create',{node});
  }
  function complete(id,agent) {
    const node = {...nodes.get(id),status:'completed'};
    nodes.set(id,node);
    record(agent,id==='R1'?'finish':'update',{node});
  }
  add('R1');
  return {events,delegate,add,complete};
}

function chain() {
  const {events,delegate,add,complete} = log('chain');
  add('R1.Q1');
  delegate('A2','R1.Q1');
  add('R1.Q1.V1','A2',['R1.Q1'],'tests');
  add('R1.Q1.F1','A2',['R1.Q1.V1']);
  add('R1.Q1.C1','A2',['R1.Q1.V1','R1.Q1.F1']);
  complete('R1.Q1','A2');
  add('R1.H1','A1',['R1.Q1.C1']);
  add('R1.H1.V1','A1',['R1.H1'],'tests');
  add('R1.H1.RV1','A1',['R1.H1.V1'],'reviews');
  add('R1.S1','A1',['R1.H1.RV1','R1.H1.V1','R1.Q1.F1'],'synthesizes');
  add('R1.S1.C1','A1',['R1.S1']);
  complete('R1','A1');
  return events;
}

function checkout() {
  const {events,delegate,add,complete} = log('checkout');
  add('R1.F1');
  for (const id of ['R1.H1','R1.H2','R1.H3','R1.H4','R1.Q1']) add(id,'A1',['R1.F1']);
  delegate('A2','R1.H1');
  delegate('A3','R1.H2');
  for (const [id,agent] of [['R1.H1','A2'],['R1.H3','A1'],['R1.H4','A1'],['R1.Q1','A1']]) {
    add(id+'.V1',agent,[id],'tests');
    add(id+'.V2',agent,[id],'tests');
    add(id+'.F1',agent,[id+'.V1',id+'.V2']);
  }
  // One branch has a chain of checks and a follow-up hypothesis.
  add('R1.H2.V1','A3',['R1.H2'],'tests');
  add('R1.H2.V2','A3',['R1.H2.V1']);
  add('R1.H2.V3','A3',['R1.H2.V2']);
  add('R1.H2.F1','A3',['R1.H2.V1']);
  add('R1.H2.F2','A3',['R1.H2.V2']);
  add('R1.H2.F3','A3',['R1.H2.V3']);
  add('R1.S1','A1',['R1.H1.F1','R1.H2.F2','R1.H3.F1','R1.F1'],'synthesizes');
  add('R1.H5','A1',['R1.H2.F3']);
  add('R1.H5.V1','A1',['R1.H5'],'tests');
  add('R1.H5.F1','A1',['R1.H5.V1']);
  add('R1.H2.F4','A3',['R1.H2.F3']);
  complete('R1.H2','A3');
  add('R1.H3.F2','A1',['R1.H3.V1']);
  add('R1.H3.F3','A1',['R1.H3.V2']);
  add('R1.S2','A1',['R1.H2.F4','R1.H3.F2','R1.H3.F3','R1.H4.F1','R1.H5.F1'],'synthesizes');
  complete('R1','A1');
  return events;
}

module.exports = {chain,checkout};
