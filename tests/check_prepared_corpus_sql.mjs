// Exercise the real prepared public corpus and production Python loader against
// embedded PostgreSQL/pgvector. Vectors are deterministic test doubles; no LLM
// or learned embedding model runs. Docker deployment is outside this check.
// Requires project Python requirements and isolated @electric-sql/pglite plus
// @electric-sql/pglite-pgvector. Override PYTHON/PGLITE_MODULE/PGLITE_VECTOR_MODULE.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFileSync, spawn} from 'node:child_process';
import readline from 'node:readline';
import crypto from 'node:crypto';

const pgliteModule=process.env.PGLITE_MODULE||'@electric-sql/pglite';
const vectorModule=process.env.PGLITE_VECTOR_MODULE||'@electric-sql/pglite-pgvector';
const {PGlite}=await import(pgliteModule);
const {vector}=await import(vectorModule);
const root=fileURLToPath(new URL('../',import.meta.url));
const python=process.env.PYTHON||'python3';
const digest=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const sourceBytes=await fs.readFile(path.join(root,'data/processed/public_messages.csv'));
const chunkBytes=await fs.readFile(path.join(root,'data/processed/explorer/prepared_chunks.jsonl'));
const loaderBytes=await fs.readFile(path.join(root,'backend/app/rag/build_index.py'));
const storeBytes=await fs.readFile(path.join(root,'backend/app/rag/store.py'));
const source=JSON.parse(execFileSync(python,['-c',String.raw`
import csv,json,sys
from pathlib import Path
root=Path(sys.argv[1])
with (root/'data/processed/public_messages.csv').open(newline='',encoding='utf-8') as f: rows=list(csv.DictReader(f))
print(json.dumps({'rows':rows,'manifest':json.loads((root/'data/processed/manifest.json').read_text()),
                  'model':json.loads((root/'frontend/public/model.json').read_text())}))
`,root],{encoding:'utf8',maxBuffer:16*1024*1024}));
const db=new PGlite({extensions:{vector}});
const MODEL='qa-synthetic-768:not-a-learned-encoder';

async function insertMany(table,columns,rows){
  for(let start=0;start<rows.length;start+=100){
    const batch=rows.slice(start,start+100),values=[];
    const tuples=batch.map(row=>'('+row.map(value=>{values.push(value);return '$'+values.length;}).join(',')+')');
    await db.query(`INSERT INTO ${table} (${columns.join(',')}) VALUES ${tuples.join(',')}`,values);
  }
}

