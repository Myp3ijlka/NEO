"""Observation-only generalization: compare constant and split models.
Models are selected by penalized binomial likelihood, not world rules.
"""
import math

def fit(data,kind):
    rows=sorted((int(k.split(':')[1]),g,n) for k,(g,n) in data.items() if k.startswith(kind+':') and n>0)
    if not rows:return None
    def group(rs):
        g=sum(r[1] for r in rs);n=sum(r[2] for r in rs);p=(g+.5)/(n+1)
        return p,n,-g*math.log(p)-(n-g)*math.log1p(-p)
    p,n,loss=group(rows);best=(loss+.5*math.log(n+1),None,[(p,n)])
    for i in range(1,len(rows)):
        a,b=group(rows[:i]),group(rows[i:]);score=a[2]+b[2]+1.5*math.log(n+1)
        if score<best[0]:best=(score,rows[i][0],[a[:2],b[:2]])
    return best

def estimate(model,level):
    if model is None:return 0.,0
    _,split,groups=model
    return groups[int(split is not None and level>=split)]
