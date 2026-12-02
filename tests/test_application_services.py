"""Application-service behavior and saved-development-prediction parity; no fitting."""
from pathlib import Path
from types import SimpleNamespace
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from unittest import mock
import csv,hashlib,importlib.util,json,math,shutil,sys,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
import numpy as np
from sklearn.pipeline import Pipeline
from chainshield.services import ModelRegistry,ShipmentRiskService,TextClassificationService,IncidentAnalysisService,ServiceFault
from chainshield.services.types import Prediction,ServiceResponse
from chainshield.services.calibration import calibrate,decision
from chainshield.services import models
from chainshield.services.validation import type_scope,MAX_TEXT_CHARACTERS
SOURCE=ROOT/"artifacts/research-v2/local_runs/cpu_research_v2_20261114T155629Z/workspace"
FROZEN=json.loads((ROOT/"artifacts/research-v2/closeout/freeze.json").read_text())
def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(data),encoding="utf-8")
def read_rows(path):
    with path.open(encoding="utf-8",newline="") as f:return list(csv.DictReader(f))
class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="service-fixture-",dir=ROOT/".tmp");self.root=Path(self.tmp.name)
        original=next(x for x in FROZEN["models"] if x["id"]=="dataco_risk")
        self.entry=deepcopy(original);self.entry.update(model_path="models/dataco/model.joblib",calibration_path="models/dataco/calibration.json")
        for src,dest in [(ROOT/original["model_path"],self.root/self.entry["model_path"]),((ROOT/original["model_path"]).parent/"metadata.json",self.root/"models/dataco/metadata.json"),(ROOT/original["calibration_path"],self.root/self.entry["calibration_path"])]:
            dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dest)
        self.policy=deepcopy(FROZEN["review_policy"])
        self.bound={p.relative_to(self.root).as_posix():models.sha256(p) for p in (self.root/"models/dataco").iterdir()}
        self.commit()
    def tearDown(self):self.tmp.cleanup()
    def commit(self):
        self.freeze={"models":[self.entry],"review_policy":self.policy,"file_sha256":self.bound,"test_results_seen_before_freeze":False}
        write(self.root/"freeze.json",self.freeze)
        write(self.root/"registry.json",{"models":[self.entry],"review_policy":self.policy,"freeze_path":"freeze.json","freeze_sha256":models.sha256(self.root/"freeze.json")})
    def registry(self):return ModelRegistry(self.root,"registry.json")
    def test_verified_cache_deserializes_once_and_descriptions_are_copies(self):
        with mock.patch.object(models.joblib,"load",wraps=models.joblib.load) as loader:
            registry=self.registry()
            with ThreadPoolExecutor(max_workers=4) as pool:info=list(pool.map(lambda _:registry.describe("dataco_risk"),range(8)))
            self.assertEqual(loader.call_count,1)
            info[0]["classes"].clear()
            self.assertEqual(registry.describe("dataco_risk")["classes"],[0,1])
    def test_corrupt_model_is_rejected_before_deserialization(self):
        path=self.root/self.entry["model_path"];path.write_bytes(path.read_bytes()+b"changed")
        with mock.patch.object(models.joblib,"load") as loader:
            with self.assertRaises(ServiceFault) as error:self.registry().describe("dataco_risk")
            self.assertEqual(error.exception.code,"MODEL_INTEGRITY_ERROR");loader.assert_not_called()
    def test_changed_calibration_invalidates_existing_cache(self):
        registry=self.registry();registry.describe("dataco_risk")
        (self.root/self.entry["calibration_path"]).write_text("{}")
        with self.assertRaises(ServiceFault) as error:registry.describe("dataco_risk")
        self.assertEqual(error.exception.code,"MODEL_INTEGRITY_ERROR")
    def test_missing_model_becomes_explicit_service_error(self):
        registry=self.registry();(self.root/self.entry["model_path"]).unlink()
        result=ShipmentRiskService(registry).predict({"shipping_mode":"Standard Class","scheduled_shipping_days":4})
        self.assertEqual(result.status,"error");self.assertEqual(result.error.code,"MODEL_MISSING")
    def test_registry_cannot_override_frozen_review_threshold(self):
        p=self.root/"registry.json";d=json.loads(p.read_text());d["review_policy"]["confidence_threshold"]=.1;write(p,d)
        with self.assertRaises(ServiceFault) as error:self.registry()
        self.assertEqual(error.exception.code,"REGISTRY_INTEGRITY_ERROR")
    def test_registry_change_after_cache_load_is_rejected(self):
        registry=self.registry();registry.describe("dataco_risk");p=self.root/"registry.json";p.write_text(p.read_text()+" ")
        with self.assertRaises(ServiceFault) as error:registry.describe("dataco_risk")
        self.assertEqual(error.exception.code,"REGISTRY_INTEGRITY_ERROR")
    def test_escaping_paths_rejected_without_deserialization(self):
        self.entry["model_path"]="../outside/model.joblib";self.commit()
        with mock.patch.object(models.joblib,"load") as loader:
            with self.assertRaises(ServiceFault) as error:self.registry()
            self.assertEqual(error.exception.code,"REGISTRY_PATH_INVALID");loader.assert_not_called()
    def test_unbound_artifact_rejected(self):
        self.bound.pop("models/dataco/calibration.json");self.commit()
        with self.assertRaises(ServiceFault) as error:self.registry()
        self.assertEqual(error.exception.code,"REGISTRY_INTEGRITY_ERROR")
    def test_full_health_verification_detects_corruption(self):
        registry=self.registry();registry.describe("dataco_risk");p=self.root/self.entry["model_path"];p.write_bytes(p.read_bytes()+b"changed")
        health=registry.health()
        self.assertEqual(health["status"],"error");self.assertEqual(health["models"][0]["code"],"MODEL_INTEGRITY_ERROR")
    def test_identity_calibration_preserved(self):
        bundle=self.registry()._get("dataco_risk")
        p=np.array([[.3,.7]]);np.testing.assert_array_equal(calibrate(p,bundle.calibration),p)

