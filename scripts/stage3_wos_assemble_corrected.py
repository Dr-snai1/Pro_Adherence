"""Build corrected matrices from the fully audited delta and the immutable old shards.
No inference or clustering. Requires full checkpoint; preserves raw/norm/unit exactly.
"""
import io,json,zipfile,sys,gzip,collections
from pathlib import Path
import numpy as np
from stage3_wos_reuse_preflight import sha,h,rows,th,N,NEW,PW,SW,SA,OM,NM,OLD

VIEWS={'PubMedBERT':['CLS','Mean'],'SPECTER2':['SPECTER2']}
def load(z,k):return np.load(io.BytesIO(z.read(k)),allow_pickle=False)
def original_names(view,k):
    if view=='PubMedBERT':
        return [k.lower()+'_'+t+'.npy' for t in ('raw','norm','unit')]
    return ['raw.float32.npy','raw_l2_norm.float64.npy','unit.float32.npy']
def check_block(z,meta):
    assert z.testzip() is None and set(z.namelist())==set(meta['files'])|{'manifest.private.json'}
    for name,info in meta['files'].items():
        b=z.read(name);assert len(b)==info['bytes'] and h(b)==info['sha256']
def coverage(D,R,n):
    a=np.array([r['row_index'] for r in D],np.int64);b=np.array([r['row_index'] for r in R],np.int64)
    assert len(a)+len(b)==n and np.array_equal(np.sort(np.r_[a,b]),np.arange(n))
    assert len({r['article_id'] for r in D+R})==n
    assert np.all(np.diff(a)>0) and np.all(np.diff(b)>0)
    return a,b
def test():
    D=[{'row_index':i,'article_id':str(i)} for i in [1,4]]
    R=[{'row_index':i,'article_id':str(i)} for i in [0,2,3]]
    a,b=coverage(D,R,5)
    x=np.zeros((5,2),np.float32);old=np.arange(10,dtype=np.float32).reshape(5,2);new=np.array([[91,92],[93,94]],np.float32)
    x[b]=old[b];x[a]=new
    assert np.array_equal(x,[[0,1],[91,92],[4,5],[6,7],[93,94]])
    for d,r in [(D[:1],R),(D,R+[R[0]]),(D,[*R[:2],{'row_index':4,'article_id':'3'}])]:
        try:coverage(d,r,5)
        except AssertionError:pass
        else:raise AssertionError('incomplete/overlapping coverage accepted')
