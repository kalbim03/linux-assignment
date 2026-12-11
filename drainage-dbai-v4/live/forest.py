"""Portable Isolation Forest scorer: no pickle or sklearn required at runtime."""
import json, math, struct, hashlib
from pathlib import Path
from .core import NAMES

def f32(x): return struct.unpack('f',struct.pack('f',x))[0]
def average(n):
    return 0.0 if n<=1 else 1.0 if n==2 else 2*(math.log(n-1)+0.5772156649015329)-2*(n-1)/n
class Forest:
    def __init__(self, path):
        blob=Path(path).read_bytes(); self.sha=hashlib.sha256(blob).hexdigest()
        expected=Path(path).with_suffix('.sha256').read_text().split()[0]
        if self.sha!=expected: raise ValueError('model checksum mismatch')
        m=json.loads(blob); self.trees=m['trees']; self.threshold=m['threshold']; self.meta=m
        if m['source']!='SIMULATED' or tuple(m['features'])!=NAMES or not self.trees: raise ValueError('model metadata')
        self.den=len(self.trees)*average(m['max_samples'])
    def score(self, values):
        x=[f32(values[k]) for k in NAMES]; depth=0.0
        for tree in self.trees:
            i=0; d=0
            while tree[i][0]>=0:
                feature,threshold,left,right,_=tree[i]; i=left if x[feature]<=threshold else right; d+=1
            depth+=d+average(tree[i][4])
        return -(2**(-depth/self.den))