class DecisionTests(unittest.TestCase):
    def bundle(self,classes,calibration,always=()):
        return SimpleNamespace(classes=classes,calibration=calibration,entry={"id":"fixture","dataset":"fixture","task":"fixture","always_review_labels":list(always)},provenance={},metadata={"model_version":"test"})
    def test_raw_label_preserved_when_calibration_disagrees(self):
        b=self.bundle(["a","b"],{"method":"sigmoid_ovr","parameters":[{"index":1,"coefficient":0.,"intercept":3.}]})
        r=decision(b,[.9,.1],True,{"confidence_threshold":.8})
        self.assertEqual(r.raw_label,"a");self.assertIsNone(r.label);self.assertEqual(r.status,"review_required")
        self.assertIn("CALIBRATION_DISAGREEMENT",r.reason_codes)
        self.assertAlmostEqual(r.confidence,r.calibrated_probabilities["a"])
        self.assertNotEqual(r.confidence,max(r.calibrated_probabilities.values()))
    def test_mandatory_rare_review_even_at_high_confidence(self):
        b=self.bundle(["other","vehicle_damage"],{"method":"identity"},["vehicle_damage"])
        r=decision(b,[.01,.99],True,{"confidence_threshold":.8})
        self.assertIsNone(r.label);self.assertEqual(r.raw_label,"vehicle_damage");self.assertIn("LABEL_REQUIRES_REVIEW",r.reason_codes)
    def test_unconfirmed_domain_requires_review_even_at_high_confidence(self):
        b=self.bundle(["a","b"],{"method":"identity"})
        r=decision(b,[.99,.01],False,{"confidence_threshold":.8})
        self.assertIn("DOMAIN_UNCONFIRMED",r.reason_codes)
    def test_exact_threshold_acceptance_preserves_frozen_boundary(self):
        b=self.bundle(["a","b"],{"method":"identity"})
        self.assertEqual(decision(b,[.8,.2],True,{"confidence_threshold":.8}).status,"predicted")
    def test_nonfinite_probabilities_rejected(self):
        for p in ([[np.nan,.3]],[[np.inf,.3]],[[-.1,1.1]],[[.2,.2]]):
            with self.subTest(p=p),self.assertRaises(ServiceFault):calibrate(p,{"method":"identity"})

class RealServicesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry=ModelRegistry(ROOT);cls.shipment=ShipmentRiskService(cls.registry);cls.text=TextClassificationService(cls.registry);cls.incident=IncidentAnalysisService(cls.registry)
    def test_all_six_frozen_models_ready(self):
        health=self.registry.health();self.assertEqual(health["status"],"ready");self.assertEqual(len(health["models"]),6)
    def test_inference_never_calls_fit_and_ignores_outcome_fields(self):
        record={"order_id":"demo","shipping_mode":"Standard Class","scheduled_shipping_days":"4","label":1,"Late_delivery_risk":1,"Customer Password":"do-not-echo"}
        with mock.patch.object(Pipeline,"fit",side_effect=AssertionError("Inference must not train")):
            result=self.shipment.predict(record,domain_eligible=True)
        self.assertIsNone(result.error);self.assertIn("late_risk_probability",result.result["details"])
        serialized=json.dumps(result.to_dict(),allow_nan=False);self.assertNotIn("do-not-echo",serialized)
        other=self.shipment.predict({"shipping_mode":"Standard Class","scheduled_shipping_days":4},domain_eligible=True)
        self.assertAlmostEqual(result.result["details"]["late_risk_probability"],other.result["details"]["late_risk_probability"])
    def test_missing_and_invalid_shipment_values(self):
        for record in ({},{"shipping_mode":"First Class"},{"shipping_mode":"First Class","scheduled_shipping_days":True},{"shipping_mode":"First Class","scheduled_shipping_days":float("nan")},{"shipping_mode":"First Class","scheduled_shipping_days":float("inf")},{"shipping_mode":"First Class","scheduled_shipping_days":-1},{"shipping_mode":[],"scheduled_shipping_days":1}):
            with self.subTest(record=record):
                r=self.shipment.predict(record);self.assertEqual(r.status,"invalid_input");self.assertIsNone(r.result)
    def test_unseen_shipping_and_inconsistent_schedule_require_review(self):
        for mode,days,reason in (("Drone",4,"UNSEEN_SHIPPING_MODE"),("First Class",4,"SHIPMENT_SCHEDULE_OUTSIDE_OBSERVED_SUPPORT")):
            r=self.shipment.predict({"shipping_mode":mode,"scheduled_shipping_days":days},domain_eligible=True)
            self.assertIsNone(r.error);self.assertIn(reason,r.result["reason_codes"]);self.assertEqual(r.status,"review_required")
    def test_shipment_explanation_reconstructs_raw_positive_log_odds(self):
        r=self.shipment.predict({"shipping_mode":"First Class","scheduled_shipping_days":1},domain_eligible=True);e=r.result["explanation"]
        score=e["intercept"]+sum(t["contribution"] for t in e["terms"])+e["unshown_contribution"]
        self.assertAlmostEqual(score,e["linear_score"])
        self.assertAlmostEqual(1/(1+math.exp(-score)),r.result["raw_probabilities"]["1"])
    def test_default_incident_outputs_unverified_unknown_exposure(self):
        r=self.incident.analyze("Flood rescue volunteers need clean water and food.","crisismmd")
        self.assertIsNone(r.error);self.assertEqual(r.result["verification_status"],"unverified_report");self.assertEqual(r.result["shipment_exposure"],"unknown");self.assertTrue(r.result["review_needed"])
        self.assertEqual(len(r.result["tasks"]),2);self.assertFalse(r.result["screening_suppressed"])
    def test_invalid_text_dataset_eligibility_and_request_ids(self):
        cases=[self.text.predict("","crisismmd_screening"),self.text.predict("x"*(MAX_TEXT_CHARACTERS+1),"crisismmd_screening"),self.text.predict("hi\\x00there".replace("\\x00",chr(0)),"crisismmd_screening"),self.text.predict("flood","crisismmd_screening",domain_eligible=1),self.text.predict("flood",["bad"]),self.text.predict("flood","crisismmd_screening",request_id={}),self.incident.analyze("flood",[])]
        for r in cases:self.assertEqual(r.status,"invalid_input")
    def test_unknown_terms_never_accepted_by_caller_eligibility(self):
        r=self.text.predict("zzzzqqqvvvxxx qqqvvvzzz","crisismmd_screening",domain_eligible=True)
        self.assertIn("NO_KNOWN_TERMS",r.result["reason_codes"]);self.assertEqual(r.status,"review_required")
    def test_unsupported_type_never_loads_or_executes_type_model(self):
        with mock.patch.object(self.registry,"_get",side_effect=AssertionError("Must not load a two-class model")):
            r=self.text.predict("Hurricane evacuation warning","india_nepal_type",domain_eligible=True,disaster_type_hint="hurricane")
        self.assertIsNone(r.error);self.assertEqual(r.result["status"],"unsupported");self.assertIsNone(r.result["raw_label"]);self.assertFalse(r.result["details"]["model_executed"])
    def test_type_requires_explicit_eligibility_and_conservative_hazard_guard(self):
        a=self.text.predict("Heavy rain in the city","india_nepal_type",domain_eligible=True)
        b=self.text.predict("Wildfire smoke near the town","india_nepal_type",domain_eligible=True,type_eligible=True)
        self.assertIn("TYPE_ELIGIBILITY_UNKNOWN",a.result["reason_codes"]);self.assertIn("TYPE_SCOPE_REQUIRES_REVIEW",b.result["reason_codes"])
        self.assertFalse(a.result["details"]["model_executed"]);self.assertFalse(b.result["details"]["model_executed"])
    def test_two_taxonomies_remain_separate(self):
        india=self.incident.analyze("Flood rescue volunteers need food.","india_nepal",domain_eligible=False,disaster_type_hint="flood")
        crisis=self.incident.analyze("Flood rescue volunteers need food.","crisismmd")
        self.assertEqual(len(india.result["tasks"]),3);self.assertEqual(len(crisis.result["tasks"]),2)
        self.assertEqual(len(india.result["tasks"]["india_nepal_humanitarian"]["classes"]),5);self.assertEqual(len(crisis.result["tasks"]["crisismmd_humanitarian"]["classes"]),8)
        json.dumps(india.to_dict(),allow_nan=False);json.dumps(crisis.to_dict(),allow_nan=False)
    def test_negative_screening_does_not_suppress_humanitarian_model(self):
        def response(text,model_id,**kwargs):
            label="not_informative" if model_id=="crisismmd_screening" else "rescue_volunteering_or_donation_effort"
            p=Prediction(model_id,"crisismmd","fixture","predicted",label,label,.95,details={"model_executed":True})
            return ServiceResponse("text_classification","request","ok",p.to_dict())
        with mock.patch.object(self.incident.classifier,"predict",side_effect=response) as method:
            r=self.incident.analyze("A report","crisismmd",domain_eligible=True)
        self.assertEqual(method.call_count,2);self.assertEqual(len(r.result["tasks"]),2);self.assertTrue(r.result["retained"]);self.assertFalse(r.result["screening_suppressed"])
        self.assertIn("SCREENING_HUMANITARIAN_DISAGREEMENT",r.result["conflicts"]);self.assertEqual(r.status,"review_required")
    def test_one_failed_task_preserves_other_result_but_requires_review(self):
        def response(text,model_id,**kwargs):
            if model_id=="crisismmd_screening":
                from chainshield.services.types import ServiceError
                return ServiceResponse("text_classification","request","error",error=ServiceError("MODEL_MISSING","Missing"))
            p=Prediction(model_id,"crisismmd","humanitarian","predicted","other_relevant_information","other_relevant_information",.9,details={"model_executed":True})
            return ServiceResponse("text_classification","request","ok",p.to_dict())
        with mock.patch.object(self.incident.classifier,"predict",side_effect=response):
            r=self.incident.analyze("A report","crisismmd",domain_eligible=True)
        self.assertEqual(len(r.result["task_errors"]),1);self.assertIn("DEPENDENT_TASK_UNAVAILABLE",r.result["conflicts"]);self.assertIsNone(r.result["tasks"]["crisismmd_humanitarian"]["label"])

