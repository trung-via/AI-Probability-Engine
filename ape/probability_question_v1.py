"""Offline retrospective Vietnamese probability questions; explicit finite grammar."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, math, random, statistics
from dataclasses import dataclass, asdict
from pathlib import Path

VAR="ALLSKY_SFC_SW_DWN"
SOURCE="NASA Langley POWER / SYN1DEG, requested coordinate 10.75 N, 106.65 E"
UNIT="kWh/m²/day"
LAG=8
D=dt.date
DAY=dt.timedelta(days=1)
Q1="Xác suất bức xạ mặt trời HCMC UTC ngày mai vượt trung bình 30 ngày đã có dữ liệu, tại 2023-12-01?"
Q2="Xác suất bức xạ mặt trời HCMC UTC có ít nhất 5 ngày vượt 4 kWh/m²/ngày trong 7 ngày tiếp theo, tại 2023-12-01?"
Q3="Xác suất bức xạ mặt trời HCMC UTC có ít nhất 1 ngày vượt 4 kWh/m²/ngày trong 7 ngày tiếp theo, tại 2023-12-01?"
Q4="Xác suất tổng bức xạ mặt trời HCMC UTC trong 7 ngày tiếp theo vượt 28 kWh/m², tại 2023-12-01?"
Q5="Xác suất bức xạ mặt trời HCMC UTC ngày mai vượt 12 kWh/m²/ngày, tại 2023-12-01?"
@dataclass(frozen=True)
class Event:
    kind:str
    horizon:int
    threshold:float|None
    min_days:int|None
    origin:str="2023-12-01"
EVENTS={Q1:Event("rolling30",1,None,None),Q2:Event("days_above",7,4.,5),
        Q3:Event("days_above",7,4.,1),Q4:Event("sum_above",7,28.,None),
        Q5:Event("daily_above",1,12.,None)}
def parse_question(question:str):
    if question.strip() in EVENTS: return EVENTS[question.strip()],None
    if "bức xạ" in question.casefold():
        return None,"Cần xác định HCMC UTC, ngày gốc hồi cứu, ngưỡng/đơn vị và một ngày, tổng hay số ngày vượt ngưỡng. Chọn một câu mẫu."
    return None,"Miền hoặc nguồn dữ liệu chưa hỗ trợ trong bản thử nghiệm ngoại tuyến này."
def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result: raise ValueError("duplicate JSON key")
        result[k]=v
    return result
def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def load_power(path,start,end):
    raw=json.loads(Path(path).read_bytes(),object_pairs_hook=unique)
    h=raw["header"]; coords=raw["geometry"]["coordinates"]
    if h["time_standard"]!="UTC" or h["sources"]!=["SYN1DEG"] or h["fill_value"]!=-999.0:
        raise ValueError("NASA source/time/fill mismatch")
    if coords[:2]!=[106.65,10.75] or raw["parameters"][VAR]["units"]!="kW-hr/m^2/day":
        raise ValueError("NASA coordinate/units mismatch")
    if h["start"]!=start.replace("-","") or h["end"]!=end.replace("-",""):
        raise ValueError("declared window mismatch")
    a,b=D.fromisoformat(start),D.fromisoformat(end)
    values={}
    for k,v in raw["properties"]["parameter"][VAR].items():
        day=dt.datetime.strptime(k,"%Y%m%d").date()
        if not a<=day<=b or type(v) not in (int,float) or not math.isfinite(v): raise ValueError("invalid source row")
        if v==-999.: values[day]=None
        elif v<0: raise ValueError("negative solar value")
        else: values[day]=float(v)
    return values,{"sha256":digest(path),"rows":len(values),"valid":sum(v is not None for v in values.values()),"expected":(b-a).days+1,"api_version":h["api"]["version"],"start":start,"end":end}
def values_in(data,start,n):
    vals=[data.get(start+i*DAY) for i in range(n)]
    return None if any(v is None for v in vals) else vals
def threshold(event,data,origin):
    if event.kind!="rolling30": return event.threshold
    x=values_in(data,origin-(LAG+29)*DAY,30)
    return statistics.mean(x) if x is not None else None
def event_label(event,data,origin):
    t=threshold(event,data,origin); vals=values_in(data,origin+DAY,event.horizon)
    if t is None or vals is None: return None
    if event.kind=="days_above":return int(sum(v>t for v in vals)>=event.min_days)
    if event.kind=="sum_above":return int(sum(vals)>t)
    return int(vals[0]>t)
def origins(start,end):
    d=D.fromisoformat(start); end=D.fromisoformat(end)
    while d<=end:
        if d.weekday()==4: yield d
        d+=DAY
def quarter(d):return (d.month-1)//3
def freq(records,origin,event,seasonal):
    rr=[y for d,y in records if d+(event.horizon+LAG)*DAY<=origin]
    ss=[y for d,y in records if d+(event.horizon+LAG)*DAY<=origin and quarter(d)==quarter(origin)]
    ys=ss if seasonal and len(ss)>=20 else rr
    return ((sum(ys)+1)/(len(ys)+2),len(ys),sum(ys),seasonal and len(ss)>=20)
def loss(ps,ys):return statistics.mean((p-y)**2 for p,y in zip(ps,ys))
def dev_fit(event,data):
    rr=[(d,y) for d in origins("2019-01-01","2021-12-31") if (y:=event_label(event,data,d)) is not None and d+(event.horizon+LAG)*DAY<=D(2021,12,31)]
    a=[];b=[];ys=[]
    for d,y in rr:
        if d.year==2021:
            a.append(freq(rr,d,event,False)[0]);b.append(freq(rr,d,event,True)[0]);ys.append(y)
    choice="seasonal" if ys and loss(b,ys)<loss(a,ys) else "empirical"
    return rr,{"choice":choice,"development_n":len(ys),"baseline_brier":loss(a,ys) if ys else None,"candidate_brier":loss(b,ys) if ys else None,"train_n":len(rr),"train_positives":sum(y for _,y in rr)}
def freeze(train):
    data,meta=load_power(train,"2018-01-01","2021-12-31")
    fits={}
    for q,e in EVENTS.items():
        rr,f=dev_fit(e,data)
        fits[q]={"event":asdict(e),**f,"records":[[d.isoformat(),y] for d,y in rr]}
    return {"schema":"ape.real08.freeze.v1","source":SOURCE,"availability_proxy_days":LAG,"train":meta,"fits":fits}
def wilson(k,n):
    if not n:return None
    p=k/n; z=1.959963984540054;den=1+z*z/n; center=(p+z*z/(2*n))/den
    half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return [max(0.,center-half),min(1.,center+half)]
def block_ci(deltas):
    if len(deltas)<4:return None
    r=random.Random(241270);n=len(deltas)
    sims=[]
    for _ in range(1000):
        values=[]
        while len(values)<n:
            i=r.randrange(n);values.extend(deltas[(i+j)%n] for j in range(4))
        sims.append(statistics.mean(values[:n]))
    sims.sort();return [sims[25],sims[974]]
def evaluate_question(question,train,held,frozen):
    base={"question":question,"status":"ABSTAIN","probability":None,"mode":"PUBLIC_RETROSPECTIVE_ONLY","source":SOURCE,"timezone":"UTC","availability_proxy_days":LAG,"limitations":["current historical data may be revised; 8-day proxy is not historical availability evidence","gridded radiation estimate, not measured station data","exploratory scores; no prospective or live skill"]}
    event,reason=parse_question(question)
    if reason:return {**base,"reason":reason,"answer_vi":reason}
    base["event"]=asdict(event);base["as_of"]=event.origin+"T23:59:59Z"
    actual=freeze(train)
    expected=json.loads(Path(frozen).read_bytes(),object_pairs_hook=unique)
    if actual!=expected:raise ValueError("frozen development receipt mismatch")
    td,tmeta=load_power(train,"2018-01-01","2021-12-31")
    hd,hmeta=load_power(held,"2022-01-01","2023-12-08")
    data={**td,**hd}
    origin=D.fromisoformat(event.origin);fit=actual["fits"][question.strip()]
    rr=[(D.fromisoformat(d),y) for d,y in fit["records"]];seasonal=fit["choice"]=="seasonal"
    t=threshold(event,data,origin)
    base.update({"source_receipts":{"train":tmeta,"held":hmeta,"freeze_sha256":digest(frozen)},"definition":{"threshold":t,"unit":"kWh/m²" if event.kind=="sum_above" else UNIT,"comparison":">","target_start":(origin+DAY).isoformat(),"target_end":(origin+event.horizon*DAY).isoformat(),"rolling30_available_end":(origin-LAG*DAY).isoformat() if event.kind=="rolling30" else None},"development":{k:v for k,v in fit.items() if k!="records"}})
    p,n,k,used=freq(rr,origin,event,seasonal);b=freq(rr,origin,event,False)[0]
    aa=[];bb=[];yy=[];days=[]
    for d in origins("2022-01-07","2023-11-17"):
        y=event_label(event,data,d)
        if y is None:continue
        aa.append(freq(rr,d,event,False)[0]);bb.append(freq(rr,d,event,seasonal)[0]);yy.append(y);days.append(d.isoformat())
    deltas=[(x-y)**2-(z-y)**2 for x,z,y in zip(aa,bb,yy)]
    base.update({"baseline_probability":b,"model":"seasonal" if used else "empirical","n":n,"positive":k,
      "uncertainty":{"descriptive_wilson_95":wilson(k,n),"warning":"IID descriptive interval; serial dependence may invalidate nominal coverage"},
      "validation":{"n":len(yy),"observed_rate":statistics.mean(yy) if yy else None,"mean_forecast":statistics.mean(bb) if yy else None,
      "baseline_brier":loss(aa,yy) if yy else None,"model_brier":loss(bb,yy) if yy else None,"paired_block_ci_gain":block_ci(deltas),
      "dates":days,"predictions":bb,"baselines":aa,"labels":yy},"reconciled_label":event_label(event,data,origin)})
    if t is None or n<20 or not yy or k<5 or n-k<5:
        reason="Không đủ lịch sử/ca dương và âm để định lượng xác suất đáng tin cậy."
        return {**base,"reason":reason,"answer_vi":reason}
    # Presentation/decision only; retain all frozen candidate forecasts and scores.
    return present_result(base, p, n, k, used, freq(rr,origin,event,False))

def present_result(base,p,n,k,used,baseline):
    b,bn,bk,_=baseline
    val=base["validation"]
    adverse=val["model_brier"]>=val["baseline_brier"]
    base["research_candidate"]={"status":"RETROSPECTIVE_CANDIDATE_NOT_PROMOTED","probability":p,
      "model":"seasonal" if used else "empirical","n":n,"positive":k,
      "descriptive_wilson_95":wilson(k,n),"held_brier":val["model_brier"]}
    base["retained_baseline"]={"probability":b,"model":"empirical","n":bn,"positive":bk,
      "held_brier":val["baseline_brier"],"reason":"Frozen candidate did not beat baseline on held data; retain original reference." if adverse else "Exploratory candidate is not scientifically promoted."}
    # Report retained reference, not an after-the-fact validation of model selection.
    # This does not edit the pre-held candidate probabilities or evaluation rows.
    base.update({"probability":b,"status":"BASELINE","model":"empirical","n":bn,"positive":bk,
       "uncertainty":{"descriptive_wilson_95":wilson(bk,bn),"warning":"IID descriptive interval; serial dependence may invalidate nominal coverage"},
       "answer_vi":f"Tham chiếu hồi cứu giữ lại (baseline): {b:.1%} ({bk} ca dương trên {bn} cửa sổ; làm trơn Beta(1,1)). Ứng viên khóa trước outcome: {p:.1%}, Brier {val['model_brier']:.4f} so với baseline {val['baseline_brier']:.4f}; {'không cải thiện trên held, không áp dụng' if adverse else 'chưa được nghiệm thu khoa học'}. Đây không phải dự báo trực tiếp hay xác nhận lựa chọn sau held."})
    return base
def main(argv=None):
    p=argparse.ArgumentParser(description="APE câu hỏi xác suất tiếng Việt, ngoại tuyến")
    sub=p.add_subparsers(dest="command",required=True)
    f=sub.add_parser("freeze");f.add_argument("--train",required=True);f.add_argument("--out",required=True)
    r=sub.add_parser("ask")
    for arg in ("train","held","frozen","question","out"):r.add_argument("--"+arg,required=True)
    a=p.parse_args(argv)
    out=Path(a.out)
    value=freeze(a.train) if a.command=="freeze" else evaluate_question(a.question,a.train,a.held,a.frozen)
    with out.open("x",encoding="utf-8") as f:json.dump(value,f,ensure_ascii=False,allow_nan=False,indent=2)
    print(value.get("answer_vi","Đã khóa development."))
if __name__=="__main__":main()
