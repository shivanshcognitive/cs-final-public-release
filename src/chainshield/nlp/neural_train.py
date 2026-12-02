"""Resumable local neural training, safe final weights, and domain-aware inference."""
from __future__ import annotations
from collections import Counter
import csv
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import random
from time import perf_counter
import numpy as np
import torch
from safetensors.torch import save_file,load_file
from chainshield.ml.train import sha256
from chainshield.nlp import bilstm
from chainshield.nlp.generalization import holdout_metrics


def seed_everything(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.use_deterministic_algorithms(True,warn_only=True)


def training_class_weights(labels,classes):
    counts=Counter(labels)
    if set(counts)!=set(classes) or not classes:
        raise ValueError("Every declared class must occur in the current training fold")
    return torch.tensor([len(labels)/(len(classes)*counts[label]) for label in classes],
                        dtype=torch.float32)


def batch_inputs(encoded,indexes,device):
    selected={key:value[indexes] for key,value in encoded.items()}
    width=max(1,int(selected["attention_mask"].sum(dim=1).max()))
    return {key:value[:,:width].to(device) for key,value in selected.items()}


def logits(model,inputs):
    output=model(**inputs)
    return output.logits if hasattr(output,"logits") else output


def probabilities(model,encoded,device,batch_size):
    model.eval()
    result=[]
    with torch.inference_mode():
        for start in range(0,len(encoded["input_ids"]),batch_size):
            indexes=torch.arange(start,min(start+batch_size,len(encoded["input_ids"])))
            inputs=batch_inputs(encoded,indexes,device)
            scores=torch.softmax(logits(model,inputs).float(),dim=-1)
            result.append(scores.cpu().numpy())
    return np.vstack(result)


def atomic_json(path,value):
    temporary=Path(str(path)+".pending")
    with temporary.open("w",encoding="utf-8") as handle:
        json.dump(value,handle,indent=2,allow_nan=False)
        handle.write("\n")
    os.replace(temporary,path)


def checkpoint_save(directory,state,binding):
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    slot="a" if state["checkpoint_generation"]%2==0 else "b"
    target=directory/("checkpoint-"+slot+".pt")
    pending=directory/("checkpoint-"+slot+".pending")
    torch.save(state,pending)
    os.replace(pending,target)
    atomic_json(directory/("checkpoint-"+slot+".json"),{
        "generation":state["checkpoint_generation"],"binding":binding,
        "sha256":sha256(target),"global_step":state["global_step"]})


def checkpoint_load(directory,binding):
    candidates=[]
    for slot in ("a","b"):
        marker=Path(directory)/("checkpoint-"+slot+".json")
        path=Path(directory)/("checkpoint-"+slot+".pt")
        if not marker.exists() or not path.exists():
            continue
        record=json.loads(marker.read_text(encoding="utf-8"))
        if record["binding"]!=binding:
            raise ValueError("Checkpoint configuration/input binding differs")
        if sha256(path)==record["sha256"]:
            candidates.append((record["generation"],path))
    if not candidates:
        if any(Path(directory).glob("checkpoint-*.pt")):
            raise ValueError("No integrity-valid checkpoint slot; preserve files for inspection")
        return None
    _,path=max(candidates,key=lambda value:value[0])
    return torch.load(path,map_location="cpu",weights_only=True)


def rng_state():
    return {"torch":torch.get_rng_state(),
            "cuda":torch.cuda.get_rng_state_all() if torch.cuda.is_available() else [],
            "python":random.getstate()}


def restore_rng(state):
    torch.set_rng_state(state["torch"])
    random.setstate(state["python"])
    if torch.cuda.is_available() and state["cuda"]:
        torch.cuda.set_rng_state_all(state["cuda"])


def train_network(model,encoded,labels,classes,config,spec,directory,binding,device,
                  *,validation=None,positive_label=None,step_budget=None):
    """Main runs select best development epoch; domain runs evaluate only at the end."""
    seed_everything(config["seed"])
    model.to(device)
    class_index={label:i for i,label in enumerate(classes)}
    targets=torch.tensor([class_index[label] for label in labels],dtype=torch.long)
    weight=training_class_weights(labels,classes).to(device)
    criterion=torch.nn.CrossEntropyLoss(weight=weight)
    optimizer=torch.optim.AdamW(model.parameters(),lr=spec["learning_rate"],
                                weight_decay=spec["weight_decay"])
    batches=math.ceil(len(labels)/spec["batch_size"])
    accumulation=spec["gradient_accumulation"]
    steps_per_epoch=math.ceil(batches/accumulation)
    total_steps=steps_per_epoch*spec["epochs"]
    warmup=max(1,int(total_steps*config["warmup_fraction"]))
    def learning_rate(step):
        return (step+1)/warmup if step<warmup else max(0.0,(total_steps-step)/max(1,total_steps-warmup))
    scheduler=torch.optim.lr_scheduler.LambdaLR(optimizer,learning_rate)
    scaler=torch.amp.GradScaler("cuda",enabled=device.type=="cuda")
    state=checkpoint_load(directory,binding)
    if state is None:
        state={"epoch":0,"next_batch":0,"global_step":0,"history":[],
            "best_score":None,"best_epoch":None,"best_state":None,"loss_sum":0.0,
            "batch_count":0,"elapsed_seconds":0.0,"checkpoint_generation":0,
            "skipped_amp_steps":0}
    else:
        model.load_state_dict(state["model"])
        optimizer.load_state_dict(state["optimizer"])
        scheduler.load_state_dict(state["scheduler"])
        scaler.load_state_dict(state["scaler"])
        restore_rng(state["rng"])
        print(f"  Resumed epoch {state['epoch']+1}, next batch {state['next_batch']}, step {state['global_step']}",flush=True)
    elapsed_before=state["elapsed_seconds"]
    session_start=perf_counter()
    def persist():
        state["model"]=model.state_dict()
        state["optimizer"]=optimizer.state_dict()
        state["scheduler"]=scheduler.state_dict()
        state["scaler"]=scaler.state_dict()
        state["rng"]=rng_state()
        state["elapsed_seconds"]=elapsed_before+perf_counter()-session_start
        state["checkpoint_generation"]+=1
        checkpoint_save(directory,state,binding)
    if state["global_step"]==0 and state["epoch"]==0:
        persist()
    optimizer.zero_grad(set_to_none=True)
    starting_epoch=state["epoch"]
    for epoch in range(starting_epoch,spec["epochs"]):
        model.train()
        generator=torch.Generator().manual_seed(config["seed"]+epoch)
        permutation=torch.randperm(len(labels),generator=generator)
        start_batch=state["next_batch"] if epoch==starting_epoch else 0
        epoch_started=perf_counter()
        for batch in range(start_batch,batches):
            indexes=permutation[batch*spec["batch_size"]:(batch+1)*spec["batch_size"]]
            inputs=batch_inputs(encoded,indexes,device)
            group_start=(batch//accumulation)*accumulation
            group_size=min(accumulation,batches-group_start)
            with torch.autocast(device_type=device.type,dtype=torch.float16,enabled=device.type=="cuda"):
                loss=criterion(logits(model,inputs),targets[indexes].to(device))
                scaled_loss=loss/group_size
            scaler.scale(scaled_loss).backward()
            state["loss_sum"]+=float(loss.detach().cpu())
            state["batch_count"]+=1
            state["epoch"]=epoch
            state["next_batch"]=batch+1
            if (batch+1)%accumulation==0 or batch+1==batches:
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(model.parameters(),config["gradient_clip"])
                old_scale=scaler.get_scale()
                scaler.step(optimizer)
                scaler.update()
                if scaler.get_scale()>=old_scale:
                    scheduler.step()
                else:
                    state["skipped_amp_steps"]+=1
                optimizer.zero_grad(set_to_none=True)
                state["global_step"]+=1
                if state["global_step"]%25==0:
                    print(f"  Epoch {epoch+1}/{spec['epochs']}, batch {batch+1}/{batches}, "
                          f"step {state['global_step']}, mean loss {state['loss_sum']/state['batch_count']:.4f}",flush=True)
                if state["global_step"]%config["checkpoint_optimizer_steps"]==0:
                    persist()
                if step_budget is not None and state["global_step"]>=step_budget:
                    persist()
                    return {"completed":False,"global_step":state["global_step"]}
        record={"epoch":epoch+1,"mean_batch_loss":state["loss_sum"]/max(1,state["batch_count"]),
                "epoch_session_seconds":perf_counter()-epoch_started}
        if validation is not None:
            dev_probs=probabilities(model,validation["encoded"],device,spec["batch_size"])
            metrics=holdout_metrics(validation["labels"],dev_probs,classes,positive_label)
            record["development_macro_f1"]=metrics["macro_f1"]
            indexes=[classes.index(y) for y in validation["labels"]]
            record["development_log_loss"]=float(-np.log(np.clip(dev_probs[np.arange(len(indexes)),indexes],1e-15,1)).mean())
            record["loss_definitions"]={"train":"Arithmetic mean of weighted cross-entropy minibatch losses","development":"Unweighted mean negative log probability of true labels; not the same objective as weighted training loss"}
            if state["best_score"] is None or metrics["macro_f1"]>state["best_score"]:
                state["best_score"]=metrics["macro_f1"]
                state["best_epoch"]=epoch+1
                state["best_state"]={name:value.detach().cpu().clone()
                                     for name,value in model.state_dict().items()}
            print(f"  Epoch {epoch+1} development macro-F1={metrics['macro_f1']:.4f}",flush=True)
        state["history"].append(record)
        state["epoch"]=epoch+1
        state["next_batch"]=0
        state["loss_sum"]=0.0
        state["batch_count"]=0
        persist()
    if validation is not None:
        if state["best_state"] is None:
            raise ValueError("No selected development checkpoint")
        model.load_state_dict(state["best_state"])
    model.eval()
    return {"completed":True,"history":state["history"],
        "trainable_parameters":sum(p.numel() for p in model.parameters() if p.requires_grad),
        "selected_epoch":state["best_epoch"] if validation is not None else spec["epochs"],
        "selection":"best_development_macro_f1" if validation is not None else "fixed_last_epoch",
        "training_wall_seconds":elapsed_before+perf_counter()-session_start,
        "global_step":state["global_step"],"skipped_amp_steps":state["skipped_amp_steps"]}


def make_components(kind,texts,classes,config,pretrained,vocabulary=None,from_pretrained=True):
    if kind=="bilstm":
        vocabulary=vocabulary or bilstm.build_vocabulary(texts,
            config["bilstm"]["maximum_vocabulary"],config["bilstm"]["minimum_frequency"])
        model=bilstm.make_model(vocabulary,classes,config["bilstm"])
        return model,vocabulary,lambda values:bilstm.encode_texts(values,vocabulary,config["maximum_length"])
    from chainshield.nlp import transformer
    tokenizer=transformer.make_tokenizer(pretrained)
    model=transformer.make_model(pretrained,classes,from_pretrained=from_pretrained)
    return model,None,lambda values:transformer.encode_texts(values,tokenizer,config["maximum_length"])


def save_final_model(model,directory,metadata,vocabulary=None):
    directory=Path(directory)
    path=directory/"model.safetensors"
    if path.exists():
        raise FileExistsError("Final neural model already exists")
    weights={name:value.detach().cpu().contiguous() for name,value in model.state_dict().items()}
    save_file(weights,str(path))
    metadata["weights_sha256"]=sha256(path)
    if vocabulary is not None:
        with (directory/"vocabulary.json").open("x",encoding="utf-8") as handle:
            json.dump(vocabulary,handle,ensure_ascii=False,sort_keys=True)
            handle.write("\n")
        metadata["vocabulary_sha256"]=sha256(directory/"vocabulary.json")
    metadata["libraries"]={name:importlib.metadata.version(name)
                          for name in ("torch","transformers","numpy","safetensors")}
    with (directory/"metadata.json").open("x",encoding="utf-8") as handle:
        json.dump(metadata,handle,indent=2)
        handle.write("\n")


def load_final_model(directory,device="cpu"):
    directory=Path(directory)
    metadata=json.loads((directory/"metadata.json").read_text(encoding="utf-8"))
    if sha256(directory/"model.safetensors")!=metadata["weights_sha256"]:
        raise ValueError("Neural weights failed integrity verification")
    vocabulary=None
    if metadata["model"]=="bilstm":
        if sha256(directory/"vocabulary.json")!=metadata["vocabulary_sha256"]:
            raise ValueError("Vocabulary failed integrity verification")
        vocabulary=json.loads((directory/"vocabulary.json").read_text(encoding="utf-8"))
    if metadata["model"]=="distilbert":
        base=Path(metadata["pretrained_directory"])
        if sha256(base/"manifest.json")!=metadata["pretrained_manifest_sha256"]:
            raise ValueError("Pinned pretrained metadata changed")
        assets=json.loads((base/"manifest.json").read_text(encoding="utf-8"))
        for entry in assets["files"]:
            if entry["file"] in {"config.json","tokenizer.json","tokenizer_config.json","vocab.txt"}:
                if sha256(base/entry["file"])!=entry["sha256"]:
                    raise ValueError("Pinned tokenizer/config asset changed")
    model,_,encode=make_components(metadata["model"],[],metadata["classes"],metadata["config"],
        metadata["pretrained_directory"],vocabulary=vocabulary,from_pretrained=False)
    model.load_state_dict(load_file(str(directory/"model.safetensors")))
    model.to(device)
    model.eval()
    return model,metadata,encode


def predict_text(text,directory,*,domain_eligible=False,minimum_confidence=0.6):
    if not isinstance(text,str) or not text.strip() or not isinstance(domain_eligible,bool):
        raise ValueError("Nonempty text and explicit domain eligibility are required")
    if not 0<=minimum_confidence<=1:
        raise ValueError("Invalid confidence threshold")
    model,metadata,encode=load_final_model(directory)
    from chainshield.research.preparation import normalize_urls_mentions
    if metadata.get("preprocessing_variant")=="url_mentions":text=normalize_urls_mentions(text)
    probs=probabilities(model,encode([text]),torch.device("cpu"),1)[0]
    index=int(np.argmax(probs))
    score=float(probs[index])
    accepted=domain_eligible and score>=minimum_confidence
    return {"task":metadata["task"],"model_version":metadata["model_version"],
        "label":metadata["classes"][index] if accepted else None,
        "candidate_label":metadata["classes"][index],"score":score,
        "status":"predicted" if accepted else "review_required",
        "reason":"" if accepted else "Domain eligibility or confidence requires review",
        "verification_status":"unverified_report","shipment_exposure":"unknown",
        "score_interpretation":"Uncalibrated classifier probability, not incident verification"}
