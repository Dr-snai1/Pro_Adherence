"""Provisional English TF-IDF titles for only the three corrected selected partitions.
Same original title-only analyzer, stop words, weighting, support and naming rule.
No semantic validation, no parameter selection, no private data in source.
"""
from pathlib import Path
import collections, gzip, hashlib, json, math, re, sys, zipfile
import numpy as np
from scipy.sparse import csr_matrix
from sklearn.feature_extraction.text import TfidfVectorizer, ENGLISH_STOP_WORDS
from stage3_wos_selected_refit import CONFIG,N,NEW,sha,check_env
STOP=set(ENGLISH_STOP_WORDS)|set('study studies trial trials analysis analyses systematic review reviews meta research results effect effects association associations based using randomized randomised controlled prospective retrospective cross sectional cohort patients patient treatment treatments therapy therapies medication medications adherence related clinical evaluation assessment impact factors factor outcomes outcome role data evidence approach approaches among use health'.split())
def analyzer(text):
    tokens=re.findall(r'\b[a-zA-Z][a-zA-Z0-9]+\b',text.lower());keep=[t not in STOP for t in tokens]
    return [t for t,k in zip(tokens,keep) if k]+[tokens[i]+' '+tokens[i+1] for i in range(len(tokens)-1) if keep[i] and keep[i+1]]
def features(titles):
    v=TfidfVectorizer(analyzer=analyzer,min_df=3,max_df=.65,max_features=35000,sublinear_tf=True,dtype=np.float32);X=v.fit_transform(titles).tocsr();terms=v.get_feature_names_out();B=X.copy();B.data[:]=1;gdf=np.asarray(B.sum(axis=0)).ravel();return X,B,gdf,terms

def annotate(X,B,gdf,terms,labels,only):
    nall=X.shape[0];labels=np.asarray(labels,np.int32);assert labels.shape==only.shape==(nall,) and labels.min()>=-1
    ids,sz=np.unique(labels[labels>=0],return_counts=True);row=np.flatnonzero(labels>=0);grp=np.searchsorted(ids,labels[row]);G=csr_matrix((np.ones(len(row),dtype=np.float32),(grp,row)),shape=(len(ids),nall));S=(G@X).tocsr();F=(G@B).tocsr();assert np.array_equal(np.asarray(G.sum(axis=1)).ravel().astype(int),sz);S.sort_indices();F.sort_indices();assert np.array_equal(S.indices,F.indices) and np.array_equal(S.indptr,F.indptr)
    oc=np.bincount(grp,weights=only[row],minlength=len(ids)).astype(int);records=[]
    for j,(cid,n) in enumerate(zip(ids,sz)):
        s=slice(S.indptr[j],S.indptr[j+1]);ix=S.indices[s];freq=F.data[s];share=freq/n;lift=share/(gdf[ix]/nall);score=S.data[s]/n*np.log1p(lift)
        eligible=np.flatnonzero((freq>=max(2,math.ceil(.03*n)))&(lift>1));fallback=not len(eligible)
        if fallback:eligible=np.flatnonzero(freq>=2)
        order=sorted(eligible,key=lambda t:(-float(score[t]),str(terms[ix[t]])))[:30];chosen=[];used=set()
        for t in order:
            words=set(terms[ix[t]].split())
            if words&used:continue
            chosen.append(t);used|=words
            if len(chosen)==2:break
        name=' / '.join(str(terms[ix[t]]) for t in chosen) or 'Unclear topic';first=float(share[order[0]]) if order else 0.;firstlift=float(lift[order[0]]) if order else 0.
        flags=[]
        if n/nall>=.2:flags.append('Крупный ≥20% корпуса')
        if first<.1 or fallback:flags.append('Слабая терминологическая опора')
        if oc[j]/n>=.8:flags.append('≥80% title-only')
        # Independent selected term support and size check from original sparse rows.
        rr=np.flatnonzero(labels==cid);assert len(rr)==n and int(only[rr].sum())==oc[j]
        top=[]
        for t in order[:8]:
            q=int(ix[t]);assert int(B[rr,q].sum())==int(freq[t]);assert np.isclose(float(X[rr,q].sum())/n,float(S.data[s][t])/n,atol=1e-6)
            top.append(dict(term=str(terms[q]),document_count=int(freq[t]),share=float(share[t]),lift=float(lift[t])))
        records.append(dict(cluster_id=int(cid),n=int(n),label=name,top_terms=top,leading_term_share=first,leading_term_lift=firstlift,title_only=int(oc[j]),flags=flags or ['Автоматическая метка']))
    assert sum(c['n'] for c in records)==int((labels>=0).sum()) and len(records)==len(ids)
    return sorted(records,key=lambda r:(-r['n'],r['cluster_id']))

