import test from 'node:test';
import assert from 'node:assert/strict';
import {normalize,verifyMapping,passportAgents,labelAgent,searchAgents,makeClient} from '../lib/agents.mjs';
import {summarizeVerifiedEvidence} from '../lib/llm-adapter.mjs';
import {parseTherapy,scoreCandidate} from '../lib/clinical-review.mjs';
import {apiHandler} from '../server.mjs';
import {findDrugLabel} from '../practice3/drug_label_lookup.mjs';
test('Russian aliases and bounded query',()=>{assert.equal(normalize(' Метформин '),'metformin');assert.equal(normalize('метформин 500 мг'),'metformin 500 mg');assert.throws(()=>normalize('a'));assert.throws(()=>normalize('a'.repeat(121)));});
test('A different SPL is never accepted as a match',()=>{assert.equal(verifyMapping('a',[{setid:'b'}]),false);assert.equal(verifyMapping('A',[{setid:'a'}]),true);});
test('Partial DailyMed failure keeps RxNorm data',async()=>{const r=await passportAgents('861007',1,async u=>{if(u.includes('properties'))return {properties:{rxcui:'861007',name:'test product',tty:'SCD'}};if(u.includes('related'))return {relatedGroup:{conceptGroup:[]}};throw new Error('offline')});assert.equal(r.partial,true);assert.equal(r.concept.rxcui,'861007');assert.equal(r.labels.length,0);});
test('Unrelated document cannot acquire verified status',async()=>{const r=await labelAgent('55062171-7581-0630-e063-6394a90ac088','861007',1,async (u,f)=>f==='xml'?'<document/>':{data:[{setid:'different'}]});assert.equal(r.verified,false);});
test('Empty search switches to approximate lookup and labels suggestions',async()=>{let approximateCalled=false;const r=await searchAgents('not_a_drug',async u=>{if(u.includes('approximateTerm')){approximateCalled=true;return {approximateGroup:{candidate:[]}};}return {}});assert.equal(approximateCalled,true);assert.equal(r.approximate,true);assert.deepEqual(r.candidates,[]);});
test('Cache avoids repeat source requests',async()=>{let n=0;const get=makeClient(async()=>{n++;return new Response('{"ok":true}',{headers:{'Content-Type':'application/json'}})});await get('https://example.org');await get('https://example.org');assert.equal(n,1);});
test('Disabled model does not send anything',async()=>{const r=await summarizeVerifiedEvidence([],{},()=>{throw new Error('must not call')});assert.equal(r.status,'disabled');});
test('Model citations outside evidence are rejected',async()=>{await assert.rejects(()=>summarizeVerifiedEvidence([{id:'a',text:'source'}],{enabled:true,apiKey:'test',model:'test',endpoint:'https://example.org'},async()=>new Response(JSON.stringify({choices:[{message:{content:JSON.stringify({claims:[{text:'x',evidenceIds:['invented']}]})}}]}))),/unsupported citations/);});
test('Therapy input is bounded and deduplicated',()=>{assert.deepEqual(parseTherapy('metformin\nmetformin\nibuprofen'),['metformin','ibuprofen']);assert.throws(()=>parseTherapy(''));assert.throws(()=>parseTherapy('a\nb\nc\nd\ne\nf\ng'));});
test('Candidate scoring prefers the requested strength and avoids combinations',()=>{const single=scoreCandidate('metformin 500 mg',{name:'metformin hydrochloride 500 MG Oral Tablet',tty:'SCD'});const combo=scoreCandidate('metformin 500 mg',{name:'metformin 500 MG / sitagliptin 50 MG Oral Tablet',tty:'SCD'});assert.ok(single>combo);});
test('Local MCP lists evidence tools',async()=>{const request=new Request('http://127.0.0.1:4173/api/mcp',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({jsonrpc:'2.0',id:1,method:'tools/list',params:{}})});const response=await apiHandler(request);assert.equal(response.status,200);const body=await response.json();assert.equal(body.result.tools.length,3);assert.equal(body.result.tools[0].name,'search_rxnorm');});

