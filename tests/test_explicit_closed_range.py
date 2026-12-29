import datetime as dt
import unittest
from unittest.mock import patch
from ape import probability_question_v2 as q

PREFIX='Xac suat nhiet do trung binh De Bilt UTC ngay mai '
TAIL=' tai 2023-10-07?'

class ExplicitClosedRange(unittest.TestCase):
    def assert_closed(self, question, lower, upper, unit='C'):
        candidate=q.preview_question(question)
        self.assertEqual(candidate['status'],'PARSED',candidate)
        e=candidate['event']
        self.assertEqual((e['comparison'],e['threshold'],e['upper'],e['unit']),('between',lower,upper,unit))
        self.assertIsNone(candidate['probability']);self.assertIsNone(candidate['job'])
        self.assertTrue(q.executable_certificate(q._canonical_question_phrases(q.norm(question)),e))
        # Exact endpoints are inside; nearby outside points are outside.
        for sample,expected in ((lower-.0001,0),(lower,1),(upper,1),(upper+.0001,0)):
            self.assertEqual(q.label(e,{dt.date.fromisoformat(e['origin'])+q.DAY:sample},dt.date.fromisoformat(e['origin'])),expected)
        return e

    def test_redundant_prefix_explicit_inclusive(self):
        for phrase in ('trong khoang tu 7.123 den 9.876 C tinh ca hai dau',
                       'nam trong khoang tu 7.123 toi 9.876 C, gom hai dau',
                       'trong khoang tu 7.123 C den 9.876 C bao gom ca hai dau',
                       'trong khoang tu 7.123 den 9.876 C ke ca hai bien'):
            self.assert_closed(PREFIX+phrase+TAIL,7.123,9.876)
        self.assert_closed('Xác suất nhiệt độ trung bình De Bilt UTC ngày mai trong khoảng từ 7,123 đến 9,876 °C, tính cả hai đầu tại 2023-10-07?',7.123,9.876)
        self.assert_closed(PREFIX+'trong khoang tu -2.53 den -2.53 C tinh ca hai dau'+TAIL,-2.53,-2.53)

    def test_unit_conversion_and_other_aggregation(self):
        self.assert_closed(PREFIX+'trong khoang tu 41 F den 59 F tinh ca hai dau'+TAIL,5.0,15.0)
        self.assert_closed('Xac suat luong mua De Bilt UTC ngay mai trong khoang tu 0.63 den 1.27 cm gom hai dau tai 2022-04-29?',6.3,12.7,'mm')
        rain='Xac suat tong luong mua De Bilt UTC trong 4 ngay trong khoang tu 10.4 den 23.7 mm tinh ca hai dau tai 2023-07-08?'
        p=q.preview_question(rain);self.assertEqual(p['status'],'PARSED',p);self.assertEqual((p['event']['aggregation'],p['event']['horizon'],p['event']['threshold'],p['event']['upper']),('sum',4,10.4,23.7))
        days=[dt.date(2023,7,9)+i*q.DAY for i in range(4)]
        for total,expected in ((10.399,0),(10.4,1),(23.7,1),(23.701,0)):
            self.assertEqual(q.label(p['event'],dict(zip(days,[total,0,0,0])),dt.date(2023,7,8)),expected)
        count='Xac suat luong mua De Bilt UTC co it nhat 2 ngay trong 5 ngay trong khoang tu 1.2 den 4.7 mm tinh ca hai dau tai 2022-08-03?'
        p=q.preview_question(count);self.assertEqual(p['status'],'PARSED',p);self.assertEqual((p['event']['aggregation'],p['event']['count'],p['event']['count_comparison'],p['event']['comparison']),('count',2,'>=','between'))

    def test_span_consumes_entire_closed_range(self):
        phrase=q.norm('nam trong khoang tu 3.9 den 11.2 C, bao gom ca hai dau')
        s='prefix '+phrase+' suffix';value,reason=q.cmp_parse(s,'temperature_mean','daily',with_span=True)
        self.assertIsNone(reason);self.assertEqual(value[:4],('between',3.9,11.2,'C'));self.assertEqual(s[value[4]:value[5]],phrase)

    def test_legacy_ranges_unchanged(self):
        for phrase in ('tu 4.27 den 8.93 C','nam trong khoang 4.27 den 8.93 C','trong khoang 4.27 den 8.93 C','khoang 4.27 den 8.93 C','tu 4.27 den 8.93 C tinh ca hai dau'):
            self.assert_closed(PREFIX+phrase+TAIL,4.27,8.93)

    def test_ambiguous_open_mixed_and_conflicting_not_ready(self):
        # No new meaning guessed for unmarked redundant prefix or explicit
        # open/mixed endpoint semantics; don't discard residual words.
        invalid=(
            'trong khoang tu 4.27 den 8.93 C',
            'nam trong khoang tu 4.27 den 8.93 C',
            'trong khoang tu 4.27 den 8.93 C khoang mo',
            'trong khoang tu 4.27 den 8.93 C khong tinh hai dau',
            'trong khoang tu 4.27 den 8.93 C chi tinh dau trai',
            'trong khoang tu 4.27 den 8.93 C chi tinh dau phai',
            'trong khoang tu 4.27 den 8.93 C tinh ca hai dau tru dau phai',
            'trong khoang tu 4.27 den 8.93 C tinh ca hai dau nhung khong tinh 8.93 C',
            'trong khoang tu (4.27 den 8.93 C] tinh ca hai dau',
            'trong khoang tu [4.27 den 8.93 C) tinh ca hai dau',
            'trong khoang tu 4.27 den 8.93 C tinh ca hai dau tro len',
            'trong khoang tu 4.27 den 8.93 C tinh ca hai dau neu gio manh',
            'trong khoang tu 4.27 den 8.93 C tinh ca hai dau vuot 6 C',
            'trong khoang tu 8.93 den 4.27 C tinh ca hai dau',
            'trong khoang tu 4.27 F den 8.93 C tinh ca hai dau',
            'trong khoang tu 4.27 den 8.93 C/km tinh ca hai dau',
            'khong phai trong khoang tu 4.27 den 8.93 C tinh ca hai dau',
            'dung tinh trong khoang tu 4.27 den 8.93 C tinh ca hai dau',
        )
        for phrase in invalid:
            with self.subTest(phrase=phrase):
                d=q.begin_dialogue(PREFIX+phrase+TAIL)
                self.assertNotEqual(d['preview']['status'],'PARSED',d)
                self.assertEqual(d['status'],'NOT_READY');self.assertIsNone(d['confirmation_id']);self.assertIsNone(d['probability']);self.assertIsNone(d['job'])
        for raw in ('Đừng '+PREFIX+'trong khoang tu 4.27 den 8.93 C tinh ca hai dau'+TAIL,
                    'Xac suat luong mua De Bilt UTC ngay mai trong khoang tu -0.1 den 3.2 mm tinh ca hai dau tai 2022-07-19?'):
            self.assertNotEqual(q.parse_question(raw)['status'],'PARSED')

    def test_distinct_date_range_and_numeric_range(self):
        text='Xac suat tong luong mua De Bilt moc 2022-10-08 UTC trong khoang tu ngay 2022-10-09 den ngay 2022-10-12, gom hai dau, trong khoang tu 8.4 den 27.3 mm tinh ca hai dau?'
        p=q.preview_question(text);self.assertEqual(p['status'],'PARSED',p)
        self.assertEqual((p['event']['origin'],p['event']['horizon'],p['event']['threshold'],p['event']['upper']),('2022-10-08',4,8.4,27.3))
        self.assertEqual(p['target_window']['first_inclusive'],'2022-10-09')
        self.assertEqual(p['target_window']['last_inclusive'],'2022-10-12')

    def test_exact_short_comparator_correction(self):
        d=q.begin_dialogue(PREFIX+'vuot 4.27 C'+TAIL)
        rest=q.dialogue_turn(d,'doi so sanh trong khoang tu 3.18 den 8.26 C tinh ca hai dau')
        self.assertEqual(rest['status'],'READY_TO_CONFIRM',rest)
        self.assertEqual(rest['preview']['event'],{**d['preview']['event'],'comparison':'between','threshold':3.18,'upper':8.26})
        self.assertIsNone(rest['probability']);self.assertIsNone(rest['job'])

    def test_native_dialogue_and_old_token_not_carried_forward(self):
        state=q.begin_dialogue(PREFIX+'vuot 4.27 C'+TAIL)
        self.assertEqual(state['status'],'READY_TO_CONFIRM')
        closed=PREFIX+'trong khoang tu 3.1 den 7.4 C tinh ca hai dau'+TAIL
        pending=q.dialogue_turn(state,closed);self.assertEqual(pending['status'],'READY_TO_CONFIRM');self.assertEqual(pending['preview']['event']['comparison'],'between')
        self.assertNotEqual(state['confirmation_id'],pending['confirmation_id'])
        ambiguous=q.dialogue_turn(pending,PREFIX+'trong khoang tu 3.1 den 7.4 C'+TAIL)
        self.assertEqual(ambiguous['status'],'NOT_READY');self.assertIsNone(ambiguous['confirmation_id'])
        with patch.object(q,'confirm_question',side_effect=AssertionError('not authorized')) as submit:
            for d,t in ((pending,state['confirmation_id']),(ambiguous,pending['confirmation_id'])):
                with self.assertRaises(ValueError):q.confirm_dialogue(d,t,'unused-data','unused-jobs')
            submit.assert_not_called()

if __name__=='__main__':unittest.main()
