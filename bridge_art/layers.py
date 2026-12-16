"""Pack chords into layers with at most one start and one end at each pin."""

from collections import Counter, defaultdict


def schedule_layers(pins, edges, max_edges=80):
    if type(max_edges) is not int or not 1<=max_edges<=200:
        raise ValueError("Layer capacity must be 1–200")
    degree=Counter(v for edge in edges for v in edge)
    priority=sorted(enumerate(edges),key=lambda item:(-max(degree[v] for v in item[1]),
                    -sum(degree[v] for v in item[1]),item[0]))
    groups=[]
    for _,edge in priority:
        eligible=[i for i,(group,load) in enumerate(groups)
                  if len(group)<max_edges and all(load[v]<2 for v in edge)]
        if eligible:
            i=min(eligible,key=lambda j:(len(groups[j][0]),j))
        else:
            i=len(groups);groups.append(([],Counter()))
        groups[i][0].append(list(edge))
        groups[i][1].update(edge)
    ordered=[]
    current=0
    for group,_ in groups:
        # A graph of degree <=2 consists of paths/cycles. Orient each as a walk;
        # then no vertex starts more than one chord within this layer.
        adjacency=defaultdict(list)
        for i,(a,b) in enumerate(group):
            adjacency[a].append((i,b));adjacency[b].append((i,a))
        unused=set(range(len(group)));walk=[]
        while unused:
            active={v:sum(i in unused for i,_ in neighbors) for v,neighbors in adjacency.items()}
            endpoints=[v for v,count in active.items() if count==1]
            candidates=endpoints or [v for v,count in active.items() if count]
            start=min(candidates,key=lambda v:(min(abs(v-current),len(pins)-abs(v-current)),v))
            here=start
            while True:
                choices=[(i,v) for i,v in adjacency[here] if i in unused]
                if not choices:break
                i,next_pin=min(choices)
                unused.remove(i);walk.append([here,next_pin]);here=next_pin
            current=here
        ordered.append(walk)
    return ordered