def run(inputs,matrices,clusters,out):
    check_env();assert sha(inputs)==NEW;manifest=json.loads((matrices/'manifest.private.json').read_text());assert manifest['status']=='FULL_CORRECTED_MATRICES_VERIFIED' and manifest['corrected_input_zip_sha256']==NEW
    roster=matrices/'corrected_roster.private.jsonl.gz';assert sha(roster)==manifest['files'][roster.name]['sha256'];R=list(map(json.loads,gzip.open(roster,'rt')))
    with zipfile.ZipFile(inputs) as z:
        assert z.testzip() is None;b=z.read('full_pubmedbert_inputs.private.jsonl.gz');assert hashlib.sha256(b).hexdigest()=='1a81e38402c188a83d95eadb913cbc0284fea0b5df2aaadbd542d23f83871070';C=list(map(json.loads,gzip.decompress(b).splitlines()))
    assert len(C)==len(R)==N and all((r['article_id'],r['text_state'],r['source_record_id'])==(c['article_id'],c['text_state'],c['source_record_id']) for r,c in zip(R,C));titles=[c['title'] or '' for c in C];only=np.array([r['text_state']=='title_only' for r in R]);assert only.sum()==1529;del C
    X,B,gdf,terms=features(titles);del titles
    result=[]
    for view,cfg in CONFIG.items():
        p=clusters/view;m=json.loads((p/'manifest.private.json').read_text());a=p/'assignments.private.npz';assert m['config']==cfg and m['lineage']['assembly_manifest_sha256']==sha(matrices/'manifest.private.json') and m['lineage']['roster_sha256']==sha(roster) and sha(a)==m['assignments_sha256']
        with np.load(a,allow_pickle=False) as z:l=z['labels']
        r=annotate(X,B,gdf,terms,l,only);assert len(r)==m['summary']['clusters'] and sum(x['n'] for x in r)==m['summary']['assigned']
        result.append(dict(view=view,run=cfg['run'],assignments_sha256=sha(a),clusters=r,noise=m['summary']['noise']))
    report=dict(schema='stage3-wos-corrected-selected-tfidf/v1',status='PROVISIONAL_LABELS_TECHNICALLY_VERIFIED',n=N,source_sha256=NEW,roster_sha256=sha(roster),vocabulary=len(terms),nonempty_tfidf_rows=int(sum(np.diff(X.indptr)>0)),method='same title-only TF-IDF rule as 2026-11-27 source; mean TF-IDF times log1p prevalence lift; support max(2,ceil(.03*n)) and lift>1; fallback support 2; two nonoverlapping terms',stop_words=sorted(STOP),partitions=result,scientific_validation=False)
    with out.open('x') as f:json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
    out.chmod(0o600);assert json.loads(out.read_text())==report;print('verified labels',[(r['run'],len(r['clusters'])) for r in result],flush=True)

def test():
    titles=['heart rhythm tachycardia']*12+['asthma pulmonary spirometry']*12+['unrelated title']*3;labels=np.r_[np.zeros(12),np.ones(12),np.full(3,-1)].astype(np.int32);X,B,gdf,t=features(titles);r=annotate(X,B,gdf,t,labels,np.zeros(27,bool));assert len(r)==2 and all(x['n']==12 and x['label']!='Unclear topic' for x in r);assert all(x['leading_term_lift']>1 for x in r);print('synthetic TFIDF PASS',flush=True)
if __name__=='__main__':
    if sys.argv[1]=='--test':test()
    else:run(*map(Path,sys.argv[1:]))
