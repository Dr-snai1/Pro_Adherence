"""Corrected Stage3 three owner-selected UMAP/EOM fits; no parameter selection.
Exact historical configuration and sklearn Prim backend. Private data local only.
Require the full verified corrected-matrix assembly, never a partial delta.
"""
from pathlib import Path
import collections, gzip, hashlib, json, os, sys, time
from importlib.metadata import version
import numpy as np
from threadpoolctl import threadpool_limits

N=57204
NEW='3e9cc957def7be8f9f8035bafd178a2ef90f5b549fa6fee38aed6b543bde693b'
CONFIG={
    'CLS':dict(run='U00-5-30-EOM',n_neighbors=30,seed=20261031,ms=5,mcs=30),
    'Mean':dict(run='U10-5-150-EOM',n_neighbors=100,seed=20261031,ms=5,mcs=150),
    'SPECTER2':dict(run='U17-10-150-EOM',n_neighbors=30,seed=20261115,ms=10,mcs=150),
}
VERSIONS={'numpy':'2.3.5','scipy':'1.17.0','scikit-learn':'1.8.0','numba':'0.65.1','umap-learn':'0.5.9.post2','pynndescent':'0.5.13'}
def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def jsonfile(p,x):
    with p.open('x') as f:json.dump(x,f,indent=2,sort_keys=True,allow_nan=False);f.write('\n')
    p.chmod(0o600)
def check_env():
    got={p:version(p) for p in VERSIONS};assert got==VERSIONS,got
    return got
def project(x,c):
    from umap import UMAP
    with threadpool_limits(limits=2):
        y=UMAP(n_neighbors=c['n_neighbors'],n_components=10,min_dist=0.,metric='cosine',random_state=c['seed'],transform_seed=c['seed'],n_jobs=1,init='spectral',low_memory=True,densmap=False).fit_transform(x)
    y=np.asarray(y,np.float32);assert y.shape==(len(x),10) and np.isfinite(y).all();return y
def fit(y,c):
    from sklearn.cluster._hdbscan.hdbscan import _hdbscan_prims,tree_to_labels
    y=np.asarray(y,dtype=np.float64,order='C');assert np.isfinite(y).all()
    with threadpool_limits(limits=2):
        tree=_hdbscan_prims(y,algo='kd_tree',min_samples=c['ms'],alpha=1.,metric='euclidean',leaf_size=40,n_jobs=2)
        l,p=tree_to_labels(tree,c['mcs'],cluster_selection_method='eom',allow_single_cluster=False,cluster_selection_epsilon=0,max_cluster_size=None)
    return np.asarray(l,np.int32),np.asarray(p,np.float32)
def summarize(l,p,only,mcs):
    assert l.shape==p.shape==only.shape and l.dtype==np.int32 and p.dtype==np.float32 and np.all(l>=-1)
    assert np.isfinite(p).all() and np.all((p>=0)&(p<=1)) and np.all(p[l<0]==0)
    c=collections.Counter(map(int,l[l>=0]));assert set(c)==set(range(len(c))) and all(v>=mcs for v in c.values())
    ids,counts=np.unique(l,return_counts=True);assert dict(zip(ids.tolist(),counts.tolist()))==dict(collections.Counter(map(int,l)))
    a=int((l>=0).sum());n=len(l);sizes=sorted(c.values(),reverse=True);assert sum(sizes)==a
    return dict(clusters=len(c),assigned=a,noise=n-a,largest_cluster=max(sizes,default=0),cluster_sizes=sizes,title_only_assigned=int(only[l>=0].sum()),title_only_noise=int(only[l<0].sum()))
def full_knn_overlap(x,y,seed,k=15,count=800):
    # Same full-candidate diagnostic and exact stable tie break as historical audit.
    a=np.asarray(x,dtype=np.float64);b=np.asarray(y,dtype=np.float64);a/=np.linalg.norm(a,axis=1)[:,None];bnorm=np.einsum('ij,ij->i',b,b)
    queries=np.sort(np.random.default_rng(seed+999).choice(len(a),size=count,replace=False));totals=[];ties=[0,0]
    with threadpool_limits(limits=2):
        for start in range(0,count,16):
            q=queries[start:start+16];scores=[-(a[q]@a.T),bnorm[q,None]+bnorm[None,:]-2*(b[q]@b.T)];ranks=[]
            for j,d in enumerate(scores):
                d[np.arange(len(q)),q]=np.inf;ids=np.argsort(d,axis=1,kind='stable')[:,:k+1];vals=np.take_along_axis(d,ids,axis=1);ties[j]+=int((vals[:,k-1]==vals[:,k]).sum());ranks.append(ids[:,:k])
            totals.extend(len(set(l)&set(r))/k for l,r in zip(*ranks))
    return {'query_count':count,'candidate_count':len(a),'k':k,'query_seed':seed+999,'shared_neighbor_fraction':float(np.mean(totals)),'exact_ties_at_k_boundary':{'source':ties[0],'projection':ties[1]},'scope':'same-view exact diagnostic, all candidates, not thematic validation'}
