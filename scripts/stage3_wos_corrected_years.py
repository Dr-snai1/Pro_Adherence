"""Replay the established selected-source publication-year policy on the corrected text roster."""
import collections as C, gzip, hashlib, json, sys, zipfile
from pathlib import Path
import numpy as np

def sha(p):
    with open(p,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def digest(a):return hashlib.sha256(np.asarray(a,np.int32).tobytes()).hexdigest()
def seed(*a):return int.from_bytes(hashlib.sha256('|'.join(map(str,(20261127,*a))).encode()).digest()[:8],'little')
def run(corrected,temporal,out):
    assert sha(corrected)=='3e9cc957def7be8f9f8035bafd178a2ef90f5b549fa6fee38aed6b543bde693b'
    assert sha(temporal)=="05daf7a0859754b2f7a922190d28bdf5e95f261d44313c54fff846d117273232"
    with zipfile.ZipFile(corrected) as z,zipfile.ZipFile(temporal) as t:
        assert z.testzip() is None and t.testzip() is None
        a=z.read('publication_years.private.jsonl.gz'); b=z.read('full_pubmedbert_inputs.private.jsonl.gz');assert a==t.read('publication_years.private.jsonl.gz')
        assert hashlib.sha256(a).hexdigest()=='831ff9418da9b0c711dcd2fc7612785a79a21c8147f3e2a6396cd17fd8dca5ba' and hashlib.sha256(b).hexdigest()=='1a81e38402c188a83d95eadb913cbc0284fea0b5df2aaadbd542d23f83871070'
        old=list(map(json.loads,gzip.decompress(a).splitlines()));new=list(map(json.loads,gzip.decompress(b).splitlines()));old_s=t.read('refit_samples.private.npz');old_meta=json.loads(t.read('refit_sampling.private.json'))
    assert len(old)==len(new)==57204 and len({r['article_id'] for r in old})==57204
    rank={'pubmed':0,'woscc':1,'apa_psycinfo':2};counts=C.Counter();result=[]; changes=[]
    for i,(r,c) in enumerate(zip(old,new)):
        assert r['row_index']==i and r['article_id']==c['article_id']
        src=r['source_years'];chosen=c['source_record_id'];selected=[s for s in src if s['source_record_id']==chosen];assert len(selected)==1 and selected[0]['source']==c['source_id']
        known=[s for s in src if s['year'] is not None];used=selected[0] if selected[0]['year'] is not None else min(known,key=lambda s:(rank[s['source']],s['source_record_id']),default=None)
        # Independent sorting replay: prioritize dated selected source before source priority.
        other=sorted(known,key=lambda s:(s['source_record_id']!=chosen,rank[s['source']],s['source_record_id']));assert used==(other[0] if other else None)
        old_used=next((s for s in src if s['source_record_id']==r['year_source_record_id']),None);assert (old_used['year'] if old_used else None)==r['year']
        v={**r,'year':used['year'] if used else None,'year_source_record_id':used['source_record_id'] if used else None,'year_source':used['source'] if used else None,'selected_source':c['source_id'],'text_state':c['text_state']}
        for k in ('year','year_source_record_id','selected_source','text_state'):counts[k+'_changed']+=r[k]!=v[k]
        if v['year']!=r['year']:changes.append({'row_index':i,'article_id':r['article_id'],'old_year':r['year'],'new_year':v['year']})
        result.append(v)
    assert counts['year_changed']==3 and counts['year_source_record_id_changed']==227
    out.mkdir(mode=0o700,exist_ok=False); path=out/'publication_years.corrected.private.jsonl.gz'
    with path.open('xb') as raw,gzip.GzipFile(filename='',fileobj=raw,mode='wb',mtime=0) as z:
        for r in result:z.write((json.dumps(r,separators=(',',':'))+'\n').encode())
    assert list(map(json.loads,gzip.open(path,'rt')))==result
    Y=np.array([r['year'] or 0 for r in result]);O=np.array([r['year'] or 0 for r in old]);frame=np.flatnonzero((Y>0)&(Y<=2025));old_frame=np.flatnonzero((O>0)&(O<=2025));assert len(frame)==53227 and len(old_frame)==53229
    import io
    samples={};sample_info=[]
    with np.load(io.BytesIO(old_s),allow_pickle=False) as saved:
        for cut in (2000,2005,2010):
            hist=np.flatnonzero((Y>0)&(Y<=cut)).astype(np.int32);old_hist=np.flatnonzero((O>0)&(O<=cut)).astype(np.int32);assert np.array_equal(saved[f'{cut}_H'],old_hist)
            for rep in range(11):
                key=f'{cut}_H' if rep==0 else f'{cut}_R{rep:02d}';sd=seed('refit',cut,rep) if rep else None
                ix=hist if rep==0 else np.sort(np.random.default_rng(sd).choice(frame,len(hist),replace=False)).astype(np.int32)
                old_ix=old_hist if rep==0 else np.sort(np.random.default_rng(sd).choice(old_frame,len(old_hist),replace=False)).astype(np.int32)
                assert np.array_equal(old_ix,saved[key]),key
                assert len(ix)==len(np.unique(ix))==len(hist) and np.all(np.isin(ix,frame))
                samples[key]=ix;sample_info.append({'sample':key,'n':len(ix),'seed':sd,'sha256':digest(ix),'old_sha256':digest(old_ix),'membership_changed':not np.array_equal(ix,old_ix)})
    np.savez_compressed(out/'refit_samples.corrected.private.npz',**samples)
    with np.load(out/'refit_samples.corrected.private.npz',allow_pickle=False) as z:assert all(np.array_equal(z[k],v) for k,v in samples.items())
    report={'schema':'stage3-wos-corrected-year-replay/v1','source_sha256':sha(corrected),'historical_temporal_archive_sha256':sha(temporal),'year_counts':dict(counts),'changes':changes,'old_frame_n':len(old_frame),'new_frame_n':len(frame),'historical_cut_sizes':{str(c):len(samples[f'{c}_H']) for c in (2000,2005,2010)},'samples':sample_info,'changed_samples':sum(s['membership_changed'] for s in sample_info),'annual_counts':dict(C.Counter(str(r['year']) for r in result)),'outputs':{p.name:sha(p) for p in out.iterdir()},'status':'YEAR_AND_REFIT_SAMPLE_REPLAY_VERIFIED_NO_CLUSTERING','policy':'same selected-source year fallback and seed as original temporal analysis; new source and text state require re-evaluation of stratified controls; structural embeddings/graphs unchanged; changed temporal subsets require rerun'}
    (out/'year_replay_report.private.json').write_text(json.dumps(report,indent=2));print({k:v for k,v in report.items() if k in ['year_counts','old_frame_n','new_frame_n','historical_cut_sizes','changed_samples','status']})
if __name__=='__main__':run(*map(Path,sys.argv[1:]))
