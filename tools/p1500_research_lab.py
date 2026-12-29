"""P1500 W09/W10 bounded, synthetic-only experiment; no default or forecast path."""
from __future__ import annotations
import argparse
import csv
import itertools
import json
import math
from pathlib import Path
import random
from functools import lru_cache
from collections import Counter
from dataclasses import asdict
from hashlib import sha256

from ape.core import fingerprint, canonical_json
from ape.bounded_formula import evaluate_expression
from ape.logistic import fit_logistic, BinaryLogistic
from ape.mathematics import binary_brier, binary_log_loss
from ape.research_memory import seal_exploratory_receipt

REGIMES = ("null", "planted", "weak", "drift_reversal")
SPLITS = {"evolve": (0, 192), "select": (192, 128), "test": (320, 256)}
GRID = tuple(itertools.product((-1, 1), repeat=4))
WORLDS = 200
GAIN = .002
COMPLEXITY_COST = .00015
FEATURES = frozenset(f"x{i}" for i in range(4))
OP = ("add", "sub", "mul")
BASE_SEED = 9101500
ARMS = ("fixed", "adaptive", "random", "evolution")
# Fixed P1500 protocol, not an arbitrary configurable trial runner.
PROTOCOL_SHA256 = "1345f3bdac850902b144756d834df5fbb84f4d88378a50163ad03056331af7e4"

def clip(p):
    return min(.995, max(.005, p))

def world_rows(world, regime, split):
    if regime not in REGIMES or split not in SPLITS or type(world) is not int or not 0 <= world < 800:
        raise ValueError("invalid synthetic world")
    offset, n = SPLITS[split]
    rng = random.Random(BASE_SEED + world * 31 + tuple(SPLITS).index(split))
    a = {"null": 0., "planted": .12, "weak": .04, "drift_reversal": .12}[regime]
    if regime == "drift_reversal" and split == "test":
        a = -.12
    rows = []
    for i in range(offset, offset+n):
        x = GRID[rng.randrange(len(GRID))]
        p = .15 + .02*x[2] + a*x[0]*x[1]
        rows.append({"origin": i*2, "available": i*2, "mature": i*2+1, "x": list(x), "y": int(rng.random() < p)})
    return rows

def validate_rows(rows, split):
    if split not in SPLITS or type(rows) is not list:
        raise ValueError("invalid split")
    offset,n = SPLITS[split]
    if len(rows)!=n:
        raise ValueError("wrong split size")
    for i,row in enumerate(rows):
        if (type(row) is not dict or set(row)!= {"origin","available","mature","x","y"}
            or any(type(row[k]) is not int for k in ("origin","available","mature","y"))
            or row["origin"] != (i+offset)*2 or not 0<=row["available"]<=row["origin"]
            or row["mature"] != row["origin"]+1 or row["y"] not in (0,1)
            or type(row["x"]) is not list or len(row["x"])!=4
            or any(type(v) is not int or v not in (-1,1) for v in row["x"])):
            raise ValueError("chronology/feature/label contract mismatch")

def bins(rows):
    n = Counter(tuple(r["x"]) for r in rows)
    y = Counter(tuple(r["x"]) for r in rows if r["y"])
    return [(n[x],y[x]) for x in GRID]

def loss(probs,counts):
    return math.fsum((n-y)*p*p+y*(1-p)**2 for p,(n,y) in zip(probs,counts))/sum(n for n,_ in counts)

def _shape(node,depth=1):
    if depth>4 or type(node) is not list or not node:
        raise ValueError("formula depth/type")
    op = node[0]
    if type(op) is not str: raise ValueError("unsafe operator type")
    if op=="var" and len(node)==2 and type(node[1]) is str and node[1] in FEATURES:
        return 1,{node[1]}
    if op=="const" and len(node)==2 and type(node[1]) in (int,float) and node[1] in (-1.,-.5,.5,1.):
        return 1,set()
    if op=="neg" and len(node)==2:
        n,v=_shape(node[1],depth+1)
        return n+1,v
    if op in OP and len(node)==3:
        n,v=_shape(node[1],depth+1)
        m,w=_shape(node[2],depth+1)
        if n+m+1>15: raise ValueError("formula node limit")
        return n+m+1,v|w
    raise ValueError("unsafe operator/variable/arity")

@lru_cache(maxsize=20000)
def _formula_values(expr):
    t=json.loads(expr); n,variables=_shape(t)
    # Delegates every accepted AST to existing project whitelist evaluator.
    raw=tuple(evaluate_expression(t,{v:x[int(v[1])] for v in variables})["value"] for x in GRID)
    return n, tuple(sorted(variables)), raw

