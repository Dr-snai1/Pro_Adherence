"""Corrected three selected semantic views: fixed temporal composition and same-size refit.
Reuses exact 2026-11-27 temporal kernels; only changes inputs and frame size.
Run after full corrected matrices, selected EOM memberships and provisional names.
"""
from pathlib import Path
import collections, csv, gzip, hashlib, json, shutil, sys, types
import numpy as np
from stage3_wos_selected_refit import CONFIG,NEW,N,sha
from stage3_wos_temporal_structural import read_years,FIXED,REFIT,OLD,h

def load_parts(matrix,clusters,catalog,yearroot):
    roster=matrix/'corrected_roster.private.jsonl.gz';m=json.loads((matrix/'manifest.private.json').read_text());assert m['status']=='FULL_CORRECTED_MATRICES_VERIFIED' and m['corrected_input_zip_sha256']==NEW and sha(roster)==m['files'][roster.name]['sha256']
    cat=json.loads(catalog.read_text());assert cat['status']=='PROVISIONAL_LABELS_TECHNICALLY_VERIFIED' and cat['roster_sha256']==sha(roster) and cat['source_sha256']==NEW and cat['n']==N
    year_report=json.loads((yearroot/'year_replay_report.private.json').read_text());assert year_report['source_sha256']==NEW and year_report['new_frame_n']==53227 and year_report['historical_temporal_archive_sha256']==OLD
    for name,digest in year_report['outputs'].items():assert sha(yearroot/name)==digest
    R=list(map(json.loads,gzip.open(roster,'rt')));Y=list(map(json.loads,gzip.open(yearroot/'publication_years.corrected.private.jsonl.gz','rt')));assert len(R)==len(Y)==N and all((r['row_index'],r['article_id'],r['text_state'])==(y['row_index'],y['article_id'],y['text_state']) for r,y in zip(R,Y))
    parts=[];projs={};evidence=dict(assembly_manifest_sha256=sha(matrix/'manifest.private.json'),catalog_sha256=sha(catalog),year_replay_report_sha256=sha(yearroot/'year_replay_report.private.json'))
    for v,c in CONFIG.items():
        q=clusters/v;mm=json.loads((q/'manifest.private.json').read_text());p=q/'projection.float32.npy';a=q/'assignments.private.npz';assert mm['config']==c and mm['lineage']['roster_sha256']==sha(roster) and mm['lineage']['assembly_manifest_sha256']==evidence['assembly_manifest_sha256'];assert sha(p)==mm['projection_sha256'] and sha(a)==mm['assignments_sha256']
        entry=next(z for z in cat['partitions'] if z['view']==v);assert entry['run']==c['run'] and entry['assignments_sha256']==sha(a)
        with np.load(a,allow_pickle=False) as z:y=z['labels']
        labels={x['cluster_id']:x['label'] for x in entry['clusters']};assert y.shape==(N,) and set(np.unique(y[y>=0]).tolist())==set(labels) and all(int((y==x['cluster_id']).sum())==x['n'] for x in entry['clusters']) and int((y<0).sum())==entry['noise']
        X=np.load(p,mmap_mode='r',allow_pickle=False);assert X.shape==(N,10) and X.dtype==np.float32 and np.isfinite(X).all();projs[v]=X
        parts.append(dict(name=c['run'],view=v,algorithm='HDBSCAN',approved=True,labels=labels,y=y,ms=c['ms'],mcs=c['mcs'],config=c));evidence[v]=dict(manifest_sha256=sha(q/'manifest.private.json'),assignment_sha256=sha(a),projection_sha256=sha(p))
    return parts,projs,evidence

def run(matrix,clusters,catalog,yearroot,out,source_dir):
    assert not out.exists();out.mkdir(mode=0o700,parents=True);parts,projs,evidence=load_parts(matrix,clusters,catalog,yearroot)
    shutil.copyfile(yearroot/'publication_years.corrected.private.jsonl.gz',out/'publication_years.private.jsonl.gz')
    b=(source_dir/'stage3_temporal_fixed.py').read_bytes();assert h(b)==FIXED;s=b.decode();assert s.count('assert ns==53229')==1;s=s.replace('assert ns==53229','assert ns==53227')
    m=types.ModuleType('stage3_temporal_fixed_semantic');exec(compile(s,str(source_dir/'stage3_temporal_fixed.py'),'exec'),m.__dict__);m.yearrows=lambda root,out:read_years(out);m.load=lambda root,R:(parts,projs,evidence);m.run(matrix,out)
    report=json.loads((out/'temporal_fixed_report.private.json').read_text());assert report['partition_count']==3 and len(report['results'])==36 and report['frame_n']==53227
    # Independent serialized topic / annual count accounting.
    by=collections.Counter();size={}
    with (out/'temporal_fixed_topics.private.tsv').open(encoding='utf-8-sig') as f:
        for a in csv.DictReader(f,delimiter='\t'):k=(a['partition'],a['slice_kind'],a['period']);by[k]+=int(a['n_in_slice']);size[k]=int(a['n'])
    assert dict(by)==size and len(by)==36
    R=read_years(out);Y=np.array([r['year'] or 0 for r in R]);target=collections.Counter(str(int(y)) if y else 'unknown' for y in Y);annual=collections.defaultdict(collections.Counter)
    with (out/'temporal_annual_counts.private.tsv').open(encoding='utf-8-sig') as f:
        for a in csv.DictReader(f,delimiter='\t'):annual[a['partition']][a['year']]+=int(a['count'])
    assert len(annual)==3 and all(a==target for a in annual.values())
    # Refits are conditional on corrected full-corpus geometry, not historical embedding training.
    import stage3_temporal_refit as ref
    assert sha(Path(ref.__file__))==REFIT;ref.PARTS=parts;ref.PROJS=projs;ref.OUT=out
    with np.load(yearroot/'refit_samples.corrected.private.npz',allow_pickle=False) as z:ref.SAMPLES={k:z[k].copy() for k in z.files}
    assert len(ref.SAMPLES)==33
    for v in CONFIG:
        ref.hdb_worker(v);p=next(x for x in parts if x['view']==v);j=json.loads((out/f'refit_{v}.private.json').read_text());a=out/f'refit_{v}.private.npz';assert sha(a)==j['assignments_sha256'] and len(j['records'])==66
        with np.load(a,allow_pickle=False) as z:
            assert len(z.files)==66
            for rr in j['records']:
                sid=rr['sample'];l=z[f'{sid}__{rr["mode"]}'];d=ref.describe(l,p['y'][ref.SAMPLES[sid]]);assert all(d[k]==rr[k] for k in d)
    result=dict(status='SEMANTIC_TEMPORAL_TECHNICALLY_VERIFIED',fixed_partitions=3,fixed_slices=36,refit_samples=33,refit_partitions=198,evidence=evidence,files={p.name:sha(p) for p in out.iterdir() if p.is_file()},scientific_validation=False)
    (out/'semantic_temporal_audit.private.json').write_text(json.dumps(result,indent=2));print(result,flush=True)
if __name__=='__main__':run(*map(Path,sys.argv[1:]))
