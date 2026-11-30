// Execute actual schema, migration and retrieval SQL with embedded PostgreSQL/pgvector.
// npm install --no-save @electric-sql/pglite @electric-sql/pglite-pgvector
// node tests/check_explorer_schema.mjs
// This is not Docker, a live Ollama test, or a semantic-relevance evaluation.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import crypto from 'node:crypto';

const pgliteModule = process.env.PGLITE_MODULE || '@electric-sql/pglite';
const vectorModule = process.env.PGLITE_VECTOR_MODULE || '@electric-sql/pglite-pgvector';
const {PGlite} = await import(pgliteModule);
const {vector} = await import(vectorModule);
async function packageVersion(module){
  const entry = import.meta.resolve(module);
  return JSON.parse(await fs.readFile(new URL('../package.json',entry),'utf8')).version;
}
const root = fileURLToPath(new URL('../', import.meta.url));
const schema1 = await fs.readFile(path.join(root, 'database/001_schema.sql'), 'utf8');
const schema2 = await fs.readFile(path.join(root, 'database/002_rag.sql'), 'utf8');
const previous = await fs.readFile(path.join(root, 'tests/fixtures/rag_one_message_schema.sql'), 'utf8');
const store = await fs.readFile(path.join(root, 'backend/app/rag/store.py'), 'utf8');
const searchSql = store.match(/SEARCH_SQL\s*=\s*"""([\s\S]*?)"""/)[1];
const digest = text => crypto.createHash('sha256').update(text).digest('hex');
const literal = direction => '[' + Array.from({length:768}, (_,i) => i === direction ? 1 : 0).join(',') + ']';
const MODEL='qa-embed', RELEASE='qa-release';
const ids = {a:'a'.repeat(64), b:'b'.repeat(64), validation:'c'.repeat(64), test:'d'.repeat(64)};
const checks = [];
let versions;
function pass(name){checks.push(name);}
async function reject(promise, code){
  await assert.rejects(promise, error => error.code === code);
}
async function seed(db){
  await db.exec(schema1);
  await db.query('INSERT INTO dataset_source VALUES ($1,$2,4,4,$3)', ['QA dataset','https://example.invalid/dataset',digest('dataset')]);
  await db.query('INSERT INTO model_registry VALUES ($1,$2,1,0,$3,1,42)', [RELEASE,'qa',digest('model')]);
  let row=0;
  for(const [name,id] of Object.entries(ids)){
    await db.query('INSERT INTO public_message VALUES ($1,$2,$3,$4)', [id,++row,name==='b'?'ham':'spam',`Public fixture ${name}`]);
    await db.query('INSERT INTO split_assignment VALUES ($1,$2)', [id,['validation','test'].includes(name)?name:'train']);
  }
}
async function chunk(db,id,ordinal,text,{legacy=false,customId=null}={}){
  const chunkId=customId || (legacy?'msg:'+id.slice(0,12):`msg:${id}#${ordinal}`);
  await db.query(`INSERT INTO rag_chunk
    (chunk_id,source_type,message_id,chunk_index,title,content,content_sha256,release_id)
    VALUES ($1,'public_message',$2,$3,'Public fixture',$4,$5,$6)`,[chunkId,id,ordinal,text,digest(text),RELEASE]);
  return chunkId;
}
async function embed(db,chunkId,text,direction=0,hash=digest(text)){
  await db.query(`INSERT INTO rag_embedding (chunk_id,embedding_model,content_sha256,embedding)
    VALUES ($1,$2,$3,$4::vector)`, [chunkId,MODEL,hash,literal(direction)]);
}
async function search(db,overrides={}){
  const supplied={vec:literal(0),model:MODEL,release:RELEASE,types:['public_message'],labels:null,pool:40,k:10,distinct_messages:true,...overrides};
  const keys=[];
  const sql=searchSql.replace(/%\((\w+)\)s/g, (_,name)=>{
    if(!keys.includes(name))keys.push(name);
    return '$'+(keys.indexOf(name)+1);
  });
  const missing=keys.filter(key=>!(key in supplied));
  assert.deepEqual(missing,[],'All actual retrieval SQL parameters supplied');
  return (await db.query(sql,keys.map(key=>supplied[key]))).rows;
}
async function exercise(label,initialSchema){
  const db=new PGlite({extensions:{vector}});
  try{
    await seed(db);
    await db.exec(initialSchema);
    await db.query('INSERT INTO rag_embedding_model (embedding_model,dimensions) VALUES ($1,768)',[MODEL]);
    if(label==='upgrade'){
      const old=await chunk(db,ids.a,0,'Legacy fixture',{legacy:true});
      await embed(db,old,'Legacy fixture');
      await db.query(`INSERT INTO rag_index_run
        (embedding_model,release_id,status,finished_at,chunks_seen,chunks_written,chunks_deleted,embeddings_written)
        VALUES ($1,$2,'complete',now(),1,1,0,1)`,[MODEL,RELEASE]);
      const before=(await db.query('SELECT c.*,e.embedding::text AS vector FROM rag_chunk c JOIN rag_embedding e USING(chunk_id)')).rows;
      await db.exec(schema2);
      assert.deepEqual((await db.query('SELECT c.*,e.embedding::text AS vector FROM rag_chunk c JOIN rag_embedding e USING(chunk_id)')).rows,before);
      pass('Upgrade preserves the legacy chunk and its vector');
      assert.equal((await db.query('SELECT count(*)::int AS n FROM rag_index_run')).rows[0].n,1);
      pass('Upgrade preserves loader run history');
      // A complete prepared refresh removes the legacy alias before inserting ordinal zero.
      await db.query('DELETE FROM rag_chunk WHERE chunk_id=$1',[old]);
      assert.equal((await db.query('SELECT count(*)::int AS n FROM rag_embedding')).rows[0].n,0);
      pass('Deleting a stale legacy chunk cascades to its vector');
    }
    await db.exec(schema2);
    await db.exec(schema2);
    const names=(await db.query(`SELECT table_name FROM information_schema.tables WHERE table_schema='public'
      AND table_name LIKE 'rag_%' ORDER BY table_name`)).rows.map(r=>r.table_name);
    assert.deepEqual(names,['rag_chunk','rag_embedding','rag_embedding_model','rag_index_run','rag_query_log','rag_source']);
    pass(`${label}: repeated migration preserves the six-object RAG layout`);
    const a0=await chunk(db,ids.a,0,'Prize fixture one');
    const a1=await chunk(db,ids.a,1,'Prize fixture two');
    const b0=await chunk(db,ids.b,0,'Meeting fixture');
    const v0=await chunk(db,ids.validation,0,'Validation fixture');
    for(const [key,text] of [[a0,'Prize fixture one'],[a1,'Prize fixture two'],[b0,'Meeting fixture'],[v0,'Validation fixture']])await embed(db,key,text);
    assert.equal((await db.query('SELECT count(*)::int AS n FROM rag_chunk WHERE message_id=$1',[ids.a])).rows[0].n,2);
    pass(`${label}: two prepared chunks for one message are accepted`);
    await reject(chunk(db,ids.a,0,'Duplicate ordinal',{legacy:true}),'23505');
    pass(`${label}: duplicate message ordinal is rejected`);
    await reject(chunk(db,ids.b,2,'Bad identity',{customId:'msg:invented'}),'23514');
    pass(`${label}: unrelated chunk IDs are rejected`);
    await reject(chunk(db,ids.test,0,'Held-out test record'),'P0001');
    pass(`${label}: test messages remain blocked by the existing trigger`);
    const metadata=(await db.query('SELECT source_row,label,split,chunk_index FROM rag_source WHERE chunk_id=$1',[a1])).rows[0];
    assert.deepEqual(metadata,{source_row:1,label:'spam',split:'train',chunk_index:1});
    pass(`${label}: source view retains record-level metadata`);
    let hits=await search(db);
    assert.equal(hits.length,2);assert.deepEqual(new Set(hits.map(r=>r.message_id)),new Set([ids.a,ids.b]));
    pass(`${label}: actual retrieval SQL returns distinct training messages only`);
    hits=await search(db,{labels:['spam']});
    assert.equal(hits.length,1);assert.equal(hits[0].label,'spam');
    pass(`${label}: label filtering is applied before ranking`);
    assert.equal((await search(db,{model:'other-model'})).length,0);
    assert.equal((await search(db,{release:'other-release'})).length,0);
    pass(`${label}: model and release filters are retained`);
    await db.query('UPDATE rag_embedding SET content_sha256=$1 WHERE chunk_id=$2',[digest('stale'),b0]);
    assert.equal((await search(db)).length,1);
    pass(`${label}: stale vectors are excluded by actual retrieval SQL`);
    versions={postgres:(await db.query('SELECT version() AS version')).rows[0].version,
      vector:(await db.query("SELECT extversion FROM pg_extension WHERE extname='vector'")).rows[0].extversion};
  }finally{await db.close();}
}
await exercise('fresh',schema2);
await exercise('upgrade',previous);
const evidence={scope:'Actual SQL executed in embedded PostgreSQL via PGlite, with pgvector and deterministic synthetic unit vectors. No Docker, Ollama or semantic quality measurement.',
  pglite_version:await packageVersion(pgliteModule),pgvector_package_version:await packageVersion(vectorModule),
  ...versions,passed:checks.length,checks};
const output=path.join(root,'evidence/explorer/fixtures/schema_checks.json');
await fs.mkdir(path.dirname(output),{recursive:true});await fs.writeFile(output,JSON.stringify(evidence,null,2)+'\n');
console.log(JSON.stringify(evidence,null,2));