def run(root,work,checkpoint,out):
    test()
    inv=json.loads((work/'reuse_preflight.private.json').read_text())
    dp=work/'changed_inputs.private.jsonl.gz';rp=work/'reuse_map.private.jsonl.gz'
    assert sha(dp)==inv['files'][dp.name] and sha(rp)==inv['files'][rp.name]
    D,R=rows(dp.read_bytes()),rows(rp.read_bytes());assert len(D)==6497 and len(R)==50707
    di,ri=coverage(D,R,N)
    corrected=root/'STAGE3_20261127_PRIVATE_WOS_TEXT_RESTORATION.zip';assert sha(corrected)==NEW
    with zipfile.ZipFile(corrected) as z:
        cb=z.read('full_pubmedbert_inputs.private.jsonl.gz');assert h(cb)==NM;C=rows(cb)
    assert len(C)==N
    for r in D+R:
        i=r['row_index'];c=C[i]
        assert r['article_id']==c['article_id'] and r['source_record_id']==c['source_record_id']
        assert r.get('new_text_sha256',r.get('text_sha256'))==th(c)
    with zipfile.ZipFile(checkpoint) as z:
        cm=json.loads(z.read('checkpoint_manifest.private.json'))
        assert cm['status']=='ALL_DELTA_EMBEDDINGS_VERIFIED' and cm['complete_rows_by_model']=={'PubMedBERT':6497,'SPECTER2':6497}
        assert cm['corrected_input_zip_sha256']==NEW and cm['delta_sha256']==sha(dp) and cm['reuse_map_sha256']==sha(rp)
        assert cm['reuse_preflight_sha256']==sha(work/'reuse_preflight.private.json')
        assert z.testzip() is None
        for b in cm['blocks']:
            p=work/'blocks'/b['file'];assert sha(p)==b['sha256'] and h(z.read('blocks/'+b['file']))==b['sha256']
    # Fail before creating anything if any expected delta block is absent or inconsistent.
    for view,ks in VIEWS.items():
        bs=sorted([b for b in cm['blocks'] if b['view']==view],key=lambda b:b['start'])
        cursor=0
        for b in bs:
            assert b['start']==cursor and b['stop']<=len(D);cursor=b['stop']
            with zipfile.ZipFile(work/'blocks'/b['file']) as z:
                m=json.loads(z.read('manifest.private.json'));check_block(z,m)
                assert m['view']==view and m['start']==b['start'] and m['stop']==b['stop'] and m['weights']=={'PubMedBERT':PW,'SPECTER2':SW,'proximity':SA}
                A=rows(z.read('status.private.jsonl.gz'))
                assert [(x['row_index'],x['article_id'],x['new_text_sha256']) for x in A]==[(x['row_index'],x['article_id'],x['new_text_sha256']) for x in D[b['start']:b['stop']]]
        assert cursor==len(D)
    assert not out.exists()
    out.mkdir(mode=0o700,parents=True)
    files={};stats={};unchanged=np.zeros(N,bool);unchanged[ri]=True
    for view,ks in VIEWS.items():
        for k in ks:
            mats={}
            for typ in ['raw','norm','unit']:
                name=k+'_'+typ+'.npy';mats[typ]=np.lib.format.open_memmap(out/name,mode='w+',dtype=np.float64 if typ=='norm' else np.float32,shape=(N,) if typ=='norm' else (N,768))
            filled=np.zeros(N,np.uint8);source_counts=collections.Counter()
            for sh in [s for s in inv['shards'] if s['view']==view]:
                p=root/sh['file'];assert sha(p)==sh['sha256']
                lo=sh['start'];hi=lo+sh['count'];idx=np.flatnonzero(unchanged[lo:hi]);assert len(idx)==sh['reuse_rows'];assert not filled[lo+idx].any()
                with zipfile.ZipFile(p) as z:
                    for typ,nm in zip(['raw','norm','unit'],original_names(view,k)):
                        a=load(z,nm);assert a.shape[0]==hi-lo and a.dtype==mats[typ].dtype;mats[typ][lo+idx]=a[idx]
                filled[lo+idx]=1;source_counts['reused']+=len(idx)
            for b in cm['blocks']:
                if b['view']!=view:continue
                idx=di[b['start']:b['stop']];assert not filled[idx].any()
                with zipfile.ZipFile(work/'blocks'/b['file']) as z:
                    for typ in mats:
                        a=load(z,k+'_'+typ+'.npy');assert a.shape[0]==len(idx) and a.dtype==mats[typ].dtype;mats[typ][idx]=a
                filled[idx]=1;source_counts['recomputed']+=len(idx)
            assert np.all(filled==1) and source_counts=={'reused':50707,'recomputed':6497}
            for a in mats.values():a.flush()
            del mats
            # Independent exact comparison after serialization.
            A={t:np.load(out/(k+'_'+t+'.npy'),mmap_mode='r',allow_pickle=False) for t in ['raw','norm','unit']}
            for sh in [s for s in inv['shards'] if s['view']==view]:
                lo=sh['start'];idx=np.flatnonzero(unchanged[lo:lo+sh['count']])
                with zipfile.ZipFile(root/sh['file']) as z:
                    for t,nm in zip(['raw','norm','unit'],original_names(view,k)):
                        assert np.array_equal(A[t][lo+idx],load(z,nm)[idx])
            for b in cm['blocks']:
                if b['view']!=view:continue
                idx=di[b['start']:b['stop']]
                with zipfile.ZipFile(work/'blocks'/b['file']) as z:
                    assert all(np.array_equal(A[t][idx],load(z,k+'_'+t+'.npy')) for t in A)
            maxerr=0.
            for lo in range(0,N,1000):
                raw=A['raw'][lo:lo+1000].astype(np.float64);norm=A['norm'][lo:lo+1000];unit=A['unit'][lo:lo+1000].astype(np.float64)
                assert np.isfinite(raw).all() and np.isfinite(norm).all() and np.isfinite(unit).all() and np.all(norm>0)
                assert np.allclose(np.sqrt(np.einsum('ij,ij->i',raw,raw)),norm,rtol=1e-10,atol=1e-10)
                assert np.allclose(raw,unit*norm[:,None],rtol=3e-6,atol=3e-6)
                maxerr=max(maxerr,float(np.max(np.abs(np.einsum('ij,ij->i',unit,unit)-1))))
            assert maxerr<2e-5
            del A
            for t in ['raw','norm','unit']:
                p=out/(k+'_'+t+'.npy');files[p.name]={'sha256':sha(p),'bytes':p.stat().st_size}
            stats[k]={**dict(source_counts),'max_unit_squared_l2_error':maxerr}
    roster=out/'corrected_roster.private.jsonl.gz'
    with roster.open('xb') as f,gzip.GzipFile(filename='',fileobj=f,mode='wb',mtime=0) as g:
        for i,r in enumerate(C):g.write((json.dumps({'row_index':i,'article_id':r['article_id'],'text_state':r['text_state'],'source_record_id':r['source_record_id'],'text_sha256':th(r),'recomputed':not bool(unchanged[i])},sort_keys=True,separators=(',',':'))+'\n').encode())
    files[roster.name]={'sha256':sha(roster),'bytes':roster.stat().st_size}
    assert len(rows(roster.read_bytes()))==N
    manifest={'schema':'stage3-wos-corrected-matrix-assembly/v1','status':'FULL_CORRECTED_MATRICES_VERIFIED','n':N,'corrected_input_zip_sha256':NEW,'complete_delta_checkpoint_sha256':sha(checkpoint),'reuse_preflight_sha256':sha(work/'reuse_preflight.private.json'),'counts':stats,'files':files,'clustering_executed':False,'verification':'exact independent raw/norm/unit readback against every original reused row and every recomputed delta row; disjoint exhaustive ID/text coverage and normalization invariants'}
    (out/'manifest.private.json').write_text(json.dumps(manifest,indent=2));print(json.dumps(manifest,indent=2),flush=True)
if __name__=='__main__':
    if sys.argv[1]=='--test':test();print('PASS synthetic coverage and placement')
    else:run(*map(Path,sys.argv[1:5]))
