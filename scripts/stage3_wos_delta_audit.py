"""Independently audit immutable delta blocks and assemble a fail-closed resume package.
No model inference; old inputs and archived rows remain immutable.
"""
import sys,io,gzip,json,hashlib,zipfile,collections
from pathlib import Path
import numpy as np
from stage3_wos_reuse_preflight import sha,h,rows,th,N,NEW,PW,SW,SA
LOCK='1ee689fd2f10449745f23fb2fa63985d44d55f293ba05dd37a701b3bbb15574a'
def run(root,dest,require_full=False):
 report=json.loads((root/'reuse_preflight.private.json').read_text());dp=root/'changed_inputs.private.jsonl.gz';rp=root/'reuse_map.private.jsonl.gz';assert sha(dp)==report['files'][dp.name] and sha(rp)==report['files'][rp.name];D=rows(dp.read_bytes());R=rows(rp.read_bytes());assert len(D)==6497 and len(R)==50707 and set(r['row_index'] for r in D).isdisjoint(r['row_index'] for r in R)
 coverage={v:set() for v in ['PubMedBERT','SPECTER2']};blocks=[];totals=collections.Counter();errors={};state=collections.Counter()
 for p in sorted((root/'blocks').glob('*.zip')):
  with zipfile.ZipFile(p) as z:
   assert z.testzip() is None;m=json.loads(z.read('manifest.private.json'));assert m['schema']=='stage3-wos-repair-delta-block/v1' and m['delta_sha256']==sha(dp) and m['corrected_input_zip_sha256']==NEW and m['weights']=={'PubMedBERT':PW,'SPECTER2':SW,'proximity':SA} and m['runtime_lock_sha256']==LOCK
   v=m['view'];a,b=m['start'],m['stop'];assert v in coverage and 0<=a<b<=len(D) and b-a==m['count'];assert not coverage[v].intersection(range(a,b));coverage[v].update(range(a,b));assert p.name==f'{v}_{a:05}_{b:05}.zip';assert set(z.namelist())==set(m['files'])|{'manifest.private.json'}
   payload={k:z.read(k) for k in m['files']};assert all(len(payload[k])==f['bytes'] and h(payload[k])==f['sha256'] for k,f in m['files'].items());A=rows(payload['status.private.jsonl.gz']);assert len(A)==len(D[a:b]);assert max(m['old_spot_max_abs'].values())<5e-5 and max(m['independent_changed_spot_max_abs'].values())<5e-5
   for x,r in zip(A,D[a:b]):
    assert x['article_id']==r['article_id'] and x['row_index']==r['row_index'] and x['new_text_sha256']==th(r) and all(x[k]==r[k] for k in ['source_record_id','source_id','text_state','raw_export_sha256','raw_record_ordinal']);state[(v,x['text_state'])]+=1
    if v=='PubMedBERT':assert x['title_content_tokens']>0 and x['abstract_content_tokens']>=0 and x['fragment_count']>0;totals['PubMedBERT_fragments']+=x['fragment_count'];totals['PubMedBERT_content_tokens']+=x['title_content_tokens']+x['abstract_content_tokens'];totals['PubMedBERT_forced_splits']+=x['forced_token_splits']
    else:assert x['untruncated_tokens']==x['encoded_tokens']+x['tokens_lost'] and x['encoded_tokens']==min(x['untruncated_tokens'],512) and x['tokens_lost']>=0;totals['SPECTER2_truncated']+=x['tokens_lost']>0;totals['SPECTER2_lost_tokens']+=x['tokens_lost']
   for k in (['CLS','Mean'] if v=='PubMedBERT' else ['SPECTER2']):
    a0,n0,u0=[np.load(io.BytesIO(payload[f'{k}_{t}.npy']),allow_pickle=False) for t in ['raw','norm','unit']];assert a0.shape==u0.shape==(b-a,768) and n0.shape==(b-a,) and a0.dtype==u0.dtype==np.float32 and n0.dtype==np.float64;assert np.isfinite(a0).all() and np.isfinite(u0).all() and np.isfinite(n0).all() and np.all(n0>0)
    # Independent rowwise dot-product and re-normalization (not the production np.linalg.norm call).
    r64=a0.astype(np.float64);u64=u0.astype(np.float64);calc=np.sqrt(np.einsum('ij,ij->i',r64,r64));uniterr=float(np.max(np.abs(np.einsum('ij,ij->i',u64,u64)-1)));recon=float(np.max(np.abs(r64-u64*n0[:,None])));assert np.allclose(n0,calc,rtol=1e-12,atol=1e-12) and np.array_equal((r64/n0[:,None]).astype(np.float32),u0) and uniterr<2e-5 and recon<5e-5
    e=errors.setdefault(k,{'max_unit_squared_l2_error':0.,'max_raw_reconstruction_abs':0.,'max_old_spot_abs':0.,'max_changed_spot_abs':0.});e['max_unit_squared_l2_error']=max(e['max_unit_squared_l2_error'],uniterr);e['max_raw_reconstruction_abs']=max(e['max_raw_reconstruction_abs'],recon);e['max_old_spot_abs']=max(e['max_old_spot_abs'],m['old_spot_max_abs'][k]);e['max_changed_spot_abs']=max(e['max_changed_spot_abs'],m['independent_changed_spot_max_abs'][k])
   blocks.append({'file':p.name,'view':v,'start':a,'stop':b,'count':b-a,'sha256':sha(p),'bytes':p.stat().st_size})
 counts={v:len(s) for v,s in coverage.items()};prefix={v:next((i for i in range(len(D)) if i not in s),len(D)) for v,s in coverage.items()};assert counts==prefix,(counts,prefix);complete=all(n==len(D) for n in counts.values());assert not require_full or complete,'fail closed: not all 6497 rows per model';both=len(coverage['PubMedBERT']&coverage['SPECTER2']);audit={'schema':'stage3-wos-repair-delta-checkpoint/v1','status':'ALL_DELTA_EMBEDDINGS_VERIFIED' if complete else 'PARTIAL_DELTA_EMBEDDINGS_VERIFIED','changed_inputs_total':len(D),'unchanged_reuse_candidates':len(R),'complete_rows_by_model':counts,'all_three_views_ready_for_changed_rows':both,'remaining_by_model':{v:len(D)-n for v,n in counts.items()},'next_delta_offsets':prefix,'corrected_input_zip_sha256':NEW,'delta_sha256':sha(dp),'reuse_map_sha256':sha(rp),'reuse_preflight_sha256':sha(root/'reuse_preflight.private.json'),'model_transport_manifest_sha256':'03138324989446a0795981e8e484bb73aeb296592e95132aff2752fe8f67e676','block_count':len(blocks),'blocks':blocks,'vector_checks':errors,'token_counts_for_computed_subset_only':dict(totals),'text_states_for_computed_subset':[{'view':v,'state':s,'n':n} for (v,s),n in sorted(state.items())],'verification':'all block archive/member SHA and CRC, immutable canonical/source/text digest, nonoverlapping contiguous delta coverage, raw/norm/unit independent einsum replay, historical and corrected numerical spot checks PASS','clustering_refit':False,'full_matrices_assembled':False,'limitations':'Partial corrected delta only until all 6497 rows per model. No scientific claims or new cluster membership. Original semantic maps remain diagnostics; structural maps unaffected.'}
 dest.parent.mkdir(exist_ok=True);assert not dest.exists();withfiles=[(root/'blocks'/b['file'],b['file']) for b in blocks]
 with zipfile.ZipFile(dest,'x',compression=zipfile.ZIP_STORED) as z:
  for p,k in withfiles:z.write(p,'blocks/'+k)
  z.writestr('checkpoint_manifest.private.json',json.dumps(audit,indent=2))
 with zipfile.ZipFile(dest) as z:
  assert z.testzip() is None;assert json.loads(z.read('checkpoint_manifest.private.json'))==audit
  for p,k in withfiles:assert h(z.read('blocks/'+k))==sha(p)
 dest.chmod(0o600);print(json.dumps({k:v for k,v in audit.items() if k not in ['blocks']},indent=2),flush=True);print('PACKAGE',dest.name,dest.stat().st_size,sha(dest),flush=True)
if __name__=='__main__':run(Path(sys.argv[1]),Path(sys.argv[2]),'--require-full' in sys.argv)
