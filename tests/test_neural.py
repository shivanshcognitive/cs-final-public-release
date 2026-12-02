"""Small local neural correctness checks; no network or research-model claims."""
from __future__ import annotations
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
import numpy as np
import torch
from chainshield.nlp import bilstm
from chainshield.nlp.neural_train import (
    seed_everything,training_class_weights,batch_inputs,probabilities,checkpoint_save,
    checkpoint_load,train_network,save_final_model,load_final_model,predict_text,
)


def tiny_config():
    return {"seed":42,"maximum_length":12,"warmup_fraction":0.1,
        "gradient_clip":1.0,"checkpoint_optimizer_steps":2,
        "bilstm":{"maximum_vocabulary":40,"minimum_frequency":1,"embedding_size":8,
            "hidden_size":8,"dropout":0.2,"batch_size":2,"gradient_accumulation":2,
            "epochs":2,"learning_rate":0.01,"weight_decay":0.0}}


class EncodingTests(unittest.TestCase):
    def test_vocabulary_does_not_learn_validation_tokens(self):
        vocab=bilstm.build_vocabulary(["flood aid flood","quiet day"],maximum=20,minimum_frequency=1)
        bilstm.encode_texts(["validationonlyunique"],vocab,8)
        self.assertNotIn("validationonlyunique",vocab)
        self.assertEqual(vocab["<pad>"],0)
        self.assertEqual(vocab["<unk>"],1)

    def test_vocabulary_order_is_deterministic(self):
        one=bilstm.build_vocabulary(["flood aid","quiet day"],maximum=20,minimum_frequency=1)
        two=bilstm.build_vocabulary(["quiet day","flood aid"],maximum=20,minimum_frequency=1)
        self.assertEqual(one,two)

    def test_empty_text_keeps_one_unknown_token(self):
        encoded=bilstm.encode_texts([""],{"<pad>":0,"<unk>":1},8)
        self.assertEqual(encoded["input_ids"][0,0].item(),1)
        self.assertEqual(encoded["attention_mask"].sum().item(),1)

    def test_padding_does_not_change_bilstm_logits(self):
        seed_everything(42)
        model=bilstm.BiLSTMClassifier(20,2,8,8,0).eval()
        ids=torch.tensor([[2,3,0,0],[2,3,9,10]])
        mask=torch.tensor([[1,1,0,0],[1,1,0,0]])
        output=model(ids,mask)
        torch.testing.assert_close(output[0],output[1])

    def test_dynamic_trimming_preserves_attention_mask(self):
        encoded={"input_ids":torch.tensor([[2,3,0,0],[4,0,0,0]]),
                 "attention_mask":torch.tensor([[1,1,0,0],[1,0,0,0]])}
        inputs=batch_inputs(encoded,torch.tensor([0,1]),torch.device("cpu"))
        self.assertEqual(tuple(inputs["input_ids"].shape),(2,2))

    def test_class_weights_use_training_counts(self):
        weights=training_class_weights(["a","a","a","b"],["a","b"])
        np.testing.assert_allclose(weights.numpy(),[2/3,2])
        with self.assertRaises(ValueError):
            training_class_weights(["a"],["a","b"])

    def test_tiny_distilbert_forward_works_offline(self):
        from transformers import DistilBertConfig,DistilBertForSequenceClassification
        model=DistilBertForSequenceClassification(DistilBertConfig(
            vocab_size=24,dim=16,hidden_dim=32,n_layers=1,n_heads=2,num_labels=3))
        output=model(input_ids=torch.ones((2,6),dtype=torch.long),
                     attention_mask=torch.ones((2,6),dtype=torch.long))
        self.assertEqual(tuple(output.logits.shape),(2,3))


