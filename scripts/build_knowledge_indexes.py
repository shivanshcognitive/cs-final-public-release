"""Build local research indexes and record draft benchmark source coverage."""
from pathlib import Path
from collections import Counter
from datetime import datetime,timezone
import json
import socket
import sys
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.knowledge.indexing import build_indexes,file_hash

def write_coverage():
    path=ROOT/"knowledge/evaluation/coverage.v1.json"
    draft_path=ROOT/"knowledge/evaluation/questions.draft.json"
    draft=json.loads(draft_path.read_text(encoding="utf-8"))
    mapping={"assessment":["LOG-01","LOG-02"],"road_transport":["LOG-02","LOG-03"],
             "warehousing":["LOG-04","LOG-05"],"inventory":["LOG-05","LOG-06","LOG-07"],
             "flood_guidance":["IFRC-02"],"earthquake_guidance":["IFRC-02"],
             "risk_terms":["WB-01"],"situational_reporting":[]}
    gaps={"flood_guidance","earthquake_guidance","risk_terms","situational_reporting"}
    rows=[]
    for q in draft["questions"]:
        if q["category"]=="project":
            sources=q["candidate_source_ids"];state="candidate_content_available_not_gold"
        elif q["family_id"] in mapping:
            sources=mapping[q["family_id"]]
            state="not_covered_by_initial_subset" if q["family_id"] in gaps else "candidate_content_available_not_gold"
        elif q["question_id"] in ["KQ-037","KQ-038","KQ-039","KQ-040"]:
            sources=q["candidate_source_ids"];state="needs_conflict_fixture_or_policy_gold"
        else:
            sources=[];state="negative_or_tool_case_not_positive_gold"
        rows.append({"question_id":q["question_id"],"family_id":q["family_id"],"proposed_partition":q["proposed_partition"],
                     "question":q["question"],"original_candidate_source_ids":q["candidate_source_ids"],
                     "proposed_actual_source_ids":sources,"coverage_status":state,
                     "gold_block_ids":[],"gold_chunk_ids":[],"evaluation_enabled":False,
                     "gold_review_status":"not_expert_reviewed"})
    families={}
    for q in rows:families.setdefault(q["family_id"],set()).add(q["proposed_partition"])
    if len(rows)!=40 or any(len(x)!=1 for x in families.values()):raise ValueError("Draft benchmark family/size mismatch")
    report={"schema_version":1,"status":"coverage_review_only_not_gold_not_scored","created_at_utc":datetime.now(timezone.utc).isoformat(),
            "draft_questions_sha256":file_hash(draft_path),"questions":rows,
            "counts":dict(Counter(q["coverage_status"] for q in rows)),
            "partitions":dict(Counter(q["proposed_partition"] for q in rows)),
            "questions_dropped":0,"gold_reviewed":False,"retrieval_benchmark_scored":False,
            "notes":["20 questions have potential source content; this is not a claim of sufficient or expert-reviewed support",
                     "Eight external-guidance questions remain unsupported by the initial subset",
                     "Jurisdiction is unspecified in some flood/earthquake questions; international guidance cannot establish local applicability",
                     "Conflict handling needs explicit reviewed fixtures; do not fabricate official source disagreements",
                     "Benchmark questions/answers are never indexed as knowledge; original draft remains unchanged"]}
    path.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    return report

def main():
    if (ROOT/"knowledge/evaluation/coverage.v1.json").exists():raise SystemExit("Preserve existing coverage revision")
    with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("Offline index build forbids network")):
        release=build_indexes(ROOT)
    coverage=write_coverage()
    print(json.dumps({"variants":release["variants"],"build_wall_seconds":release["build_wall_seconds"],
                      "resource_evidence":release["resource_evidence"],"benchmark_coverage":coverage["counts"],
                      "benchmark_scored":False,"LLM_calls":False},indent=2))
    return 0
if __name__=="__main__":raise SystemExit(main())
