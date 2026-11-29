"""Verify original vector provenance and corrected input delta offline; no inference."""
import sys,json,hashlib,gzip,zipfile,io,collections
from pathlib import Path
import numpy as np
N=57204
OLD='cc60cefdaa62a60712425b0f1ea1719338ec4250ec8bcaf1fd465329c677395e'
NEW='3e9cc957def7be8f9f8035bafd178a2ef90f5b549fa6fee38aed6b543bde693b'
OM='1611f07e18ccf999493938e552d1a73ad049db931a11399fc01f0ca7b07dc053'
NM='1a81e38402c188a83d95eadb913cbc0284fea0b5df2aaadbd542d23f83871070'
PW='d513412d396cecec5f67936ac871b4aaf1178dfb5193776e790fd2b28bba240c'
SW='801eda968fad1752fe846a8e572bfdc25202be85544680dda4c99f4589646ebc'
SA='5b6105714f78b294daa7e2d181134df12f0acb7a4ec7c1e3c13e512c908db94a'
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def h(b):return hashlib.sha256(b).hexdigest()
def th(r):return h(json.dumps([r['title'],r.get('abstract')],ensure_ascii=False,separators=(',',':')).encode())
def rows(b):return list(map(json.loads,gzip.decompress(b).splitlines()))
def write_gz(p,rs):
 with p.open('wb') as f,gzip.GzipFile(fileobj=f,filename='',mtime=0) as g:
  for r in rs:g.write((json.dumps(r,ensure_ascii=False,separators=(',',':'),sort_keys=True)+'\n').encode())