class LocalArtifactTests(unittest.TestCase):
    def setUp(self):
        self.previous_threads=torch.get_num_threads()
        torch.set_num_threads(1)
        self.temporary=tempfile.TemporaryDirectory(prefix="neural-test-",dir=ROOT/".tmp")
        self.directory=Path(self.temporary.name).resolve()
        self.directory.relative_to((ROOT/".tmp").resolve())

    def tearDown(self):
        self.temporary.cleanup()
        torch.set_num_threads(self.previous_threads)

    def test_checkpoint_binding_mismatch_is_rejected(self):
        state={"checkpoint_generation":1,"global_step":1,"model":{"x":torch.ones(2)}}
        checkpoint_save(self.directory,state,{"id":"one"})
        with self.assertRaises(ValueError):
            checkpoint_load(self.directory,{"id":"other"})

    def test_corrupt_newest_checkpoint_falls_back_to_valid_slot(self):
        for generation in (1,2):
            checkpoint_save(self.directory,{"checkpoint_generation":generation,
                "global_step":generation,"model":{"x":torch.tensor([generation])}},{"id":"one"})
        with (self.directory/"checkpoint-a.pt").open("wb") as handle:
            handle.write(b"interrupted latest write")
        restored=checkpoint_load(self.directory,{"id":"one"})
        self.assertEqual(restored["global_step"],1)

    def test_interrupted_training_matches_uninterrupted_training(self):
        cfg=tiny_config()
        texts=["flood aid needed","quiet sunny day","flood relief now","music sunny quiet"]*3
        labels=["yes","no","yes","no"]*3
        vocab=bilstm.build_vocabulary(texts,40,1)
        encoded=bilstm.encode_texts(texts,vocab,12)
        binding={"fixture":"deterministic-resume"}
        seed_everything(7)
        full=bilstm.make_model(vocab,["no","yes"],cfg["bilstm"])
        result=train_network(full,encoded,labels,["no","yes"],cfg,cfg["bilstm"],
            self.directory/"full",binding,torch.device("cpu"))
        self.assertTrue(result["completed"])
        seed_everything(7)
        partial=bilstm.make_model(vocab,["no","yes"],cfg["bilstm"])
        interrupted=train_network(partial,encoded,labels,["no","yes"],cfg,cfg["bilstm"],
            self.directory/"partial",binding,torch.device("cpu"),step_budget=1)
        self.assertFalse(interrupted["completed"])
        seed_everything(7)
        resumed=bilstm.make_model(vocab,["no","yes"],cfg["bilstm"])
        completed=train_network(resumed,encoded,labels,["no","yes"],cfg,cfg["bilstm"],
            self.directory/"partial",binding,torch.device("cpu"))
        self.assertTrue(completed["completed"])
        for name,value in full.state_dict().items():
            torch.testing.assert_close(value,resumed.state_dict()[name],rtol=1e-6,atol=1e-7)

    def test_safetensor_reload_and_unknown_domain_review(self):
        cfg=tiny_config()
        texts=["flood aid needed","quiet sunny day"]
        vocab=bilstm.build_vocabulary(texts,40,1)
        model=bilstm.make_model(vocab,["no","yes"],cfg["bilstm"]).eval()
        encoded=bilstm.encode_texts(texts,vocab,12)
        before=probabilities(model,encoded,torch.device("cpu"),2)
        metadata={"model":"bilstm","task":"fixture","classes":["no","yes"],
            "model_version":"test-only","config":cfg,"pretrained_directory":str(self.directory)}
        save_final_model(model,self.directory,metadata,vocab)
        restored,_,_=load_final_model(self.directory)
        after=probabilities(restored,encoded,torch.device("cpu"),2)
        np.testing.assert_allclose(before,after,rtol=1e-6,atol=1e-7)
        prediction=predict_text("flood aid",self.directory)
        self.assertEqual(prediction["status"],"review_required")
        self.assertIsNone(prediction["label"])

    def test_changed_final_weights_are_rejected(self):
        cfg=tiny_config()
        vocab={"<pad>":0,"<unk>":1,"flood":2}
        model=bilstm.make_model(vocab,["no","yes"],cfg["bilstm"])
        metadata={"model":"bilstm","task":"fixture","classes":["no","yes"],
            "model_version":"test-only","config":cfg,"pretrained_directory":str(self.directory)}
        save_final_model(model,self.directory,metadata,vocab)
        with (self.directory/"model.safetensors").open("ab") as handle:handle.write(b"tamper")
        with self.assertRaises(ValueError):
            load_final_model(self.directory)


if __name__=="__main__":
    unittest.main()