class PredictionParityTests(unittest.TestCase):
    def test_saved_development_rows_match_all_six_models_and_calibration(self):
        spec=importlib.util.spec_from_file_location("frozen_closeout_reference",ROOT/"scripts/research_closeout.py")
        reference=importlib.util.module_from_spec(spec);spec.loader.exec_module(reference)
        registry=ModelRegistry(ROOT);shipment=ShipmentRiskService(registry);text=TextClassificationService(registry);compared=Counter()
        for item in FROZEN["models"]:
            folder=(ROOT/item["model_path"]).parent
            predictions=read_rows(folder/"dev_predictions.csv")[:12]
            ids={r["record_id"] for r in predictions}
            canonical=read_rows(SOURCE/"data/processed/research-v2/paired_v2/control"/item["dataset"]/"canonical.csv")
            identity="order_id" if item["dataset"]=="dataco" else "tweet_id" if item["dataset"]=="crisismmd" else "record_id"
            lookup={r[identity]:r for r in canonical if r[identity] in ids}
            classes=json.loads((folder/"metadata.json").read_text())["classes"];calibration=json.loads((ROOT/item["calibration_path"]).read_text())
            for saved in predictions:
                row=lookup[saved["record_id"]]
                if item["dataset"]=="dataco":
                    self.assertEqual(row["split"],"dev");r=shipment.predict(row,domain_eligible=True)
                else:
                    field="text_normalized" if item["dataset"]=="crisismmd" else "text"
                    r=text.predict(row[field],item["id"],domain_eligible=True,type_eligible=True)
                    if r.result and not r.result["details"]["model_executed"]:continue
                self.assertIsNone(r.error)
                self.assertEqual(str(r.result["raw_label"]),saved["predicted_label"])
                raw=np.array([[float(saved["probability:"+str(c)]) for c in classes]])
                adjusted=reference.apply_calibration(raw,calibration)[0];chosen=int(raw.argmax(axis=1)[0])
                self.assertAlmostEqual(r.result["confidence"],float(adjusted[chosen]),places=10)
                for i,c in enumerate(classes):self.assertAlmostEqual(r.result["raw_probabilities"][str(c)],raw[0,i],places=10)
                compared[item["id"]]+=1
            self.assertGreaterEqual(compared[item["id"]],3,item["id"])
        self.assertEqual(len(compared),6)

from collections import Counter
if __name__=="__main__":unittest.main()