// The adapter only translates DB-API calls to PGlite requests. Production
// prepared_message_chunks/load_chunks/pending_embeddings/embed_chunks/search
// execute unchanged; this does not duplicate their SQL or algorithms.
const bridge=String.raw`
import contextlib,datetime,hashlib,json,os,sys
from pathlib import Path
root=Path(sys.argv[1]);sys.path.insert(0,str(root/'backend'));os.environ['PROJECT_ROOT']=str(root)
from app.rag import build_index as builder,ollama,store
MODEL=sys.argv[2]
def send(value):
    sys.__stdout__.write(json.dumps(value)+'\n');sys.__stdout__.flush()
def rpc(sql,params=None):
    send({'op':'sql','sql':sql,'params':params})
    response=json.loads(sys.stdin.readline())
    if 'error' in response:raise RuntimeError(response['error'])
    for row in response.get('rows',[]):
        for key in ('updated_at','embedded_at'):
            if isinstance(row.get(key),str):row[key]=datetime.datetime.fromisoformat(row[key].replace('Z','+00:00'))
    return response
class Result:
    def __init__(self,value):self.value=value;self.rowcount=value.get('affectedRows',len(value.get('rows',[])))
    def fetchall(self):return self.value['rows']
    def fetchone(self):return self.value['rows'][0] if self.value['rows'] else None
class Connection:
    def execute(self,sql,params=None):
        result=Result(rpc(sql,params));self.rowcount=result.rowcount;return result
    def cursor(self):return self
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def commit(self):rpc('COMMIT');rpc('BEGIN')
    def rollback(self):rpc('ROLLBACK');rpc('BEGIN')
calls=[]
def fake_embed(texts,kind):
    assert kind in ('document','query');calls.append({'kind':kind,'batch_size':len(texts)})
    output=[]
    for text in texts:
        raw=hashlib.sha256(text.encode()).digest()
        a=1+int.from_bytes(raw[:4],'big')/4294967295
        b=1+int.from_bytes(raw[4:8],'big')/4294967295
        norm=(a*a+b*b)**0.5
        output.append([a/norm,b/norm]+[0.0]*766)
    return output
ollama.embed=fake_embed
checks=[]
def checked(name,condition):
    assert condition,name;checks.append(name)
with contextlib.redirect_stdout(sys.stderr):
    conn=Connection();rpc('BEGIN')
    chunks=builder.prepared_message_chunks(root/'data/processed/explorer',root)
    checked('Production preparation validator accepts the complete frozen export',len(chunks)==3178)
    builder.validate_prepared_database(conn,chunks,root)
    checked('Production database-source validator accepts all canonical training messages',True)
    store.register_embedding_model(conn,MODEL)
    run_id=builder.start_run(conn,MODEL,store.current_release(),None)
    written=builder.load_chunks(conn,chunks,store.current_release());conn.commit()
    checked('Production loader writes all 3178 prepared chunks',written==3178)
    repeated=builder.load_chunks(conn,chunks,store.current_release());conn.commit()
    checked('Production loader writes zero unchanged chunks on a second load',repeated==0)
    todo=builder.pending_embeddings(conn,MODEL)
    checked('Production pending-vector query finds every newly loaded chunk',len(todo)==3178)
    embedded=builder.embed_chunks(conn,todo,MODEL)
    checked('Production vector loader stores all 3178 synthetic 768-value vectors',embedded==3178)
    checked('Production pending-vector query is empty after the completed load',not builder.pending_embeddings(conn,MODEL))
    counts=conn.execute('''SELECT count(*)::int AS chunks,count(DISTINCT c.message_id)::int AS messages,
        count(*) FILTER (WHERE s.split<>'train')::int AS held_out_chunks
        FROM rag_chunk c JOIN split_assignment s USING(message_id)''').fetchone()
    checked('Stored corpus has 3178 chunks for 3095 training messages and zero held-out chunks',
            counts=={'chunks':3178,'messages':3095,'held_out_chunks':0})
    label_counts=conn.execute('''SELECT m.label,count(DISTINCT c.message_id)::int AS messages
        FROM rag_chunk c JOIN public_message m USING(message_id) GROUP BY m.label ORDER BY m.label''').fetchall()
    checked('Stored source labels retain 2710 ham and 385 spam messages',
            label_counts==[{'label':'ham','messages':2710},{'label':'spam','messages':385}])
    query_vector=fake_embed([chunks[0]['content']],'query')[0]
    hits=store.search(conn,query_vector,3,['public_message'],MODEL,distinct_messages=True)
    checked('Actual store.search returns three distinct training messages',len(hits)==3 and
            len({r['message_id'] for r in hits})==3 and all(r['split']=='train' for r in hits))
    originals={c['chunk_id']:c for c in chunks}
    checked('Returned source IDs rows labels and excerpts match the validated export',all(
        r['message_id']==originals[r['chunk_id']]['message_id'] and
        r['source_row']==originals[r['chunk_id']]['source_row'] and
        r['label']==originals[r['chunk_id']]['label'] and
        r['content']==originals[r['chunk_id']]['content'] for r in hits))
    for label in ('ham','spam'):
        filtered=store.search(conn,query_vector,3,['public_message'],MODEL,labels=[label],distinct_messages=True)
        checked('Actual store.search applies the '+label+' filter',len(filtered)==3 and all(r['label']==label for r in filtered))
    checked('Actual store.search excludes a different embedding model',
            not store.search(conn,query_vector,3,['public_message'],'not-this-model',distinct_messages=True))
    checked('Actual store.search excludes a different release',
            not store.search(conn,query_vector,3,['public_message'],MODEL,release_id='not-this-release',distinct_messages=True))
    conn.execute('UPDATE rag_embedding SET content_sha256=%s',('0'*64,))
    checked('Actual store.search excludes all stale vectors',
            not store.search(conn,query_vector,3,['public_message'],MODEL,distinct_messages=True))
    conn.execute('''UPDATE rag_embedding e SET content_sha256=c.content_sha256
        FROM rag_chunk c WHERE c.chunk_id=e.chunk_id''');conn.commit()
    before=len(calls)
    builder.embed_chunks(conn,builder.pending_embeddings(conn,MODEL),MODEL)
    checked('A repeated vector refresh makes zero embedding-service calls',len(calls)==before)
    builder.finish_run(conn,run_id,'complete',{'chunks_seen':3178,'chunks_written':written,
                                            'chunks_deleted':0,'embeddings_written':embedded})
    run=conn.execute('SELECT status,chunks_seen,chunks_written,embeddings_written FROM rag_index_run WHERE run_id=%s',(run_id,)).fetchone()
    checked('Production run audit records the completed full-corpus load',run=={
        'status':'complete','chunks_seen':3178,'chunks_written':3178,'embeddings_written':3178})
    conn.commit()
send({'op':'result','checks':checks,'counts':counts,'label_counts':label_counts,'run':run,
      'synthetic_embedding_calls':calls,
      'example_result_ids':[r['chunk_id'] for r in hits]})
`;

