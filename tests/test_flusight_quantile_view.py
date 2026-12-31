import csv,io,json,tempfile,unittest,copy
from pathlib import Path
from hashlib import sha1,sha256
from contextlib import redirect_stdout,redirect_stderr
from unittest.mock import patch
from ape import research_evidence_v2 as ev
from ape.research_console_v2 import main,historical_bundle_gui,historical_bundle_text

Q=['.01','.025','.05','.10','.15','.20','.25','.30','.35','.40','.45','.50','.55','.60','.65','.70','.75','.80','.85','.90','.95','.975','.99']
COL=['reference_date','location','horizon','target','target_end_date','output_type','output_type_id','value']
def rows():
 return [['2025-11-22','04','1','wk inc flu hosp','2025-11-29','quantile',q,str(80+i*2)] for i,q in enumerate(Q)]
def raw(rs):
 f=io.StringIO();w=csv.writer(f);w.writerow(COL);w.writerows(rs);return f.getvalue().encode()
def body(b):
 c='a'*40
 return dict(schema=ev.FLUSIGHT_VIEW_SCHEMA,scope='HISTORICAL_RESEARCH_ONLY',as_of='2026-12-01T00:00:00Z',
 source=dict(provider='CDC FluSight Forecast Hub',archive='cdcepi/FluSight-forecast-hub',model='FluSight-ensemble',license='CC-BY-4.0',commit=c,git_blob=sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest(),raw_sha256=sha256(b).hexdigest(),raw_bytes=len(b),source_url='https://raw.githubusercontent.com/cdcepi/FluSight-forecast-hub/'+c+'/model-output/FluSight-ensemble/2025-11-22-FluSight-ensemble.csv',selected_commit_author_at='2025-11-20T13:32:43Z',selected_commit_committed_at='2025-11-20T13:32:43Z',observed_receipt_at='2026-11-01T00:00:00Z',availability_basis='ARCHIVE_COMMIT_TIME_PROXY',evidence_ref_sha256='b'*64),
 case=dict(reference_date='2025-11-22',location='04',target='wk inc flu hosp',target_start='2025-11-23',target_end_date='2025-11-29',horizon=1,unit='confirmed_influenza_hospital_admissions_count'),query=dict(comparator='GT',threshold=100,cutoff='2025-11-22T00:00:00Z'))

