"""Meaningful boundary tests: formatting restoration must not repair content."""
import contextlib,copy,hashlib,io,json,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts')]
from chainshield.knowledge.quote_resolution import resolve_quotes,VERSION
from chainshield.knowledge.synthesis import validate_synthesis
from chainshield.services.types import ServiceFault
import replay_luna_quote_resolution as replay

def evidence(text='Check\nitems.',cid='c1'):return [{'citation_id':cid,'text':text,'source_kind':'public_operational_guidance'}]
def candidate(quote='Check items.',cid='c1',text='Review the source.'):return {'abstained':False,'paragraphs':[{'text':text,'supports':[{'citation_id':cid,'quote':quote}]}]}
def quote(result):return result['candidate']['paragraphs'][0]['supports'][0]['quote']
class QuoteResolutionTests(unittest.TestCase):
    def test_exact_quote_not_changed(self):
        result=resolve_quotes(candidate('Check\nitems.'),evidence());self.assertEqual(result['changed_count'],0);self.assertEqual(result['audit'][0]['status'],'already_exact')
    def test_wrapped_line_restored_to_original(self):
        result=resolve_quotes(candidate(),evidence());self.assertEqual(quote(result),'Check\nitems.');self.assertEqual(result['changed_count'],1);validate_synthesis(result['candidate'],evidence())
    def test_blank_line_restored(self):
        body='Check\n\nitems.';result=resolve_quotes(candidate('Check\nitems.'),evidence(body));self.assertEqual(quote(result),body)
    def test_tabs_crlf_and_runs_restored(self):
        body='Check\t \r\nitems.';result=resolve_quotes(candidate(),evidence(body));self.assertEqual(quote(result),body)
    def test_audited_offsets_and_hash_match_source(self):
        body='Before. Check\nitems. After.';result=resolve_quotes(candidate(),evidence(body));entry=result['audit'][0]
        self.assertEqual(body[entry['source_start_char']:entry['source_end_char']],entry['resolved_quote']);self.assertEqual(entry['raw_quote'],'Check items.');self.assertEqual(entry['source_text_sha256'],hashlib.sha256(body.encode()).hexdigest());self.assertEqual(entry['resolution_version'],VERSION)
    def test_nonascii_char_offsets_are_character_not_byte_offsets(self):
        body='\u00e9\u00e9 \u4e2d\u6587\ntext';result=resolve_quotes(candidate('\u4e2d\u6587 text'),evidence(body));a=result['audit'][0];self.assertEqual(a['source_start_char'],body.index('\u4e2d'));self.assertEqual(quote(result),'\u4e2d\u6587\ntext')
    def test_inputs_are_not_mutated(self):
        raw=candidate();sources=evidence();before=copy.deepcopy((raw,sources));result=resolve_quotes(raw,sources);self.assertEqual((raw,sources),before);self.assertNotEqual(result['candidate'],raw)
    def test_paragraph_text_and_citation_never_rewritten(self):
        raw=candidate(text='Specific original prose.');result=resolve_quotes(raw,evidence());self.assertEqual(result['candidate']['paragraphs'][0]['text'],raw['paragraphs'][0]['text']);self.assertEqual(result['candidate']['paragraphs'][0]['supports'][0]['citation_id'],'c1')
    def test_ambiguous_normalized_match_not_restored(self):
        result=resolve_quotes(candidate(),evidence('Check\nitems. Other. Check\titems.'));self.assertEqual(result['unresolved_count'],1);self.assertEqual(result['audit'][0]['status'],'unresolved_ambiguous_span');self.assertEqual(quote(result),'Check items.')
    def test_overlapping_ambiguous_matches_not_restored(self):
        result=resolve_quotes(candidate('a  a'),evidence('a a a'));self.assertEqual(result['audit'][0]['status'],'unresolved_ambiguous_span')
    def test_exact_existing_duplicate_occurrences_keep_current_rule(self):
        result=resolve_quotes(candidate('Check items.'),evidence('Check items. Other. Check items.'));self.assertEqual(result['changed_count'],0);self.assertEqual(result['audit'][0]['status'],'already_exact')
    def test_missing_citation_does_not_search_other_source(self):
        result=resolve_quotes(candidate(cid='missing'),evidence());self.assertEqual(result['audit'][0]['status'],'unresolved_citation');self.assertEqual(result['changed_count'],0)
    def test_changed_words_case_and_punctuation_not_repaired(self):
        for value in ['Check goods.','check items.','Check items!','Check item.']:
            with self.subTest(value=value):self.assertEqual(resolve_quotes(candidate(value),evidence())['changed_count'],0)
    def test_changed_numbers_not_repaired(self):
        result=resolve_quotes(candidate('Keep 40 cm.'),evidence('Keep\n30 cm.'));self.assertEqual(result['changed_count'],0)
    def test_hyphen_removal_not_repaired(self):
        result=resolve_quotes(candidate('underground hazards'),evidence('under-\nground hazards'));self.assertEqual(result['changed_count'],0)
    def test_unicode_normalization_not_permitted(self):
        result=resolve_quotes(candidate('cafe\u0301 items'),evidence('caf\u00e9\nitems'));self.assertEqual(result['changed_count'],0)
    def test_nonascii_whitespace_not_normalized(self):
        result=resolve_quotes(candidate('Check items.'),evidence('Check\u00a0items.'));self.assertEqual(result['changed_count'],0)
    def test_omitted_passage_not_repaired(self):
        result=resolve_quotes(candidate('First. Third.'),evidence('First.\n\nSecond.\n\nThird.'));self.assertEqual(result['changed_count'],0)
    def test_source_span_over_quote_limit_not_restored(self):
        result=resolve_quotes(candidate('a b'),evidence('a'+' '*6000+'b'));self.assertEqual(result['audit'][0]['status'],'unresolved_source_span_bounds');self.assertEqual(result['changed_count'],0)
    def test_raw_quote_bounds_still_apply(self):
        for value in ['','   ',42,'a'*6001]:
            with self.subTest(kind=type(value).__name__):self.assertEqual(resolve_quotes(candidate(value),evidence())['audit'][0]['status'],'unresolved_quote_bounds')
    def test_duplicate_evidence_rejected(self):
        with self.assertRaises(ServiceFault):resolve_quotes(candidate(),evidence()+evidence('Other.'))
    def test_malformed_and_nonfinite_input_rejected(self):
        for value in [{'abstained':False,'paragraphs':[]},{'abstained':True,'paragraphs':[{}]},{'abstained':True,'paragraphs':[],'extra':1},float('nan')]:
            with self.subTest(value=value),self.assertRaises(ServiceFault):resolve_quotes(value,evidence())
    def test_abstention_unchanged(self):
        value={'abstained':True,'paragraphs':[]};result=resolve_quotes(value,evidence());self.assertEqual(result['candidate'],value);self.assertFalse(result['semantic_support_verified']);self.assertTrue(result['validation_still_required'])
    def test_numeric_protection_not_bypassed(self):
        result=resolve_quotes(candidate(text='Keep 70% free.'),evidence())
        with self.assertRaises(ServiceFault) as err:validate_synthesis(result['candidate'],evidence())
        self.assertEqual(err.exception.code,'SYNTHESIS_NUMBER')
    def test_protected_claim_check_not_bypassed(self):
        result=resolve_quotes(candidate(text='Shipment exposure is confirmed.'),evidence())
        with self.assertRaises(ServiceFault) as err:validate_synthesis(result['candidate'],evidence())
        self.assertEqual(err.exception.code,'SYNTHESIS_PROTECTED_CLAIM')
    def test_duplicate_supports_not_silently_deduplicated(self):
        value=candidate();value['paragraphs'][0]['supports'].append({'citation_id':'c1','quote':'Check  items.'});result=resolve_quotes(value,evidence())
        self.assertEqual(result['changed_count'],2)
        with self.assertRaises(ServiceFault) as err:validate_synthesis(result['candidate'],evidence())
        self.assertEqual(err.exception.code,'GENERATION_DUPLICATE')

class SavedReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder=(ROOT/replay.OUTPUT).resolve();cls.folder.relative_to(ROOT);cls.folder.mkdir(parents=True,exist_ok=True)
    def test_actual_saved_cases_replay_with_raw_results_unchanged(self):
        source=ROOT/'artifacts/reporting/luna-acceptance-v1/live-journal.jsonl';before=source.read_bytes()
        with tempfile.TemporaryDirectory(dir=self.folder) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);summary=replay.run(ROOT,out)
            self.assertEqual(summary['raw_expected_state_matches'],13);self.assertEqual(summary['resolved_expected_state_matches'],15);self.assertEqual(summary['changed_cases'],['N01','N07']);self.assertEqual(summary['restored_quotes'],2)
            self.assertEqual(summary['new_model_calls'],0);self.assertEqual(summary['new_cost_usd'],0);self.assertFalse(summary['acceptance_granted']);self.assertFalse(summary['new_model_evaluation'])
            cases=json.loads((out/'cases.json').read_text(encoding='utf-8'))
            for case in cases:
                self.assertEqual(case['raw_candidate']['paragraphs'] and [p['text'] for p in case['raw_candidate']['paragraphs']],[p['text'] for p in case['resolution']['candidate']['paragraphs']])
            self.assertEqual(source.read_bytes(),before)
    def test_replay_refuses_to_overwrite_previous_evidence(self):
        with tempfile.TemporaryDirectory(dir=self.folder) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);replay.run(ROOT,out)
            with self.assertRaises(RuntimeError):replay.run(ROOT,out)
    def test_replay_output_contained_in_approved_directory(self):
        with self.assertRaises(ValueError):replay.run(ROOT,ROOT/'unapproved-replay-target')
if __name__=='__main__':unittest.main()