def formula_fit(tree,counts,C):
    n,vars_,v=_formula_values(canonical_json(tree))
    N=sum(nr for nr,_ in counts)
    mu=sum(nr*z for (nr,_),z in zip(counts,v))/N
    scale=max(abs(z-mu) for z in v)
    if scale<=0:
        raise ValueError("constant feature")
    f=tuple((z-mu)/scale for z in v)
    coef=sum(z*(y-nr*p) for z,(nr,y),p in zip(f,counts,C))/(sum(nr*z*z for z,(nr,_) in zip(f,counts))+.02*N)
    coef=min(.30,max(-.30,coef))
    probs=tuple(clip(p+coef*z) for p,z in zip(C,f))
    out={"expression":tree,"expression_sha256":fingerprint(tree),"feature_vars":list(vars_),"nodes":n,"center":mu,"scale":scale,"coefficient":coef,"probabilities":probs,
         "evolve_brier":loss(probs,counts)}
    out["model_sha256"]=fingerprint(out)
    return out

def rand_tree(rng,depth=1):
    if depth==4 or rng.random()<.47:
        return ["var",f"x{rng.randrange(4)}"] if rng.random()<.8 else ["const",rng.choice((-1.,-.5,.5,1.))]
    op=rng.choice((*OP,"neg"))
    return [op,rand_tree(rng,depth+1)] if op=="neg" else [op,rand_tree(rng,depth+1),rand_tree(rng,depth+1)]

def mutate(tree,rng,depth=1):
    if depth==4 or len(tree)==2 and tree[0] in ("var","const") or rng.random()<.35:
        return rand_tree(rng,depth)
    i=rng.randrange(1,len(tree))
    return [v if j!=i else mutate(v,rng,depth+1) for j,v in enumerate(tree)]

def baseline(rows):
    y=[r["y"] for r in rows]
    if not 0<sum(y)<len(y):
        p=(sum(y)+1)/(len(y)+2)
        return [clip(p)]*len(GRID), {"type":"BETA_FALLBACK","p":p}
    model=fit_logistic([r["x"] for r in rows],y,penalty=.02)
    return [clip(model.predict(x)) for x in GRID],{"type":"ADDITIVE_LOGISTIC","parameters":asdict(model)}

def hypotheses():
    V=lambda i:["var",f"x{i}"]
    pair=["mul",V(0),V(1)]
    return [
       [pair,["mul",pair,V(2)],["mul",pair,V(3)],["add",pair,["mul",["const",.5],V(2)]]],
       [V(2),["mul",V(2),V(3)],["mul",V(2),V(0)],["mul",V(2),V(1)]]]

def choose_arm(name, C, train_counts, val_counts, world):
    candidates=[]
    tried=set()
    archive={}
    diag=[max(abs(sum((y-n*p)*z for (n,y),p,z in zip(train_counts,C,_formula_values(canonical_json(t))[2]))) for t in group)
          for group in hypotheses()]
    chosen_group=0 if diag[0]>=diag[1] else 1
    rng=random.Random(BASE_SEED+world*31+3)
    book=hypotheses()
    templates=([book[0][0],book[0][1],book[1][0],book[1][1]] if name=="fixed" else book[chosen_group]) if name in ("fixed","adaptive") else None
    budget=4 if templates is not None else 24
    for i in range(budget):
        if templates is not None:
            tree=templates[i]
            parent=None
        elif name=="evolution" and i>=6 and archive:
            # Each distinct variable-role signature contributes one potential parent.
            key=rng.choice(sorted(archive))
            parent=archive[key]["model_sha256"]
            tree=mutate(archive[key]["expression"],rng)
        else:
            parent=None;tree=rand_tree(rng)
        expr_id=fingerprint(tree)
        trial={"index":i,"expression":tree,"expression_sha256":expr_id,"parent_model_sha256":parent}
        if expr_id in tried:
            trial["status"]="DUPLICATE"
        else:
            tried.add(expr_id)
            try:
                m=formula_fit(tree,train_counts,C)
            except ValueError as e:
                trial["status"]="REJECTED";trial["reason"]=str(e)
            else:
                trial.update(status="VALID",model=m,
                             select_brier=loss(m["probabilities"],val_counts))
                trial["evolve_penalized"]=m["evolve_brier"]+COMPLEXITY_COST*m["nodes"]
                trial["select_penalized"]=trial["select_brier"]+COMPLEXITY_COST*m["nodes"]
                role=tuple(m["feature_vars"])
                old=archive.get(role)
                if old is None or (trial["evolve_penalized"],m["model_sha256"]) < (old["evolve_brier"]+COMPLEXITY_COST*old["nodes"],old["model_sha256"]):
                    archive[role]=m
        candidates.append(trial)
    valid=[x for x in candidates if x["status"]=="VALID"]
    # Both arms same select-only rule; training/search never sees val scores.
    base_loss=loss(C,val_counts)
    best=min(valid,key=lambda t:(t["select_penalized"],t["expression_sha256"])) if valid else None
    selected=bool(best and base_loss-best["select_brier"] >= GAIN and best["select_penalized"]<base_loss)
    return {"method":name,"trial_budget":budget,"hypothesis_diagnostic":diag,"chosen_hypothesis":chosen_group if name=="adaptive" else None,
            "baseline_select_brier":base_loss,"selected":selected,"selected_model_sha256":best["model"]["model_sha256"] if selected else None,
            "probabilities":best["model"]["probabilities"] if selected else C,
            "archive_roles":[list(k) for k in sorted(archive)],"trials":candidates}

