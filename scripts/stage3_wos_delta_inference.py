"""Scoped offline re-embedding of corrected WoS-derived inputs. Immutable block checkpoints.
Uses original pinned PubMedBERT fragment functions and SPECTER2 adapter code; never uploads data.
"""
import sys,os,json,gzip,zipfile,hashlib,io,time,importlib.util,collections
from pathlib import Path
import numpy as np
import torch
from transformers import BertModel,BertTokenizer,BertTokenizerFast
from stage3_wos_reuse_preflight import sha,h,rows,th,OLD,NEW,OM,NM,PW,SW,SA
from stage3_specter2_public_end_to_end import load_pinned_base
from pro_adherence.stage3_specter2_proximity_compat import CandidateBertOutputAdapter,pinned_weights_only
BASE=Path(__file__).resolve().parent;ROOT=BASE.parent
assert os.environ.get('HF_HUB_OFFLINE')==os.environ.get('TRANSFORMERS_OFFLINE')=='1'
assert torch.__version__=='2.10.0+cpu' and np.__version__=='2.5.4'
from importlib.metadata import version
assert version('transformers')=='5.22.2' and version('tokenizers')=='0.23.3'
assert torch.cuda.is_available() is False
spec=importlib.util.spec_from_file_location('frozen_pubmedbert',ROOT/'STAGE3_P1_20261111_PUBMEDBERT_EXECUTED_RUNNER.py');p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
LOCK='1ee689fd2f10449745f23fb2fa63985d44d55f293ba05dd37a701b3bbb15574a'
def verify_runtime():
 lock=ROOT/'STAGE3_20261113_PUBLIC_SPECTER2_P1_RUNTIME_LOCK.json';assert sha(lock)==LOCK
 for k,v in json.loads(lock.read_text())['wheels'].items():assert version(k)==v['version'] and sha(BASE/'wheels'/v['filename'])==v['sha256']
 for k,v in {'pytorch_model.bin':PW,'config.json':p.EXPECTED_CONFIG_SHA,'tokenizer_config.json':p.EXPECTED_TOKENIZER_SHA,'vocab.txt':p.EXPECTED_VOCAB_SHA}.items():assert sha(BASE/'pubmedbert'/k)==v
 with zipfile.ZipFile(ROOT/'STAGE3_20261113_PUBLIC_SPECTER2_BASE_VERIFIED_REPORTS.zip') as z:e=json.loads(z.read('verified_report.json'))
 for k,v in e['files'].items():assert sha(BASE/'specter2'/'base'/k)==v['sha256']
 assert sha(BASE/'specter2'/'adapter'/'pytorch_adapter.bin')==SA

def normalize(raw):
 assert raw.dtype==np.float32 and raw.ndim==2 and raw.shape[1]==768 and np.isfinite(raw).all();norm=np.linalg.norm(raw.astype(np.float64),axis=1);assert (norm>0).all();unit=(raw.astype(np.float64)/norm[:,None]).astype(np.float32);assert np.max(np.abs(np.linalg.norm(unit.astype(np.float64),axis=1)-1))<1e-5 and np.allclose(unit.astype(np.float64)*norm[:,None],raw,rtol=3e-6,atol=3e-6);return norm,unit

def pub(model,tok,rr,batchsize=4):
 tasks=[];metadata=[];n=len(rr);cls=np.zeros((n,768),np.float32);mean=cls.copy();den=np.zeros(n,np.int64)
 for i,r in enumerate(rr):
  ch,forced,fallback,t,a=p.prepare_chunks(r,tok);assert sum(x['content_tokens'] for x in ch)==t+a;tasks.extend((i,x) for x in ch);metadata.append({'title_content_tokens':t,'abstract_content_tokens':a,'fragment_count':len(ch),'forced_token_splits':forced,'sentence_tokenization_fallback':fallback,'fragment_input_sha256':h(json.dumps([x['ids'] for x in ch],separators=(',',':')).encode())})
 tasks.sort(key=lambda x:(len(x[1]['ids']),x[0]))
 with torch.inference_mode():
  for off in range(0,len(tasks),batchsize):
   batch=tasks[off:off+batchsize];L=max(len(x[1]['ids']) for x in batch);ids=np.full((len(batch),L),tok.pad_token_id,np.int64);att=np.zeros_like(ids);content=np.zeros_like(ids,dtype=np.float32)
   for j,(_,c) in enumerate(batch):
    l=len(c['ids']);ids[j,:l]=c['ids'];att[j,:l]=1;content[j,:l]=c['content_mask']
   hidden=model(input_ids=torch.from_numpy(ids),attention_mask=torch.from_numpy(att)).last_hidden_state.numpy()
   for j,(i,c) in enumerate(batch):
    w=int(content[j].sum());assert w==c['content_tokens'] and w>0;cls[i]+=np.float32(hidden[j,0].astype(np.float64)*w);mean[i]+=np.float32((hidden[j].astype(np.float64)*content[j,:,None]).sum(axis=0));den[i]+=w
 assert all(m['title_content_tokens']+m['abstract_content_tokens']==d for m,d in zip(metadata,den));cls/=den.astype(np.float32)[:,None];mean/=den.astype(np.float32)[:,None];return {'CLS':cls,'Mean':mean},metadata

