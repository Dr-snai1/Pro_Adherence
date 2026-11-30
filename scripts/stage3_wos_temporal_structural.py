"""Replay structural temporal diagnostics affected by corrected source-year strata.
Reuse original graph/vector/partition bytes. No retraining or full graph refit.
Historical same-size refits whose sample membership did not change are reused.
"""
from pathlib import Path
import collections, gzip, hashlib, json, io, sys, shutil, types, zipfile
import numpy as np
OLD='05daf7a0859754b2f7a922190d28bdf5e95f261d44313c54fff846d117273232'
FIXED='9121ca7f6228d6dcf76d94e6c7809c77f1dea32abbc53595700e3d596053c4a4'
REFIT='261a10f42d35ea1dff6b134f3e272f87aadd695838735f287f6470e655cca074'
N=57204
def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def h(b):return hashlib.sha256(b).hexdigest()
def read_years(out):
    p=out/'publication_years.private.jsonl.gz';R=list(map(json.loads,gzip.open(p,'rt')));assert len(R)==N and len({r['article_id'] for r in R})==N and all(r['row_index']==i for i,r in enumerate(R));assert sum(r['text_state']=='title_only' for r in R)==1529 and sum(r['year'] is not None and r['year']<=2025 for r in R)==53227;return R
def load_verified(root,yearroot,out,source_dir):
    old=root/'STAGE3_20261127_PRIVATE_TEMPORAL_SAME_SIZE_DIAGNOSTICS.zip';assert sha(old)==OLD
    r=json.loads((yearroot/'year_replay_report.private.json').read_text());assert r['historical_temporal_archive_sha256']==OLD and r['new_frame_n']==53227 and r['changed_samples']==30
    for n,s in r['outputs'].items():assert sha(yearroot/n)==s
    p=out/'publication_years.private.jsonl.gz'
    if not p.exists():shutil.copyfile(yearroot/'publication_years.corrected.private.jsonl.gz',p)
    assert sha(p)==r['outputs']['publication_years.corrected.private.jsonl.gz']
    # Execute the exact original scientific functions with only two scoped input changes:
    # bypass old semantic loader (will be refreshed separately); use new date roster/frame.
    b=(source_dir/'stage3_temporal_fixed.py').read_bytes();assert h(b)==FIXED
    s=b.decode();a=s.index(' catp=root/');z=s.index(' nodep=root/',a);s=s[:a]+s[z:];assert s.count('assert len(parts)==28')==1 and s.count('assert ns==53229')==1
    s=s.replace('assert len(parts)==28','assert len(parts)==25').replace('assert ns==53229','assert ns==53227')
    m=types.ModuleType('stage3_temporal_fixed_structural');exec(compile(s,str(source_dir/'stage3_temporal_fixed.py'),'exec'),m.__dict__);m.yearrows=lambda root,out:read_years(out)
    return m,r,old

def verify_fixed(out,year_report):
    import csv
    report=json.loads((out/'temporal_fixed_report.private.json').read_text());assert report['partition_count']==25 and report['frame_n']==53227 and len(report['results'])==300 and report['year_roster_sha256']==sha(out/'publication_years.private.jsonl.gz')
    R=read_years(out);Y=np.array([r['year'] or 0 for r in R]);frame=(Y>0)&(Y<=2025)
    annual=collections.defaultdict(collections.Counter)
    with (out/'temporal_annual_counts.private.tsv').open(encoding='utf-8-sig') as f:
        for a in csv.DictReader(f,delimiter='\t'):annual[a['partition']][a['year']]+=int(a['count'])
    target=collections.Counter(str(int(y)) if y else 'unknown' for y in Y);assert len(annual)==25 and all(v==target for v in annual.values())
    by=collections.Counter();size=collections.Counter()
    with (out/'temporal_fixed_topics.private.tsv').open(encoding='utf-8-sig') as f:
        for a in csv.DictReader(f,delimiter='\t'):
            key=(a['partition'],a['slice_kind'],a['period']);by[key]+=int(a['n_in_slice']);size[key]=int(a['n'])
    assert by==size and len(by)==300
    for a in report['results']:
        assert a['n']==by[(a['name'],a['scope'],a['period'])] and a['repeats']==999
        assert a['uniform_seed']==int.from_bytes(hashlib.sha256(f"20261127|{a['name']}|{a['scope']}|{a['period']}|uniform".encode()).digest()[:8],'little')
    result=dict(status='STRUCTURAL_FIXED_TEMPORAL_VERIFIED',partitions=25,slices=300,frame_n=int(frame.sum()),source_sha256=FIXED,outputs={p.name:sha(p) for p in out.glob('temporal_*')},scope='unchanged structural membership; updated dates and source/text-state matched controls only; no full graph or embedding refit')
    (out/'structural_fixed_audit.private.json').write_text(json.dumps(result,indent=2));print(result,flush=True)