def check_input(root,view):
    mp=root/'manifest.private.json';m=json.loads(mp.read_text());assert m['status']=='FULL_CORRECTED_MATRICES_VERIFIED' and m['n']==N and m['corrected_input_zip_sha256']==NEW
    assert set(m['counts'])==set(CONFIG) and all(m['counts'][k]['reused']==50707 and m['counts'][k]['recomputed']==6497 for k in CONFIG)
    roster=root/'corrected_roster.private.jsonl.gz';x=root/(view+'_unit.npy')
    for p in (roster,x):assert sha(p)==m['files'][p.name]['sha256'] and p.stat().st_size==m['files'][p.name]['bytes']
    rows=list(map(json.loads,gzip.open(roster,'rt')));assert len(rows)==N and len({r['article_id'] for r in rows})==N and all(r['row_index']==i for i,r in enumerate(rows))
    only=np.array([r['text_state']=='title_only' for r in rows]);assert only.sum()==1529 and sum(r['recomputed'] for r in rows)==6497
    a=np.load(x,mmap_mode='r',allow_pickle=False);assert a.shape==(N,768) and a.dtype==np.float32
    for i in range(0,N,1000):
        u=a[i:i+1000].astype(np.float64);assert np.isfinite(u).all() and np.max(np.abs(np.einsum('ij,ij->i',u,u)-1))<2e-5
    return a,only,dict(assembly_manifest_sha256=sha(mp),roster_sha256=sha(roster),source_sha256=sha(x),corrected_input_zip_sha256=NEW)
def run(root,out,view):
    cfg=CONFIG[view];env=check_env();x,only,lineage=check_input(root,view);out=out/view;out.mkdir(mode=0o700,parents=True,exist_ok=True)
    proj=out/'projection.float32.npy';pm=out/'projection.private.json';dest=out/'assignments.private.npz';dm=out/'manifest.private.json'
    if proj.exists() or pm.exists():
        assert proj.exists() and pm.exists();r=json.loads(pm.read_text());assert r['config']==cfg and r['lineage']==lineage and r['runtime']==env and r['projection_sha256']==sha(proj)
        y=np.load(proj,allow_pickle=False);assert y.shape==(N,10) and y.dtype==np.float32 and np.isfinite(y).all()
    else:
        t=time.monotonic();y=project(x,cfg)
        with proj.open('xb') as f:np.save(f,y,allow_pickle=False)
        proj.chmod(0o600);jsonfile(pm,dict(config=cfg,lineage=lineage,runtime=env,projection_sha256=sha(proj),seconds=time.monotonic()-t))
    if dest.exists() or dm.exists():
        assert dest.exists() and dm.exists();r=json.loads(dm.read_text());assert r['config']==cfg and r['lineage']==lineage and r['projection_sha256']==sha(proj) and r['assignments_sha256']==sha(dest)
        with np.load(dest,allow_pickle=False) as z:assert summarize(z['labels'],z['strength'],only,cfg['mcs'])==r['summary']
        print(view,'verified existing',flush=True);return
    t=time.monotonic();l,p=fit(y,cfg);s=summarize(l,p,only,cfg['mcs']);assert l.shape==(N,)
    with dest.open('xb') as f:np.savez_compressed(f,labels=l,strength=p)
    dest.chmod(0o600)
    with np.load(dest,allow_pickle=False) as z:assert np.array_equal(l,z['labels']) and np.array_equal(p,z['strength']) and summarize(z['labels'],z['strength'],only,cfg['mcs'])==s
    diagnostic=full_knn_overlap(x,y,cfg['seed']);jsonfile(dm,dict(schema='stage3-wos-corrected-selected-partition/v1',config=cfg,lineage=lineage,runtime=env,projection_sha256=sha(proj),assignments_sha256=sha(dest),summary=s,full_candidate_knn_diagnostic=diagnostic,seconds=time.monotonic()-t,method='exact implicit Prim float64 Euclidean HDBSCAN, KDTree, EOM; UMAP cosine d10/min_dist0 spectral n_jobs1',scientific_validation=False));print(view,s,flush=True)
def test():
    from sklearn.cluster import HDBSCAN
    from sklearn.metrics import adjusted_rand_score
    check_env();rng=np.random.default_rng(4242);x=np.r_[rng.normal(0,.2,(60,10)),rng.normal(4,.2,(60,10)),rng.uniform(-6,8,(20,10))].astype(np.float32);c=dict(ms=5,mcs=8,n_neighbors=15,seed=20261031)
    l,p=fit(x,c);ref=HDBSCAN(min_samples=5,min_cluster_size=8,algorithm='kd_tree',metric='euclidean',n_jobs=2,copy=True).fit(x.astype(np.float64));assert np.array_equal(l<0,ref.labels_<0) and adjusted_rand_score(l,ref.labels_)==1 and np.allclose(p,ref.probabilities_,atol=1e-7);summarize(l,p,np.zeros(len(l),bool),8)
    y=project(x,c);z=project(x,c);assert np.array_equal(y,z);d=full_knn_overlap(x,y,c['seed'],count=20);assert d['candidate_count']==140 and 0<=d['shared_neighbor_fraction']<=1
    print('PASS synthetic pinned UMAP deterministic replay, exact Prim versus public HDBSCAN, independent label counts and full candidate diagnostic',flush=True)
if __name__=='__main__':
    if sys.argv[1]=='--test':test()
    else:run(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3])