def specter(model,tok,rr,batchsize=8):
 texts=[r['title']+tok.sep_token+(r.get('abstract') or '') for r in rr];long=tok(texts,add_special_tokens=True,truncation=False)['input_ids'];short=tok(texts,add_special_tokens=True,truncation=True,max_length=512)['input_ids'];meta=[]
 for t,l,s in zip(texts,long,short):
  assert len(s)==min(len(l),512);meta.append({'untruncated_tokens':len(l),'encoded_tokens':len(s),'tokens_lost':len(l)-len(s),'text_sha256':h(t.encode()),'token_input_sha256':h(json.dumps(s,separators=(',',':')).encode())})
 order=sorted(range(len(rr)),key=lambda i:(meta[i]['encoded_tokens'],i));raw=np.empty((len(rr),768),np.float32)
 with torch.inference_mode():
  for i in range(0,len(order),batchsize):
   jj=order[i:i+batchsize];batch=tok([texts[j] for j in jj],return_tensors='pt',padding=True,truncation=True,max_length=512,return_token_type_ids=False);raw[jj]=model(**batch).last_hidden_state[:,0,:].detach().cpu().to(torch.float32).numpy()
 return {'SPECTER2':raw},meta

def archive_rows(view,indices,inv):
 ref={};meta={};
 for ix in sorted({i//1000 for i in indices}):
  item=next(r for r in inv['shards'] if r['view']==view and r['shard_index']==ix);f=ROOT/item['file'];assert sha(f)==item['sha256'];jj=[i for i in indices if i//1000==ix]
  with zipfile.ZipFile(f) as z:
   keys={'CLS':'cls_raw.npy','Mean':'mean_raw.npy'} if view=='PubMedBERT' else {'SPECTER2':'raw.float32.npy'};arr={k:np.load(io.BytesIO(z.read(v)),allow_pickle=False) for k,v in keys.items()};status=rows(z.read('article_status.private.jsonl.gz' if view=='PubMedBERT' else 'status.private.jsonl.gz'))
   for i in jj:ref[i]={k:a[i%1000] for k,a in arr.items()};meta[i]=status[i%1000]
 return ref,meta

def run(view,start,stop,step=192):
 t=time.monotonic();verify_runtime();inv=json.loads((BASE/'reuse_preflight.private.json').read_text());delta=BASE/'changed_inputs.private.jsonl.gz';re=BASE/'reuse_map.private.jsonl.gz';assert sha(delta)==inv['files'][delta.name] and sha(re)==inv['files'][re.name];D=rows(delta.read_bytes());reuse=rows(re.read_bytes());assert len(D)==6497 and len(reuse)==50707;assert 0<=start<stop<=len(D);out=BASE/'blocks';out.mkdir(exist_ok=True)
 torch.set_num_threads(4);torch.set_num_interop_threads(1)
 if view=='PubMedBERT':model=BertModel.from_pretrained(str(BASE/'pubmedbert'),local_files_only=True).eval();tok=BertTokenizer.from_pretrained(str(BASE/'pubmedbert'),local_files_only=True,do_lower_case=True);fn=pub
 elif view=='SPECTER2':
  model,_=load_pinned_base(BASE/'specter2'/'base');w=pinned_weights_only(BASE/'specter2'/'adapter'/'pytorch_adapter.bin');
  for j,l in enumerate(model.encoder.layer):l.output=CandidateBertOutputAdapter(l.output,w,j).eval()
  model.requires_grad_(False);model.eval();del w;tok=BertTokenizerFast.from_pretrained(str(BASE/'specter2'/'base'),local_files_only=True);fn=specter
 else:raise ValueError(view)
 # Independent old input spot: 8 deterministic unchanged canonical indices across corpus.
 ix=[reuse[j]['row_index'] for j in np.linspace(0,len(reuse)-1,8,dtype=int)];orig=ROOT/'STAGE3_20261112_PRIVATE_FULL_PUBMEDBERT_INPUTS.zip';assert sha(orig)==OLD
 with zipfile.ZipFile(orig) as z:O=rows(z.read('full_pubmedbert_inputs.private.jsonl.gz'))
 old=[O[i] for i in ix];ref,oldmeta=archive_rows(view,ix,inv);new,md=fn(model,tok,old);err={}
 for k,arr in new.items():
  err[k]=float(np.max(np.abs(arr-np.stack([ref[i][k] for i in ix]))));assert err[k]<5e-5,(view,k,err[k])
 for i,m in zip(ix,md):
  for k,v in m.items():
   if k in oldmeta[i]:assert v==oldmeta[i][k],(view,k)
 print(view,'old numeric spot PASS',err,flush=True);del O,old,new,ref
 for lo in range(start,stop,step):
  hi=min(stop,lo+step);dest=out/f'{view}_{lo:05}_{hi:05}.zip'
  assert not dest.exists(),'refuse overwrite'
  block(view,lo,hi,D[lo:hi],dest,delta,model,tok,fn,ix,err)
  if (BASE/'STOP_AFTER_BLOCK').exists():
   print('STOP requested, checkpoint completed',flush=True);break

def block(view,start,stop,chosen,dest,delta,model,tok,fn,ix,err):
 t=time.monotonic()
 raw,meta=fn(model,tok,chosen);rr=[0,len(chosen)//2,len(chosen)-1];sample,sm=fn(model,tok,[chosen[i] for i in rr],1);err2={k:float(np.max(np.abs(a[rr]-sample[k]))) for k,a in raw.items()};assert max(err2.values())<5e-5;assert [meta[i] for i in rr]==sm
 payload={};records=[]
 for k,a in raw.items():
  n,u=normalize(a)
  for name,arr in [('raw',a),('norm',n),('unit',u)]:
   b=io.BytesIO();np.save(b,arr,allow_pickle=False);payload[f'{k}_{name}.npy']=b.getvalue()
 for r,m in zip(chosen,meta):
  assert th(r)==r['new_text_sha256'];records.append({**{k:r[k] for k in ['article_id','row_index','new_text_sha256','source_record_id','source_id','text_state','raw_export_sha256','raw_record_ordinal']},**m})
 payload['status.private.jsonl.gz']=gzip.compress((''.join(json.dumps(r,sort_keys=True,separators=(',',':'))+'\n' for r in records)).encode(),mtime=0)
 manifest={'schema':'stage3-wos-repair-delta-block/v1','view':view,'start':start,'stop':stop,'count':len(chosen),'delta_sha256':sha(delta),'corrected_input_zip_sha256':NEW,'weights':{'PubMedBERT':PW,'SPECTER2':SW,'proximity':SA},'runtime_lock_sha256':LOCK,'old_spot_rows':ix,'old_spot_max_abs':err,'independent_changed_spot_offsets':rr,'independent_changed_spot_max_abs':err2,'seconds':time.monotonic()-t,'files':{k:{'sha256':h(v),'bytes':len(v)} for k,v in payload.items()}}
 tmp=dest.with_suffix('.tmp');assert not tmp.exists()
 with zipfile.ZipFile(tmp,'x',compression=zipfile.ZIP_DEFLATED) as z:
  for k,b in payload.items():z.writestr(k,b)
  z.writestr('manifest.private.json',json.dumps(manifest,indent=2))
 with zipfile.ZipFile(tmp) as z:
  assert z.testzip() is None and all(h(z.read(k))==v['sha256'] for k,v in manifest['files'].items());assert rows(z.read('status.private.jsonl.gz'))==records
 os.chmod(tmp,0o600);tmp.rename(dest);print('BLOCK COMPLETE',view,start,stop,'seconds',round(time.monotonic()-t,1),'sha',sha(dest),flush=True)
if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),int(sys.argv[4]) if len(sys.argv)>4 else 192)
