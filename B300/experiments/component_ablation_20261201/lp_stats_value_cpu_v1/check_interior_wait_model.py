"""CPU abstract DAG check only; NOT a proof of CUDA barrier legality."""
import json
from collections import defaultdict,deque
from pathlib import Path

def build(n,tiles,skip_interior):
    edges=defaultdict(set);nodes=set()
    def node(k,t,s,j=-1):
        x=(k,t,s,j);nodes.add(x);return x
    def edge(a,b):edges[a].add(b)
    for t in range(tiles):
        for s in (0,1):
            init=node('init_O',t,s);enter=node('enter',t,s)
            if t:
                edge(node('final_consumed',t-1,s),enter)
                edge(node('final_O_returned',t-1,s),init)
            for j in range(n):
                a=node('stats_arrive',t,s,j);c=node('corr',t,s,j)
                q=node('QK_done',t,s,j);pub=node('P_publish',t,s,j);pv=node('PV_done',t,s,j)
                edge(enter,a);edge(q,a);edge(a,pub);edge(a,c);edge(pub,pv)
                edge(init if j==0 else c,pv)
                if j:
                    edge(node('PV_done',t,s,j-1),q)
                if s==1:edge(node('corr',t,0,j),c)
                elif j:edge(node('corr',t,1,j-1),c)
                if j==0:
                    release=node('corr',t,0,0) if s==0 else (node('corr',t,0,1) if n>1 else node('tail_release',t,1))
                else:
                    release=node('corr',t,1,j) if s==0 else (node('corr',t,0,j+1) if j<n-1 else node('tail_release',t,1))
                keep=(not skip_interior) or j==0 or j==n-1
                if keep:
                    target=node('stats_arrive',t,s,j+1) if j<n-1 else node('final_arrive',t,s)
                    edge(release,target)
                if j==n-1:
                    edge(pub,node('final_arrive',t,s))
                    edge(node('final_arrive',t,s),node('final_consumed',t,s))
                    edge(pv,node('final_O_returned',t,s))
                    edge(node('final_consumed',t,s),node('final_O_returned',t,s))
            edge(node('corr',t,1,n-1),node('tail_release',t,1))
    return nodes,edges

def reachable(edges,start,target):
    q=[start];seen=set()
    while q:
        v=q.pop()
        if v==target:return True
        if v in seen:continue
        seen.add(v);q.extend(edges[v])
    return False

def check(n,tiles,skip):
    nodes,edges=build(n,tiles,skip);indeg={x:0 for x in nodes}
    for vs in edges.values():
        for v in vs:indeg[v]+=1
    q=deque(x for x,d in indeg.items() if d==0);count=0
    while q:
        u=q.popleft();count+=1
        for v in edges[u]:
            indeg[v]-=1
            if not indeg[v]:q.append(v)
    assert count==len(nodes),'Abstract dependency cycle'
    for t in range(tiles):
        for s in (0,1):
            for j in range(n-1):
                assert reachable(edges,('corr',t,s,j),('stats_arrive',t,s,j+1))
            assert reachable(edges,('corr',t,s,n-1),('final_arrive',t,s,-1))
    return dict(N=n,work_tiles=tiles,skip_interior=skip,nodes=len(nodes),edges=sum(map(len,edges.values())),named_barrier_generation_order=True,
                release_count_per_stage_per_tile=n+1,phase_flips_per_stage_per_tile=n+1)

def main():
    rows=[check(n,t,s) for n in (1,2,3,4,65) for t in (1,2,3) for s in (False,True)]
    out=dict(status='CPU_ABSTRACT_DEPENDENCY_CHECK_PASS_NOT_RUNTIME_PROOF',rows=rows,
             limitations='Assumes the documented same-stage O-credit -> PV completion -> next QK completion edges. Does not model CUDA instruction semantics, exact barrier phase initialization, warp participation, or compiled control flow. Those require source/SASS review and runtime validation before any performance claim.')
    Path(__file__).with_name('interior_wait_model.json').write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps(dict(status=out['status'],cases=len(rows))))

if __name__=='__main__':main()
