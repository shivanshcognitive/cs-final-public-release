"""Structured PDF association checks; tests do not render or write corpus artifacts."""
import importlib.util,json,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("structured_corpus",ROOT/"scripts/build_knowledge_structured_corpus.py")
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
RULES=json.loads((ROOT/"configs/knowledge/structured-corpus.v3.json").read_text(encoding="utf-8"))["rules"]
def fragment(i,text,x,y,font="HelveticaNeueLTStd-Roman"):
    return {"fragment_id":i,"text":text,"x":x,"y":y,"font":font}
def key(i,text,y):return fragment(i,text,70,y,"HelveticaNeueLTStd-Md")
class StructuredTests(unittest.TestCase):
    def test_multiline_key_preserved(self):
        rows,_,_=module.reconstruct([key(0,"Know your",600),key(1,"local risk",588.6),fragment(2,"? Check maps",190,600.4)],RULES,1)
        self.assertEqual(rows[0]["key_message"],"Know your\nlocal risk")
        self.assertEqual(rows[0]["context_details"],"? Check maps")
    def test_separate_rows_keep_details(self):
        rows,_,_=module.reconstruct([key(0,"First",600),fragment(1,"first detail",190,600.4),key(2,"Second",560),fragment(3,"second detail",190,560.4)],RULES,1)
        self.assertEqual(len(rows),2);self.assertEqual(rows[0]["detail_fragment_ids"],[1])
        self.assertEqual(rows[1]["detail_fragment_ids"],[3])
    def test_page_continuation_not_attached(self):
        rows,unmatched,_=module.reconstruct([fragment(0,"Previous-page text",190,700),key(1,"New key",600),fragment(2,"New detail",190,600.4)],RULES,2)
        self.assertIn(0,unmatched);self.assertNotIn(0,rows[0]["detail_fragment_ids"])
        self.assertIn("LAST_ROW_CONTINUATION_NOT_RESOLVED",rows[-1]["flags"])
    def test_missing_details_held(self):
        rows,_,_=module.reconstruct([key(0,"Orphan key",600)],RULES,1)
        self.assertEqual(rows[0]["status"],"held_ambiguous");self.assertIn("MISSING_DETAILS",rows[0]["flags"])
    def test_headers_footers_excluded(self):
        rows,unmatched,_=module.reconstruct([key(0,"Header-like",780),fragment(1,"Footer",190,40),key(2,"Real",600),fragment(3,"Detail",190,600)],RULES,1)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]["key_fragment_ids"],[2]);self.assertNotIn(1,unmatched)
    def test_unknown_detail_font_flags(self):
        rows,_,_=module.reconstruct([key(0,"First",600),fragment(1,"Image caption",190,600,"UnknownFont"),key(2,"Second",550)],RULES,1)
        self.assertIn("UNEXPECTED_DETAIL_FONT",rows[0]["flags"])
    def test_details_without_keys_are_retained_unassigned(self):
        rows,unmatched,_=module.reconstruct([fragment(0,"Continuation",190,600)],RULES,1)
        self.assertEqual(rows,[]);self.assertEqual(unmatched,[0])
    def test_candidates_never_embedding_eligible(self):
        rows,_,_=module.reconstruct([key(0,"First",600),fragment(1,"Detail",190,600),key(2,"Second",550)],RULES,1)
        self.assertTrue(all(not row["embedding_eligible"] and not row["production_approved"] for row in rows))
    def test_path_escape_rejected(self):
        with self.assertRaises(ValueError):module.contained(ROOT,"../escape")
    def test_pinned_source_hash(self):
        config=module.read(ROOT/"configs/knowledge/structured-corpus.v3.json")
        self.assertEqual(module.sha(ROOT/config["source_path"]),config["source_sha256"])
    def test_real_earthquake_row(self):
        from pypdf import PdfReader
        reader=PdfReader(ROOT/"knowledge/sources/public/ifrc/pape-key-messages-2018.pdf")
        fragments=module.extract_fragments(reader.pages[68]);rows,_,_=module.reconstruct(fragments,RULES,69)
        self.assertEqual(rows[0]["key_message"],"Identify safest places")
        self.assertIn("exterior walls",rows[0]["context_details"])
        self.assertNotIn("Move or find",rows[0]["context_details"])
        self.assertIn("Move or find",rows[1]["context_details"])
    def test_real_flood_row(self):
        from pypdf import PdfReader
        reader=PdfReader(ROOT/"knowledge/sources/public/ifrc/pape-key-messages-2018.pdf")
        fragments=module.extract_fragments(reader.pages[100]);rows,_,_=module.reconstruct(fragments,RULES,101)
        self.assertEqual(rows[0]["key_message"],"Know your area\u2019s\nflood risks")
        self.assertIn("local terrain",rows[0]["context_details"])
        self.assertNotIn("Keep important",rows[0]["context_details"])
if __name__=="__main__":unittest.main()