def prepare(world,regime,evolve,select):
    validate_rows(evolve,"evolve");validate_rows(select,"select")
    if max(r["mature"] for r in evolve)>=min(r["origin"] for r in select):
        raise ValueError("overlap")
    C,params=baseline(evolve)
    train_counts=bins(evolve);val_counts=bins(select)
    body={"world":world,"regime":regime,"train_sha256":fingerprint(evolve),"select_sha256":fingerprint(select),
          "C":C,"baseline":params,"arms":[choose_arm(n,C,train_counts,val_counts,world) for n in ARMS]}
    return {**body,"freeze_sha256":fingerprint(body)}

def score(frozen, held):
    validate_rows(held,"test")
    key={k:v for k,v in frozen.items() if k!="freeze_sha256"}
    if frozen["freeze_sha256"]!=fingerprint(key):raise ValueError("frozen model tampered")
    grid_idx={x:i for i,x in enumerate(GRID)}
    y=[r["y"] for r in held]
    p=[frozen["C"][grid_idx[tuple(r["x"])]] for r in held]
    base={"brier":binary_brier(p,y),"log_loss":binary_log_loss(p,y,epsilon=1e-12)}
    out=[]
    for a in frozen["arms"]:
        q=[a["probabilities"][grid_idx[tuple(r["x"])]] for r in held]
        losses=[(v-z)**2-(u-z)**2 for u,v,z in zip(p,q,y)]
        result={"arm":a["method"],"selected":a["selected"],"scores":{"brier":binary_brier(q,y),"log_loss":binary_log_loss(q,y,epsilon=1e-12)},
                "adverse_rows":sum(v>1e-15 for v in losses),
                "changed_rows":sum(abs(u-v)>1e-15 for u,v in zip(p,q)),
                "events":sum(y),"n":len(y),"baseline":base,
                "paired_loss_delta":math.fsum(losses)/len(losses)}
        out.append(result)
    return out

def wilson(k,n):
    z=1.959963984540054
    p=k/n
    mid=(p+z*z/(2*n))/(1+z*z/n)
    half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
    return [max(0.,mid-half),min(1.,mid+half)]

def world_interval(deltas,seed=4212):
    # Each entire iid world is the resampling unit; no cross-domain combination.
    rng=random.Random(seed);n=len(deltas)
    xs=sorted(math.fsum(deltas[rng.randrange(n)] for _ in range(n))/n for _ in range(2000))
    return [xs[49],xs[1949]]

