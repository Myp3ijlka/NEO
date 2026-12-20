from actions import distance
def share(i,positions,memories,alive):
    sent=[]
    for j,other in enumerate(memories):
        if j==i or not alive[j] or distance(positions[i],positions[j])>1: continue
        for key,(gain,count) in memories[i].delta():
            if count<3:continue
            ident=f'{i}|{key}';prior=other.data['inbox'].get(ident,(0,0))
            if count<=prior[1]: continue
            other.data['inbox'][ident]=[gain,count]
            sent.append(dict(from_agent=i,to_agent=j,key=key,gain=gain,samples=count))
    return sent
