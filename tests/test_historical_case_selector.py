import unittest,tempfile,copy,io,json
from pathlib import Path
from contextlib import redirect_stderr
from unittest.mock import patch,MagicMock
from ape import research_console_v2 as console
from ape import research_evidence_v2 as ev
import test_historical_quantile_view as ecdc_fixture
import test_flusight_quantile_view as flu_fixture

class CaseSelectorTests(unittest.TestCase):
 def attachments(self,d):
  e=d/'e';f=d/'f';e.mkdir();f.mkdir()
  a=ecdc_fixture.QuantileViewTests().fixture(e);b=flu_fixture.FluSightTests().fixture(f)
  return [('ecdc',*map(str,a)),('flusight',*map(str,b))]
 def cli(self,tuples):
  return [z for t in tuples for z in ['--ape2-case',*t]]
 def test_load_once_and_cli_conflicts(self):
  with tempfile.TemporaryDirectory() as s:
   d=Path(s);a=self.attachments(d)
   with patch.object(ev,'_local_bytes',wraps=ev._local_bytes) as read,patch.object(console,'historical_case_selection_gui') as gui:
    console.main(self.cli(a));self.assertEqual(read.call_count,6)
    parents=gui.call_args.args[0];self.assertEqual(len(parents),2)
   for extra in [['--ape2-cli'],['--question','any'],['--ape2-version-only'],['--ape2-flusight-quantile-view'],['--ape2-quantile-view'],['--bundle-cli'],['--kden-cli'],['--read-only'],['--data-dir',s],['--job-dir',s],['--mode','research'],['--mode','baseline']]:
    with redirect_stderr(io.StringIO()),patch.object(ev,'_local_bytes') as read,patch.object(console,'historical_case_selection_gui') as gui:
     with self.assertRaises(SystemExit):console.main(self.cli(a)+extra)
     read.assert_not_called();gui.assert_not_called()
 def test_invalid_crossed_duplicate_before_gui(self):
  with tempfile.TemporaryDirectory() as s:
   d=Path(s);a=self.attachments(d)
   bad=[a[:1],[a[0],a[0]],[a[0],('other',*a[1][1:])],
        [a[0],('flusight',*a[0][1:])],[a[0],(*a[1][:-1],a[0][-1])]]
   for x in bad:
    with self.subTest(x=x),redirect_stderr(io.StringIO()),patch.object(console,'historical_case_selection_gui') as gui:
     with self.assertRaises(SystemExit):console.main(self.cli(x))
     gui.assert_not_called()
   # Different table/manifest threshold but same logical parent identity.
   import hashlib
   table=Path(a[0][3]);b=json.loads(table.read_text());b['query']['threshold']=150;b['query']['cutoff']='2022-09-08T07:00:00+07:00'
   t=d/'alt-table.json';t.write_text(json.dumps(b));raw_t=t.read_bytes()
   m=d/'alt-m.json';m.write_text(json.dumps(dict(schema=ev.QUANTILE_VIEW_MANIFEST,table_sha256=hashlib.sha256(raw_t).hexdigest(),table_bytes=len(raw_t))))
   alt=('ecdc',str(m),hashlib.sha256(m.read_bytes()).hexdigest(),str(t),a[0][-1])
   with self.assertRaisesRegex(ValueError,'duplicate case'):console.load_historical_case_attachments([a[0],alt])
 def test_switch_clears_and_explicit_parent_binding(self):
  with tempfile.TemporaryDirectory() as s:
   a=self.attachments(Path(s));parents=console.load_historical_case_attachments(a)
   with patch('tkinter.Tk'),patch('tkinter.Text') as body,patch('tkinter.ttk.Frame'),patch('tkinter.ttk.Label'),patch('tkinter.ttk.Scrollbar'),patch('tkinter.ttk.Entry') as entry,patch('tkinter.ttk.Button') as button,patch('tkinter.ttk.Combobox') as chooser,patch.object(ev,'_local_bytes') as read:
    console.historical_case_selection_gui(parents)
    choose=chooser.return_value.bind.call_args.args[1];submit=button.call_args.kwargs['command']
    self.assertEqual(button.call_args.kwargs['state'],'disabled')
    body.return_value.insert.assert_not_called()
    chooser.return_value.current.return_value=0;choose()
    entry.return_value.get.return_value='Xác suất số ca tử vong báo cáo lớn hơn 100 là bao nhiêu?';submit()
    answer=json.loads(body.return_value.insert.call_args.args[1])
    self.assertEqual(answer['parent_projection_sha256'],parents[0]['projection_sha256'])
    chooser.return_value.current.return_value=1;choose();body.return_value.delete.assert_called_with('1.0','end');entry.return_value.delete.assert_called_with(0,'end')
    submit() # stale ECDC unit against selected FluSight, must not switch
    bad=json.loads(body.return_value.insert.call_args.args[1]);self.assertIsNone(bad['probability_bracket'])
    entry.return_value.get.return_value='Xác suất số ca nhập viện do cúm đã xác nhận báo cáo lớn hơn 100 là bao nhiêu?';submit()
    correct=json.loads(body.return_value.insert.call_args.args[1]);self.assertEqual(correct['parent_projection_sha256'],parents[1]['projection_sha256'])
    self.assertFalse(correct['job_created']);self.assertIsNone(correct['probability'])
    read.assert_not_called()
 def test_missing_case_is_not_negative(self):
  with tempfile.TemporaryDirectory() as s:
   d=Path(s);a=self.attachments(d);missing=d/'missing';missing.mkdir()
   rs=flu_fixture.rows();[z.__setitem__(1,'06') for z in rs]
   m=flu_fixture.FluSightTests().fixture(missing,rs)
   parents=console.load_historical_case_attachments([a[0],('flusight',*map(str,m))])
   self.assertEqual(parents[1]['status'],'UNKNOWN_CASE_NOT_FOUND')
   q=ev.project_flusight_quantile_question(parents[1],'Xác suất số ca nhập viện do cúm đã xác nhận báo cáo lớn hơn 100 là bao nhiêu?')
   self.assertEqual(q['reason'],'UNKNOWN_CASE_NOT_FOUND');self.assertIsNone(q['probability_bracket'])
if __name__=='__main__':unittest.main()
