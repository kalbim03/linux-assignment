import sys,json,hashlib, pathlib,platform,math
import numpy as np
import sklearn
from sklearn.ensemble import IsolationForest
# Usage: python reproduce_model.py /path/to/extracted-v3.1/workspace /new-output-directory
sys.path.insert(0,sys.argv[1])
from evaluate_v3 import records, PARAMS, NAMES
from phase15 import score
train=[r['vector'] for r in records('TRAIN') if r['normal_window']]
val=[r['vector'] for r in records('VALIDATION') if r['normal_window']]
test=list(records('TEST')); vectors=[r['vector'] for r in test if r['vector'] is not None]
m=IsolationForest(**PARAMS).fit(train); threshold=float(np.quantile(m.score_samples(val),.025))
trees=[]
for est,features in zip(m.estimators_,m.estimators_features_):
 t=est.tree_;trees.append([[int(features[f]) if f>=0 else -1,float(t.threshold[i]),int(t.children_left[i]),int(t.children_right[i]),int(t.n_node_samples[i])] for i,f in enumerate(t.feature)])
root=pathlib.Path(sys.argv[2]); root.mkdir(exist_ok=False); (root/'model').mkdir(); p=root/'model/forest.json'
obj={'source':'SIMULATED','features':NAMES,'threshold':threshold,'max_samples':int(m.max_samples_),'trees':trees,'training_count':len(train),'validation_count':len(val),'python':platform.python_version(),'sklearn':sklearn.__version__,'params':PARAMS,'recipe':'v3 evaluate_v3.py TRAIN 40..71 VALIDATION 80..91 TEST 110..125'}
p.write_text(json.dumps(obj,separators=(',',':')));p.with_suffix('.sha256').write_text(hashlib.sha256(p.read_bytes()).hexdigest()+'  forest.json\n')
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent));from live.forest import Forest
f=Forest(p); scores=m.score_samples(vectors); actual=np.array([f.score(dict(zip(NAMES,x))) for x in vectors]); err=float(np.max(np.abs(scores-actual))); assert err<1e-12 and np.array_equal(scores<threshold,actual<threshold),err
it=iter(actual); rows=[]
for r in test:
 c='NOT_READY' if r['vector'] is None else ('ANOMALY' if next(it)<threshold else 'NORMAL'); fusion='NOT_READY' if c=='NOT_READY' else ('ANOMALY' if 'ANOMALY' in (r['A'],r['B'],c) else 'NORMAL')
 rows.append({'truth':r['truth'],'status':{'C':c,'Fusion':fusion}})
report={'source':'SIMULATED','training_count':len(train),'validation_count':len(val),'test_count':len(test),'portable_score_max_abs_error':err,'metrics':{k:score(rows,k) for k in ('C','Fusion')},'threshold':threshold,'model_sha256':f.sha,'python':platform.python_version(),'sklearn':sklearn.__version__}
(root/'model/report.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