def run(root,out):
 old=root/'STAGE3_20261112_PRIVATE_FULL_PUBMEDBERT_INPUTS.zip';new=root/'STAGE3_20261127_PRIVATE_WOS_TEXT_RESTORATION.zip';assert sha(old)==OLD and sha(new)==NEW;member='full_pubmedbert_inputs.private.jsonl.gz'
 with zipfile.ZipFile(old) as z:
  assert z.testzip() is None;b=z.read(member);assert h(b)==OM;O=rows(b)
 with zipfile.ZipFile(new) as z:
  assert z.testzip() is None;m=json.loads(z.read('archive_manifest.json'));assert all(h(z.read(k))==v['sha256'] for k,v in m['members'].items());b=z.read(member);assert h(b)==NM;R=rows(b);D=rows(z.read('corrected_input_changes.private.jsonl.gz'))
 assert len(O)==len(R)==N and len({r['article_id'] for r in R})==N;delta={r['row_index']:r for r in D};assert len(delta)==len(D)==6606;changed=[];reuse=[];states=collections.Counter()
 for i,(a,b) in enumerate(zip(O,R)):
  assert a['article_id']==b['article_id'];oh,nh=th(a),th(b);c=oh!=nh;assert c==((a['title'],a.get('abstract'))!=(b['title'],b.get('abstract')));assert (i in delta)==(a!=b)
  if i in delta:
   d=delta[i];assert (d['article_id'],d['old_text_sha256'],d['new_text_sha256'],d['text_changed'])==(b['article_id'],oh,nh,c)
  states[b['text_state']]+=1
  if c:changed.append({**b,'row_index':i,'old_text_sha256':oh,'new_text_sha256':nh})
  else:reuse.append({'article_id':b['article_id'],'row_index':i,'shard_index':i//1000,'row_in_shard':i%1000,'text_sha256':nh,'source_record_id':b['source_record_id'],'text_state':b['text_state']})
 assert len(changed)==6497 and len(reuse)==50707 and states=={'title_abstract':55675,'title_only':1529}
 pp=root/'STAGE3_20261112_PRIVATE_FULL_PUBMEDBERT_57204_COVERAGE_AUDIT.json';sp=root/'STAGE3_20261114_PRIVATE_SPECTER2_FULL_57204_MANIFEST.json';assert sha(pp)=='da46a8bc57c385a1feb8dbc5a67c88862f379163a328b7c346176f9d5248d687' and sha(sp)=='82f38ff756ed154e7b265912edfa6d9a01b45b3ca831023cbae51da9d10136f5';P=json.loads(pp.read_text());S=json.loads(sp.read_text());inventory=[];count=collections.Counter();max_err=0.;max_norm=0.
 for ix in range(58):
  start=ix*1000;end=min(N,start+1000);n=end-start
  for view in ['PubMedBERT','SPECTER2']:
   if view=='PubMedBERT':
    p=root/f'STAGE3_20261112_PRIVATE_FULL_PUBMEDBERT_SHARD_{ix:03}.zip';ex=P['details'][ix]['zip_sha'];keys=[('cls_raw.npy','cls_norm.npy','cls_unit.npy'),('mean_raw.npy','mean_norm.npy','mean_unit.npy')];status='article_status.private.jsonl.gz'
   else:
    p=root/f'STAGE3_{20261113 if ix<49 else 20261114}_PRIVATE_SPECTER2_FULL_SHARD_{ix:03}.zip';ex=S['shard_files'][ix]['sha256'];keys=[('raw.float32.npy','raw_l2_norm.float64.npy','unit.float32.npy')];status='status.private.jsonl.gz'
   assert sha(p)==ex,(p.name,'zip sha')
   with zipfile.ZipFile(p) as z:
    m=json.loads(z.read('manifest.private.json'));files=m['outputs'] if view=='PubMedBERT' else m['files'];assert set(z.namelist())==set(files)|{'manifest.private.json'}; payload={k:z.read(k) for k in files};assert all(h(payload[k])==v['sha256'] and len(payload[k])==v['bytes'] for k,v in files.items())
    if view=='PubMedBERT':assert m['model_weight_sha256']==PW and m['source_input_sha256']==OM and m['model_revision']=='d673b8835373c6fa116d6d8006b33d48734e305d' and m['start_index']==start and m['article_count']==n
    else:assert m['base_weight_sha256']==SW and m['adapter_weight_sha256']==SA and m['input_zip_sha256']==OLD and m['global_start']==start and m['count']==n
    A=rows(payload[status]);assert len(A)==n
    for j,r in enumerate(A):
     o=O[start+j];assert r.get('article_id',r.get('canonical_article_id'))==o['article_id'];assert all(r[k]==o[k] for k in ['source_record_id','source_id','text_state','raw_export_sha256'])
     if view=='SPECTER2':assert r['text_sha256']==h((o['title']+'[SEP]'+(o.get('abstract') or '')).encode()) and r['vector_row_global']==start+j
    for raw,norm,unit in keys:
     a,b,c=[np.load(io.BytesIO(payload[k]),allow_pickle=False) for k in (raw,norm,unit)];assert a.shape==c.shape==(n,768) and b.shape==(n,) and a.dtype==c.dtype==np.float32 and b.dtype==np.float64;assert np.isfinite(a).all() and np.isfinite(b).all() and np.isfinite(c).all() and (b>0).all();bb=np.linalg.norm(a.astype(np.float64),axis=1);err=float(np.max(np.abs(a.astype(np.float64)-c.astype(np.float64)*b[:,None])));ue=float(np.max(np.abs(np.linalg.norm(c.astype(np.float64),axis=1)-1)));assert np.allclose(b,bb,rtol=1e-10,atol=1e-10) and np.allclose(a,c.astype(np.float64)*b[:,None],rtol=3e-6,atol=3e-6) and ue<1e-5;max_err=max(max_err,err);max_norm=max(max_norm,ue)
    count[view]+=n;inventory.append({'view':view,'shard_index':ix,'file':p.name,'sha256':ex,'start':start,'count':n,'reuse_rows':sum(i not in delta or not delta[i]['text_changed'] for i in range(start,end))})
  if ix%10==9:print('verified',ix+1,'shard pairs',flush=True)
 assert count=={'PubMedBERT':N,'SPECTER2':N} and len(inventory)==116;out.mkdir(exist_ok=True);a=out/'changed_inputs.private.jsonl.gz';b=out/'reuse_map.private.jsonl.gz';write_gz(a,changed);write_gz(b,reuse);aa=rows(a.read_bytes());bb=rows(b.read_bytes());assert aa==changed and bb==reuse;assert sorted([r['row_index'] for r in aa+bb])==list(range(N)) and len(set(r['article_id'] for r in aa+bb))==N
 report={'schema':'stage3-wos-vector-reuse-preflight/v1','status':'VERIFIED_INPUT_DELTA_AND_HISTORICAL_REUSE_CANDIDATES_NOT_INFERRED','old_input_zip_sha256':OLD,'corrected_input_zip_sha256':NEW,'old_input_member_sha256':OM,'corrected_input_member_sha256':NM,'counts':{'cohort':N,'changed_text':len(changed),'unchanged_text':len(reuse),'metadata_only':109,'text_states':dict(states),'historical_shards':len(inventory)},'models':{'pubmedbert_weight_sha256':PW,'specter2_base_weight_sha256':SW,'specter2_proximity_weight_sha256':SA},'checks':{'archived_model_weight_and_source_hashes':'PASS','all_shard_member_sha_crc_and_full_id_coverage':'PASS','raw_norm_unit_numeric_invariants':'PASS','max_raw_reconstruction_abs':max_err,'max_unit_l2_error':max_norm,'changed_set_and_independent_direct_text_equality':'PASS','serialized_delta_and_reuse_index_partition':'PASS'},'files':{a.name:sha(a),b.name:sha(b)},'shards':inventory,'limitations':'Reuse candidates have unchanged exact title/abstract and verified historical model/source metadata. Runtime and tokenizer restoration and independent numerical spot replay required before corrected vector assembly. No new embeddings or clustering computed.'};(out/'reuse_preflight.private.json').write_text(json.dumps(report,indent=2));print('PASS',report['counts'],report['checks'],flush=True)
if __name__=='__main__':run(Path(sys.argv[1]),Path(sys.argv[2]))
