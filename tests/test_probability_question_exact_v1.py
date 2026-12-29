import unittest,subprocess,sys,json,datetime as dt
from fractions import Fraction as F
from unittest.mock import patch
from ape import probability_question_exact_v1 as exact
from ape import probability_question_v2 as v2
from ape import research_console_v2 as console


def question(expr,kind='luong mua',horizon='ngay mai'):
    return f'Xac suat {kind} De Bilt UTC {horizon} {expr} tai 2023-10-07?'

class ExactNumericReviewTests(unittest.TestCase):
    def test_unit_normalization_and_rational_collision(self):
        a=exact.review(question('>= 0.07 cm'));b=exact.review(question('>= 0,7 mm'))
        self.assertEqual(a['exact_event_id'],b['exact_event_id'])
        self.assertNotEqual(a['review_id'],b['review_id'])
        self.assertEqual(a['legacy_event']['threshold'],0.7000000000000001)
        self.assertEqual(exact.witness_label(a,['0.7'],source_unit='mm'),1)
        self.assertEqual(v2.label(a['legacy_event'],{dt.date(2023,10,8):0.7},dt.date(2023,10,7)),0)
        a=exact.review(question('= 1.00000000000000001 mm'));b=exact.review(question('= 1.00000000000000002 mm'))
        self.assertEqual(a['legacy_event'],b['legacy_event'])
        self.assertNotEqual(a['exact_event_id'],b['exact_event_id'])
        self.assertEqual(exact.witness_label(a,['1.00000000000000001'],source_unit='mm'),1)
        self.assertEqual(exact.witness_label(b,['1.00000000000000001'],source_unit='mm'),0)
    def test_comparisons_fahrenheit_range(self):
        # 40.1F == 4.5C, 32.1F = 1/18C, not a rounded finite decimal.
        a=exact.review(question('= 40,1 F','nhiet do trung binh'))
        self.assertEqual(a['exact_event']['threshold'],{'numerator':'9','denominator':'2'})
        self.assertEqual(exact.witness_label(a,['4.5'],source_unit='C'),1)
        a=exact.review(question('<= 32.1 F','nhiet do trung binh'))
        self.assertEqual(a['exact_event']['threshold'],{'numerator':'1','denominator':'18'})
        self.assertEqual(exact.witness_label(a,['0.055555555555555555'],source_unit='C'),1)
        self.assertEqual(exact.witness_label(a,['0.055555555555555556'],source_unit='C'),0)
        a=exact.review(question('trong khoang tu 0,63 den 0,83 cm tinh ca hai dau'))
        for v,y in [('6.3',1),('8.3',1),('6.299999999999999999',0),('8.300000000000000001',0)]:
            self.assertEqual(exact.witness_label(a,[v],source_unit='mm'),y)
        for op,expect in [('>',False),('>=',True),('<',False),('<=',True),('==',True)]:
            self.assertEqual(exact.compare_exact('0.7',op,F(7,10)),expect)
    def test_range_open_mixed_and_collapse_refusal(self):
        for expr in ('trong khoang tu 0.63 den 0.83 cm','tu 0.07 cm den 1.1 mm','tu 0.07 den 0.83 cm khong tinh hai dau'):
            self.assertNotEqual(exact.review(question(expr))['status'],'REVIEW_ONLY')
            self.assertIsNotNone(exact.parse_exact_comparison(expr,'precipitation','daily')[1])
        a=exact.review(question('tu 1.00000000000000002 den 1.00000000000000001 mm'))
        self.assertEqual((a['legacy_status'],a['status'],a['reason']),('PARSED','EXACT_REFUSED','REVERSED_RANGE'))
        lo='0.'+'0'*324+'1'
        a=exact.review(question('= '+lo+' mm'))
        self.assertEqual(a['legacy_event']['threshold'],0.0)
        self.assertEqual(exact.witness_label(a,['0'],source_unit='mm'),0)
        self.assertEqual(exact.witness_label(a,[lo],source_unit='mm'),1)
        a=exact.review(question('= -'+lo+' mm'))
        self.assertEqual(a['reason'],'NEGATIVE_PHYSICAL_THRESHOLD')
    def test_missing_float_units_sum_count(self):
        a=exact.review(question('= 0.3 mm',kind='tong luong mua',horizon='trong 2 ngay'))
        self.assertEqual(exact.witness_label(a,['0.1','0.2'],source_unit='mm'),1)
        self.assertIsNone(exact.witness_label(a,['0.1',None],source_unit='mm'))
        for vals,unit in (([0.1,0.2],'mm'),(['0.1','0.2'],'cm'),([True,'0.2'],'mm'),(['-0.1','0.4'],'mm'),(['0.1'],'mm')):
            with self.assertRaises(ValueError):exact.witness_label(a,vals,source_unit=unit)
        a=exact.review(question('co it nhat 2 ngay trong 5 ngay >= 0.07 cm',horizon=''))
        self.assertEqual(a['status'],'REVIEW_ONLY',a)
        self.assertEqual(exact.witness_label(a,['0.7','0.699999999999','0.70','0','0'],source_unit='mm'),1)
        a=exact.review(question('co 2 ngay lien tiep trong 4 ngay >= 0.07 cm',horizon=''))
        self.assertEqual(a['status'],'REVIEW_ONLY',a)
        self.assertEqual(exact.witness_label(a,['0.7','0.7','0','0'],source_unit='mm'),1)
    def test_read_only_binding_and_consumers(self):
        q=question('>= 0.07 cm');a=exact.review(q)
        self.assertEqual(a,exact.validate_review(a));self.assertFalse(a['source_resolution_verified'])
        self.assertIsNone(a['job']);self.assertIsNone(a['probability']);self.assertIsNone(a['confirmation_id'])
        changed={**a,'exact_event_id':'0'*64}
        with self.assertRaises(ValueError):exact.validate_review(changed)
        old=v2.begin_dialogue(q);p=old['preview'];token=old['confirmation_id']
        with patch.object(v2,'ask',return_value='inert') as ask:
            self.assertEqual(console.ask_shared(q,'unused','unused',run=False,preview=p,dialogue=old,confirmation_id=token),'inert')
            with self.assertRaises(ValueError):console.ask_shared(q,'unused','unused',run=False,preview=a)
            with self.assertRaises(ValueError):console.ask_shared(q,'unused','unused',run=False,preview=a,dialogue=old,confirmation_id=token)
            with self.assertRaises(ValueError):v2.confirm_question(a,'unused','unused',run=False)
            with self.assertRaises(ValueError):v2.confirm_dialogue(a,token,'unused','unused',run=False)
            self.assertEqual(ask.call_count,1)
        proc=subprocess.run([sys.executable,'-m','ape.probability_question_exact_v1','--question',q],capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(proc.stdout),a)

if __name__=='__main__':unittest.main()