test('Drug label search clarifies only the exact strength and form', async () => {
  const found = await findDrugLabel('metformin', 500, 'extended_release_tablet', {
    corpusLookup: async () => null,
    search: async () => ({ approximate: false, candidates: [
      { rxcui: '20', tty: 'SCD', name: '24 HR metformin hydrochloride 500 MG Extended Release Oral Tablet' },
      { rxcui: '21', tty: 'SCD', name: 'Osmotic metformin hydrochloride 500 MG Extended Release Oral Tablet' },
      { rxcui: '22', tty: 'SCD', name: 'metformin hydrochloride 850 MG Extended Release Oral Tablet' },
      { rxcui: '23', tty: 'SCD', name: 'metformin hydrochloride 500 MG Oral Tablet' },
    ] }),
    productLookup: async id => {
      assert.ok(['20', '21'].includes(id));
      return { labels: [{ set_id: '8d4b8620-5e99-4d12-b4f2-e9967b627b57', title: 'Metformin' }], total: 1 };
    },
  });
  assert.equal(found.status, 'clarify');
  assert.deepEqual(found.options.map(x => x.rxcui), ['20', '21']);
});

test('Unconfirmed RxNorm entries do not occupy places in the selection list', async () => {
  const candidates = Array.from({ length: 10 }, (_, n) => ({
    rxcui: String(100 + n), tty: 'SCD', name: `ibuprofen ${200 + n} MG Oral Tablet`,
  }));
  const matches = new Set(['106', '109']);
  const result = await findDrugLabel('ibuprofen', null, null, {
    search: async () => ({ approximate: false, candidates }),
    productLookup: async id => {
      if (id === '100') throw new Error('Temporary source error');
      const labels = matches.has(id) ? [{ set_id: '8d4b8620-5e99-4d12-b4f2-e9967b627b57', title: 'Ibuprofen' }] : [];
      return { labels, total: labels.length };
    },
  });
  assert.equal(result.status, 'clarify');
  assert.deepEqual(result.options.map(option => option.rxcui), ['106', '109']);
});

test('A source error is distinguished from a confirmed empty lookup', async () => {
  const search = async () => ({ approximate: false, candidates: [
    { rxcui: '141997', tty: 'SCD', name: 'ibuprofen 0.05 MG/MG Topical Gel' },
  ] });
  assert.deepEqual(await findDrugLabel('ibuprofen', null, null, {
    search, productLookup: async () => ({ labels: [], total: 0 }),
  }), { status: 'not_found' });
  await assert.rejects(findDrugLabel('ibuprofen', null, null, {
    search, productLookup: async () => { throw new Error('DailyMed unavailable'); },
  }), /DailyMed unavailable/);
});

test('Drug label search returns unique valid SET IDs from the selected RxCUI', async () => {
  const setid = '8d4b8620-5e99-4d12-b4f2-e9967b627b57';
  const result = await findDrugLabel('860975', null, null, {
    corpusLookup: async () => null,
    search: () => assert.fail('RxCUI needs no text resolution'),
    passport: async (id) => {
      assert.equal(id, '860975');
      return {
        concept: { tty: 'SCD', name: 'Metformin 500 MG Extended Release Oral Tablet' },
        labelsAvailable: true,
        labels: [{ setid, title: 'Metformin' }, { setid: setid.toUpperCase(), title: 'Metformin' }, { setid: 'bad' }],
        metadata: { total_elements: 1 },
      };
    },
  });
  assert.equal(result.status, 'found');
  assert.deepEqual(result.labels, [{ set_id: setid, title: 'Metformin' }]);
});

test('Metformin prefers the verified instruction from the reference corpus', async () => {
  const setId = '8d4b8620-5e99-4d12-b4f2-e9967b627b57';
  for (const [strength, rxcui] of [[null, '860975'], [500, '860975'], [750, '860981']]) {
    const result = await findDrugLabel('metformin', strength, null, {
      search: () => assert.fail('A verified corpus match needs no broader search'),
      corpusLookup: async (id, code) => {
        assert.equal(id, setId);
        assert.equal(code, rxcui);
        return { title: 'Metformin extended release' };
      },
    });
    assert.equal(result.selection, 'corpus');
    assert.deepEqual(result.labels, [{ set_id: setId, title: 'Metformin extended release' }]);
  }
});

test('Explicit incompatible metformin forms or strengths bypass the corpus instruction', async () => {
  for (const [strength, form] of [[850, null], [500, 'immediate_release_tablet'], [null, 'capsule']]) {
    const result = await findDrugLabel('metformin', strength, form, {
      corpusLookup: () => assert.fail('The corpus instruction is incompatible'),
      search: async () => ({ approximate: false, candidates: [] }),
    });
    assert.equal(result.status, 'not_found');
  }
});
