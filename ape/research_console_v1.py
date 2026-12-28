"""Local, no-service console backed by the same question evaluator as the CLI."""
from __future__ import annotations
import argparse, html, json
from pathlib import Path
from .probability_question_v1 import EVENTS,evaluate_question,SOURCE,unique

SECTIONS=("overview","campaign","self_learning_abc","formula","source","errors","resources","receipt_tree")
LABELS=("Tổng quan","Chiến dịch","Đối chứng tự học A/B/C","Công thức","Nguồn","Lỗi / phục hồi","Tài nguyên","Cây receipt nghiên cứu")
def render_summary(path):
    data={} if path is None else json.loads(Path(path).read_bytes(),object_pairs_hook=unique)
    if not isinstance(data,dict) or set(data)-set(SECTIONS):raise ValueError("unsupported research summary keys")
    parts=[]
    for key,title in zip(SECTIONS,LABELS):
        row=data.get(key)
        if row is None: text="UNAVAILABLE • chưa có receipt tổng hợp."; refs=[]
        else:
            if not isinstance(row,dict) or set(row)!={"text","receipts"} or not isinstance(row["text"],str) or len(row["text"])>3000 or not isinstance(row["receipts"],list) or len(row["receipts"])>20 or any(not isinstance(x,str) or len(x)>500 for x in row["receipts"]):raise ValueError("invalid research summary row")
            text=row["text"];refs=row["receipts"]
        parts.append("<article><h2>"+html.escape(title)+"</h2><p>"+html.escape(text)+"</p><small>"+html.escape(" • ".join(refs))+"</small></article>")
    return "".join(parts)

def render(train,held,frozen,research_summary=None):
    out={q:evaluate_question(q,train,held,frozen) for q in EVENTS}
    # Prevent script-breaking HTML even if a future supported question contains markup.
    payload=json.dumps(out,ensure_ascii=False,allow_nan=False).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    options="".join('<option value="'+html.escape(q,quote=True)+'">'+html.escape(q)+'</option>' for q in EVENTS)
    return """<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>APE Research Console V1</title>
<style>body{background:#101923;color:#eef4f7;font:16px Segoe UI,Arial;margin:30px auto;max-width:1080px;padding:12px}h1{color:#79dfd4}article{background:#1c2c39;border:1px solid #375364;padding:18px;margin:12px 0;border-radius:10px}select,input,button{font:inherit;padding:9px;color:#162127;border-radius:5px;width:97%;margin:5px 0}button{background:#79dfd4;width:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}small{color:#b8cdde}.warn{color:#ffda8d}a{color:#9cdef6}</style>
<h1>APE Research Console • REAL-08</h1><p class=warn>Hồi cứu công khai • Không dự báo live • Không gửi tác vụ hoặc đọc dữ liệu tương lai.</p>
<article><h2>Hỏi xác suất tiếng Việt</h2><small>Chọn mẫu đã kiểm nghiệm, hoặc nhập chính xác câu hỗ trợ. Console chỉ đọc kết quả đã tính bằng cùng evaluator của CLI.</small>
<select id="s">"""+options+"""</select><input id="q" aria-label="Câu hỏi xác suất" placeholder="Câu hỏi"><button id="ask">Xem câu trả lời</button><p id="answer"></p><p class=warn id="validation"></p></article>
<article><h2>Bằng chứng và cây receipt</h2><pre id="receipt"></pre></article>
<article><h2>Nguồn / mô hình / tài nguyên</h2><p>"""+html.escape(SOURCE)+"""</p><p>Hai snapshot dữ liệu công khai; SHA-256 và phiên bản API trên receipt. Brier ghép cặp theo origin. Không có chi phí trả phí; CPU/RAM tổng chiến dịch UNKNOWN tại console này.</p>
<p>Formula, benchmark registry, campaign, error recovery và prospective dashboard: xem Operational Dashboard V3/biên nhận #13 hiện hữu; không hợp nhất số liệu chưa xác minh.</p><p>PROSPECTIVE-02 Cycle 1: chỉ đọc biên nhận gốc, không truy xuất outcome. <a href="https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8125079027">Receipt gốc</a>.</p></article>
"""+render_summary(research_summary)+"""<script type="application/json" id="data">"""+payload+"""</script>
<script>const data=JSON.parse(document.getElementById('data').textContent),s=document.getElementById('s'),q=document.getElementById('q');
function render(){const r=Object.prototype.hasOwnProperty.call(data,q.value.trim())?data[q.value.trim()]:null;
document.getElementById('answer').textContent=r?r.status+' • '+r.answer_vi:'ABSTAIN • '+(q.value.toLowerCase().includes('bức xạ')?'Cần làm rõ HCMC UTC, ngưỡng, đơn vị, ngày gốc và loại sự kiện.':'Miền chưa hỗ trợ.')+' Chọn mẫu hoặc dùng CLI.';
const v=r&&r.validation;document.getElementById('validation').textContent=v?'Brier baseline: '+v.baseline_brier+'; ứng viên đóng băng: '+v.model_brier+'; ứng viên không được nâng cấp, không dùng kết quả hồi cứu để tuyên bố lợi thế live.':'';
document.getElementById('receipt').textContent=r?JSON.stringify({...r,validation:v?{...v,dates:undefined,predictions:undefined,baselines:undefined,labels:undefined}:undefined},null,2):'Không phát sinh xác suất.';}
s.onchange=()=>{q.value=s.value;render()};document.getElementById('ask').onclick=render;q.value=s.value;render();</script></html>"""
def main(argv=None):
    p=argparse.ArgumentParser()
    for a in ("train","held","frozen","out"):p.add_argument("--"+a,required=True)
    p.add_argument("--research-summary")
    a=p.parse_args(argv)
    with Path(a.out).open("x",encoding="utf-8") as f:f.write(render(a.train,a.held,a.frozen,a.research_summary))
if __name__=="__main__":main()