class FluSightTests(unittest.TestCase):
 def fixture(self,d,rs=None,body_override=None):
  b=raw(rows() if rs is None else rs);v=body(b) if body_override is None else body_override
  rp,tp,mp=d/'raw.csv',d/'table.json',d/'manifest.json'
  rp.write_bytes(b);tb=json.dumps(v).encode();tp.write_bytes(tb);mb=json.dumps(dict(schema=ev.FLUSIGHT_VIEW_MANIFEST,table_sha256=sha256(tb).hexdigest(),table_bytes=len(tb))).encode();mp.write_bytes(mb)
  return mp,sha256(mb).hexdigest(),tp,rp
 def test_grid_and_unrelated_native_peak(self):
  rs=rows()+[['2025-11-22','04','NA','peak week inc flu hosp','NA','pmf','2026-01-01','0.1'],['2025-11-22','US','0','wk inc flu hosp','2025-11-22','quantile','0.5','999']]
  b=raw(rs);r=ev.project_flusight_quantile_view(body(b),b)
  self.assertEqual(len(r['quantiles']),23);self.assertIsNone(r['probability']);self.assertFalse(r['eligible_for_strict_pit'])
  self.assertEqual(r['probability_bracket']['lower'],'0.50')
  self.assertEqual(r['probability_bracket']['upper'],'0.55')
 def test_provenance_case_and_chronology_reject(self):
  b=raw(rows())
  for sec,k,v in [('source','provider','European COVID-19 Forecast Hub'),('source','archive','other'),('source','model','FluSight-baseline'),('source','availability_basis','VERIFIED'),('source','raw_sha256','0'*64),('source','git_blob','0'*40),('source','source_url','https://other.test/raw'),('source','selected_commit_author_at','2025-11-22T00:00:00Z'),('source','selected_commit_committed_at','2025-11-22T00:00:00Z'),('source','observed_receipt_at','2025-11-19T00:00:00Z'),('query','cutoff','2025-11-23T00:00:00Z'),('query','comparator','GE'),('query','threshold',True),('case','location','4'),('case','location','US'),('case','unit','deaths'),('case','horizon',2),('case','reference_date','2025-11-21'),('case','target_end_date','2025-12-06')]:
   j=body(b);j[sec][k]=v
   with self.subTest(k=k,v=v),self.assertRaises(ValueError):ev.project_flusight_quantile_view(j,b)
 def test_atomic_grid_reject(self):
  cases=[rows()[:-1],rows()+[rows()[0]],rows()+[rows()[0][:-2]+['.02','1']]]
  for col,val in [(0,'2025-11-29'),(2,'01'),(4,'2025-12-06'),(5,'pmf'),(7,'NaN'),(7,'Infinity'),(7,'-1'),(6,'bad')]:
   z=rows();z[0][col]=val;cases.append(z)
  z=rows();z[9][7]='0';cases.append(z)
  for i,z in enumerate(cases):
   b=raw(z)
   with self.subTest(i=i),self.assertRaises(ValueError):ev.project_flusight_quantile_view(body(b),b)
  b=b'wrong,header\n1,2'
  with self.assertRaises(ValueError):ev.project_flusight_quantile_view(body(b),b)
 def test_attached_question_missing_and_scope(self):
  q='Xác suất số ca nhập viện do cúm đã xác nhận báo cáo lớn hơn 100 là bao nhiêu?'
  full='Theo FluSight-ensemble, kỳ 2025-11-22, mã địa điểm 04, tuần kết thúc 2025-11-29, '+q
  with tempfile.TemporaryDirectory() as s:
   p=Path(s);args=self.fixture(p);r=ev.read_flusight_quantile_view(*args)
   result=ev.project_flusight_quantile_question(r,full);self.assertEqual(result['probability_bracket'],r['probability_bracket'])
   for question in [q.replace('lớn hơn','không lớn hơn'),q.replace('lớn hơn','từ'),q.replace('nhập viện do cúm đã xác nhận','tử vong'),q+' và 200?',full.replace('04','05')]:
    t=ev.project_flusight_quantile_question(r,question);self.assertIsNone(t['probability_bracket']);self.assertIsNone(t['query'])
   with self.assertRaises(ValueError):ev.project_historical_quantile_question(r,q)
   rs=rows();[z.__setitem__(1,'06') for z in rs]
   missing=ev.read_flusight_quantile_view(*self.fixture(p,rs));self.assertEqual(missing['status'],'UNKNOWN_CASE_NOT_FOUND')
   self.assertEqual(ev.project_flusight_quantile_question(missing,q)['reason'],'UNKNOWN_CASE_NOT_FOUND')
 def test_cli_and_gui_dispatch_with_no_stale_bracket(self):
  q='Xác suất số ca nhập viện do cúm đã xác nhận báo cáo vượt 100 là bao nhiêu?'
  with tempfile.TemporaryDirectory() as s:
   d=Path(s);a=self.fixture(d);parent=ev.read_flusight_quantile_view(*a);res=ev.project_flusight_quantile_question(parent,q)
   argv=['--ape2-manifest',str(a[0]),'--ape2-pin',a[1],'--ape2-table',str(a[2]),'--ape2-flusight-quantile-view','--ape2-quantile-raw',str(a[3]),'--ape2-quantile-question',q]
   with redirect_stdout(io.StringIO()) as out:main(argv+['--ape2-cli'])
   self.assertEqual(json.loads(out.getvalue()),res)
   with patch('ape.research_console_v2.historical_bundle_gui') as gui:main(argv);gui.assert_called_once_with(res,quantile_parent=parent)
   with patch('tkinter.Tk'),patch('tkinter.Text') as text,patch('tkinter.ttk.Frame'),patch('tkinter.ttk.Label'),patch('tkinter.ttk.Scrollbar'),patch('tkinter.ttk.Entry') as entry,patch('tkinter.ttk.Button') as button:
    historical_bundle_gui(parent)
    entry.return_value.get.return_value=q;button.call_args.kwargs['command']()
    self.assertEqual(json.loads(text.return_value.insert.call_args.args[1]),res)
    entry.return_value.get.return_value=q.replace('vượt','không vượt');button.call_args.kwargs['command']()
    self.assertIsNone(json.loads(text.return_value.insert.call_args.args[1])['probability_bracket'])
   for extra in [['--ape2-quantile-view'],['--ape2-version-only'],['--question',q],['--read-only'],['--kden-cli'],['--bundle-cli']]:
    with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):main(argv+extra)
   with self.assertRaises(ValueError):ev.read_historical_quantile_view(*a)
   a[3].write_bytes(a[3].read_bytes()+b'x')
   with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):main(argv+['--ape2-cli'])
if __name__=='__main__':unittest.main()