def fixed(root,yearroot,out,source_dir):
    assert not out.exists();out.mkdir(mode=0o700,parents=True);m,r,old=load_verified(root,yearroot,out,source_dir);m.run(root,out);verify_fixed(out,r)

def refit(root,yearroot,out,source_dir,kind):
    m,r,old=load_verified(root,yearroot,out,source_dir);R=read_years(out);b=(source_dir/'stage3_temporal_refit.py').read_bytes();assert h(b)==REFIT
    import stage3_temporal_refit as ref
    assert sha(Path(ref.__file__))==REFIT
    ref.PARTS,ref.PROJS,evidence=m.load(root,R,True,kind=='node2vec');ref.OUT=out
    with np.load(yearroot/'refit_samples.corrected.private.npz',allow_pickle=False) as z:all_samples={k:z[k].copy() for k in z.files}
    ref.SAMPLES={k:v for k,v in all_samples.items() if '_R' in k};assert len(ref.SAMPLES)==30
    if kind=='node2vec':ref.hdb_worker('node2vec')
    elif kind=='graphs':
        from stage3_leiden_graphs import source
        ids,A0=source(root/'STAGE3_20261111_PRIVATE_node2vec_graph.zip');ix={a:i for i,a in enumerate(ids)};perm=np.array([ix[r['article_id']] for r in R]);assert len(np.unique(perm))==N;ref.A=A0[perm,:][:,perm].tocsr();assert ref.A.nnz==328307;ref.graph_worker()
    else:raise ValueError(kind)
    j=out/f'refit_{kind}.private.json';p=out/f'refit_{kind}.private.npz';current=json.loads(j.read_text());assert sha(p)==current['assignments_sha256']
    with zipfile.ZipFile(old) as z:
        assert z.testzip() is None;oldj=json.loads(z.read(j.name));raw=z.read(p.name);assert h(raw)==oldj['assignments_sha256']
        with np.load(io.BytesIO(z.read('refit_samples.private.npz')),allow_pickle=False) as ss,np.load(io.BytesIO(raw),allow_pickle=False) as old_np,np.load(p,allow_pickle=False) as new_np:
            arrays={k:new_np[k].copy() for k in new_np.files};hist=[x for x in oldj['records'] if x['sample'].endswith('_H')]
            for x in hist:
                sid=x['sample'];assert np.array_equal(ss[sid],all_samples[sid]);key=f'{sid}__{x["mode"] if kind=="node2vec" else x["view"]}';y=old_np[key];assert ref.digest(y)==x['assignment_sha256'];arrays[key]=y.copy()
            assert len(arrays)==(66 if kind=='node2vec' else 99)
    records=hist+current['records'];assert len(records)==len(arrays)
    # Recount, ARI, assignment SHA for every reused and recomputed vector.
    for x in records:
        sid=x['sample'];key=f'{sid}__{x["mode"] if kind=="node2vec" else x["view"]}';p0=next(k for k in ref.PARTS if k['name']==x['partition']);y=arrays[key];d=ref.describe(y,p0['y'][all_samples[sid]],graph=kind=='graphs');assert all(d[k]==x[k] for k in d),key
    # Serialize a separate verified combined checkpoint; preserve new-only worker outputs.
    dst=out/f'refit_{kind}.combined.private.npz';np.savez_compressed(dst,**arrays)
    with np.load(dst,allow_pickle=False) as z:assert all(np.array_equal(z[k],v) for k,v in arrays.items())
    report=dict(status='STRUCTURAL_REFIT_TEMPORAL_VERIFIED',view=kind,records=records,assignments_sha256=sha(dst),reused_historical=len(hist),new_random=len(current['records']),source_sha256=REFIT,original_temporal_sha256=OLD,samples_sha256=sha(yearroot/'refit_samples.corrected.private.npz'),seconds=current['seconds'])
    (out/f'refit_{kind}.combined.private.json').write_text(json.dumps(report,indent=2,allow_nan=False));print(kind,'verified',len(hist),'historical reused',len(current['records']),'random refit',flush=True)
if __name__=='__main__':
    command,*a=sys.argv[1:];root,yearroot,out,source_dir=map(Path,a[:4]);fixed(root,yearroot,out,source_dir) if command=='fixed' else refit(root,yearroot,out,source_dir,command)