let outcome, childLog='';
let sqlCalls=0;
try{
  await db.exec(await fs.readFile(path.join(root,'database/001_schema.sql'),'utf8'));
  const m=source.manifest,model=source.model;
  await db.query('INSERT INTO dataset_source VALUES ($1,$2,$3,$4,$5)',
    [m.dataset,m.source_url,m.raw_rows,m.clean_rows,m.dataset_sha256]);
  await insertMany('public_message',['message_id','source_row','label','body'],
    source.rows.map(r=>[r.message_id,Number(r.source_row),r.label,r.text]));
  await insertMany('split_assignment',['message_id','split'],source.rows.map(r=>[r.message_id,r.split]));
  await db.query('INSERT INTO model_registry VALUES ($1,$2,$3,$4,$5,$6,$7)',
    [model.model_id,model.algorithm,model.format_version,model.intercept,m.model_sha256,m.features,m.seed]);
  await db.exec(await fs.readFile(path.join(root,'database/002_rag.sql'),'utf8'));
  const child=spawn(python,['-u','-c',bridge,root,MODEL],{stdio:['pipe','pipe','pipe']});
  child.stderr.on('data',data=>{childLog+=data.toString();});
  const exited=new Promise((resolve,reject)=>{child.on('error',reject);child.on('exit',resolve);});
  for await(const line of readline.createInterface({input:child.stdout})){
    const request=JSON.parse(line);
    if(request.op==='result'){outcome=request;continue;}
    assert.equal(request.op,'sql');
    let sql=request.sql,params=request.params||[];
    if(Array.isArray(params)){
      let index=0;sql=sql.replace(/%s/g,()=>'$'+(++index));
    }else{
      const keys=[];sql=sql.replace(/%\((\w+)\)s/g,(_,key)=>{
        if(!keys.includes(key))keys.push(key);return '$'+(keys.indexOf(key)+1);
      });params=keys.map(key=>params[key]);
    }
    try{
      const result=await db.query(sql,params);sqlCalls++;
      child.stdin.write(JSON.stringify({rows:result.rows,affectedRows:result.affectedRows??result.rows.length})+'\n');
    }catch(error){child.stdin.write(JSON.stringify({error:error.message,code:error.code})+'\n');}
  }
  const status=await exited;
  assert.equal(status,0,childLog);
  assert.ok(outcome,'Python production checks returned a result');
  const versions={postgres:(await db.query('SELECT version() AS version')).rows[0].version,
    vector:(await db.query("SELECT extversion FROM pg_extension WHERE extname='vector'")).rows[0].extversion};
  const evidence={scope:'Full real prepared SMS corpus loaded using production Python loader and retrieval functions, with DB-API calls forwarded to embedded PostgreSQL/pgvector. Embeddings are deterministic synthetic test vectors. No Ollama, learned embedding inference, Docker deployment, semantic relevance or generated-answer quality is established.',
    source_records:source.rows.length,source_split_counts:m.split_counts,
    corpus_version:JSON.parse(await fs.readFile(path.join(root,'data/processed/explorer/corpus_manifest.json'),'utf8')).corpus_version,
    source_csv_sha256:digest(sourceBytes),prepared_chunks_sha256:digest(chunkBytes),
    production_loader_sha256:digest(loaderBytes),production_store_sha256:digest(storeBytes),
    ...versions,passed:outcome.checks.length,sql_calls:sqlCalls,
    indexed_counts:outcome.counts,indexed_label_counts:outcome.label_counts,
    run_audit:outcome.run,checks:outcome.checks,
    embedding_test_double:{model:MODEL,dimensions:768,document_vectors:3178,
      document_batches:outcome.synthetic_embedding_calls.filter(c=>c.kind==='document').length},
    example_result_ids:outcome.example_result_ids};
  const output=path.join(root,'evidence/explorer/corpus_sql_verification.json');
  await fs.mkdir(path.dirname(output),{recursive:true});await fs.writeFile(output,JSON.stringify(evidence,null,2)+'\n');
  console.log(JSON.stringify(evidence,null,2));
}finally{await db.close();}