def summarize(rows, freezes, protocol_sha, source_sha):
    output={}
    for regime in REGIMES:
        output[regime]={}
        for arm in ARMS:
            rr=[r for r in rows if r["regime"]==regime and r["arm"]==arm]
            ff=[a for f in freezes if f["regime"]==regime for a in f["arms"] if a["method"]==arm]
            n=len(rr);baseline={k:math.fsum(x["baseline"][k] for x in rr)/n for k in ("brier","log_loss")}
            candidate={k:math.fsum(x["scores"][k] for x in rr)/n for k in ("brier","log_loss")}
            selected=sum(x["selected"] for x in rr)
            positives=sum(x["selected"] and x["scores"]["brier"] <= .99*x["baseline"]["brier"] for x in rr)
            delta=[x["paired_loss_delta"] for x in rr]
            t=Counter(v["status"] for a in ff for v in a["trials"])
            ci=world_interval(delta)
            adverse_count=sum(x["adverse_rows"] for x in rr)
            pairs=sum(x["n"] for x in rr)
            disp="RETAIN_BASE_STOP" if candidate["brier"]>=baseline["brier"] else "PROMISING_UNCERTAIN"
            stat={"worlds":n,"paired_rows":pairs,"events":sum(x["events"] for x in rr),"selected":selected,
                  "selection_rate_wilson95":wilson(selected,n),"selected_and_held_gain_ge1pct":positives,
                  "gain_rate_wilson95":wilson(positives,n),"baseline":baseline,"candidate":candidate,
                  "relative_brier_gain":1-candidate["brier"]/baseline["brier"],"paired_delta_ci95":ci,
                  "adverse_worlds":sum(x>1e-15 for x in delta),"adverse_rows":adverse_count,
                  "changed_rows":sum(x["changed_rows"] for x in rr),"trial_status":dict(t),
                  "role_buckets":Counter("+".join(v) or "constant" for a in ff for v in a["archive_roles"])}
            if disp:
                stat["memory_receipt"]=seal_exploratory_receipt({"kind":"binary","protocol_sha256":protocol_sha,
                    "source_sha256":source_sha,"model_sha256":fingerprint([a["selected_model_sha256"] for a in ff]),
                    "baseline_sha256":fingerprint([f["baseline"] for f in freezes if f["regime"]==regime]),
                    "scores":{"baseline":baseline,"candidate":candidate},"paired_bootstrap_ci":ci,
                    "paired_count":pairs,"adverse_count":adverse_count,"trial_count":sum(t.values()),
                    "disposition":disp,"formal_gate_advanced":False})
            output[regime][arm]=stat
    return output

def run(output,protocol):
    if output.exists(): raise ValueError("nonempty/existing destination refused")
    protocol_bytes=protocol.read_bytes()
    protocol_sha=sha256(protocol_bytes).hexdigest()
    if protocol_sha != PROTOCOL_SHA256:
        raise ValueError("fixed P1500 protocol digest mismatch; new protocol requires separate research scope")
    output.mkdir()
    # The exact original fixed protocol is copied without rewriting.
    (output/"protocol.json").write_bytes(protocol_bytes)
    freeze=[]
    for r, regime in enumerate(REGIMES):
        for i in range(WORLDS):
            w=r*WORLDS+i
            f=prepare(w,regime,world_rows(w,regime,"evolve"),world_rows(w,regime,"select"))
            freeze.append(f)
        print("frozen",regime,len(freeze),flush=True)
    freeze_file=output/"frozen_models.jsonl"
    with freeze_file.open("x",encoding="utf8",newline="\n") as fp:
        for item in freeze: fp.write(canonical_json(item)+"\n")
    freeze_sha=sha256(freeze_file.read_bytes()).hexdigest()
    (output/"freeze_receipt.json").write_text(canonical_json({"frozen_sha256":freeze_sha,"model_worlds":len(freeze),
        "test_labels_generated":False,"protocol_sha256":protocol_sha}),encoding="utf8")
    print("GLOBAL FREEZE",freeze_sha,flush=True)
    # Held generation occurs only now; tests are never input to prepare/choose_arm.
    result=[];dataset_sha=[]
    mutation_checks=0
    for f in freeze:
        held=world_rows(f["world"],f["regime"],"test")
        dataset_sha.append(fingerprint(held))
        r=score(f,held)
        # External mutation can change evaluation, never the frozen object/hash.
        f_before=fingerprint(f)
        changed=[{**x,"y":1-x["y"]} for x in held]
        score(f,changed)
        if fingerprint(f)!=f_before:raise AssertionError("future mutation changed freeze")
        mutation_checks+=1
        for x in r:
            result.append({"world":f["world"],"regime":f["regime"],**x})
    with (output/"world_results.jsonl").open("x",encoding="utf8") as fp:
        for item in result: fp.write(canonical_json(item)+"\n")
    summary=summarize(result,freeze,protocol_sha,fingerprint(dataset_sha))
    (output/"summary.json").write_text(canonical_json({"scope":"SYNTHETIC_OFFLINE_EXPLORATORY","freeze_sha256":freeze_sha,"held_label_mutation_checks":mutation_checks,
         "held_dataset_sha256":fingerprint(dataset_sha),"regimes":summary,"formal_gate_advanced":False,"default_changed":False}),encoding="utf8")
    print("TERMINAL",len(result),"world-arm scores",mutation_checks,"future mutation checks",flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--protocol",required=True,type=Path,help="exact fixed P1500 protocol bytes, not runtime configuration")
    args=p.parse_args()
    run(args.output,args.protocol)
