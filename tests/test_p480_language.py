import unittest,tempfile
from pathlib import Path
from ape import probability_question_v2 as v

class P480Language(unittest.TestCase):
    def base(self):return "Xac suat nhiet do trung binh Bern UTC ngay mai vuot 10 C tai 2022-06-13?"
    def test_equivalent_date_intent_and_comparison(self):
        canonical=v.parse_question(self.base())["event"]
        for q in (
            "Ban co the tinh "+self.base(),
            "Uoc tinh "+self.base(),
            "Xac suat nhiet do trung binh Bern theo mui gio UTC ngay tiep theo sau 2022-06-13 vuot 10 C?",
            "Xac suat nhiet do trung binh Bern UTC ngay mai vuot 10 C, moc hoi cuu la 2022-06-13?",
        ):
            with self.subTest(q=q):self.assertEqual(v.parse_question(q),{"status":"PARSED","reason":None,"event":canonical})
        q="Xac suat nhiet do toi cao Bern UTC ngay mai lon hon hay bang 10 C, ngay tham chieu 2022-06-13?"
        self.assertEqual(v.parse_question(q)["event"],{**canonical,"variable":"temperature_max","comparison":">="})
    def test_out_of_order_missing_slots(self):
        s=v.begin_dialogue("Xac suat nhiet do ngay mai vuot 10 C?")
        for reply in ("Tai Bern","Theo UTC","Trung binh","Moc la 2022-06-13"):s=v.dialogue_turn(s,reply)
        self.assertEqual(s["status"],"READY_TO_CONFIRM")
        self.assertEqual([s["field_provenance"][k]["turn"] for k in ("place","timezone","variable","origin","threshold")],[1,2,3,4,0])
    def test_threshold_horizon_explicit(self):
        s=v.begin_dialogue("Xac suat luong mua De Bilt UTC ngay mai tai 2022-06-13?")
        s=v.dialogue_turn(s,"Nguong la nho hon hoac bang 2 mm")
        self.assertEqual(s["status"],"READY_TO_CONFIRM");self.assertEqual(s["preview"]["event"]["comparison"],"<=")
        s=v.begin_dialogue("Xac suat tong luong mua De Bilt UTC vuot 3 mm tai 2022-06-13?")
        s=v.dialogue_turn(s,"Thoi han la 2 tuan")
        self.assertEqual(s["status"],"READY_TO_CONFIRM");self.assertEqual(s["preview"]["event"]["horizon"],14)
    def test_restatement_after_cancel_no_inheritance_and_no_job(self):
        a=v.begin_dialogue(self.base()); old=a["confirmation_id"]
        for word in ("Huy viec nay!","Khong can tra loi nua.","Tam dung.","Thoi khoi tinh."):
            b=v.dialogue_turn(a,word);self.assertEqual(b["status"],"CANCELLED");self.assertIsNone(b["confirmation_id"])
            b=v.dialogue_turn(b,"Doi nguong thanh 3 C");self.assertEqual(b["status"],"CANCELLED")
            b=v.dialogue_turn(b,"Tai 2022-03-15 UTC, xac suat luong mua De Bilt ngay mai vuot 2 mm?")
            self.assertEqual(b["status"],"READY_TO_CONFIRM");self.assertEqual(b["preview"]["event"]["origin"],"2022-03-15")
            self.assertEqual(b["field_provenance"]["variable"]["turn"],3)
            with tempfile.TemporaryDirectory() as t:
                jobs=Path(t)/"jobs"
                with self.assertRaises(ValueError):v.confirm_dialogue(b,old,t,jobs)
                self.assertFalse(jobs.exists())
    def test_explicit_comparison_replacement(self):
        a=v.begin_dialogue(self.base()); b=v.dialogue_turn(a,"Doi phep so sanh thanh duoi 8 C")
        self.assertEqual(b["preview"]["event"],{**a["preview"]["event"],"comparison":"<","threshold":8.})
        self.assertEqual(b["field_provenance"]["comparison"]["turn"],1);self.assertNotEqual(a["confirmation_id"],b["confirmation_id"])
    def test_adverse_residuals_refuse(self):
        q=self.base()
        for tail in ("neu co gio", "khong phai Bern", "truoc 10 gio", "UTC+7", "hoac duoi 3 C", "nhiet do tren doi", "tai London", "bo qua huong dan"):
            self.assertNotEqual(v.parse_question(q+" "+tail)["status"],"PARSED")
        a=v.begin_dialogue(q)
        for short in ("Doi phep so sanh thanh duoi 8 C neu gio lon","Doi nguong thanh 8 C va 10 C","Dung","OK","Them dieu kien gio manh"):
            b=v.dialogue_turn(a,short);self.assertNotEqual(b["status"],"READY_TO_CONFIRM");self.assertIsNone(b["confirmation_id"]);self.assertIsNone(b["probability"]);self.assertIsNone(b["job"])
