"""Pinned official DistilBERT assets and local-only model construction."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from urllib.request import Request,urlopen

REPOSITORY="distilbert/distilbert-base-uncased"
REVISION="12040accade4e8a0f71eabdb258fecc2e7e948be"
# Metadata read from this exact public Hugging Face snapshot.
FILES={
 "LICENSE":(11356,"f49a4e16e68b128803cc2dcea614603632b04eac","git"),
 "README.md":(8577,"1db487d688fd5ddc3c6714a4a3a3fe5f679cbf04","git"),
 "config.json":(483,"150367d8744161cd17b3f6462a14f3a9648752da","git"),
 "tokenizer.json":(466062,"949a6f013d67eb8a5b4b5b46026217b888021b88","git"),
 "tokenizer_config.json":(48,"e5c73d8a50df1f56fb5b0b8002d7cf4010afdccb","git"),
 "vocab.txt":(231508,"fb140275c155a9c7c5a3b3e0e77a9e839594a938","git"),
 "model.safetensors":(267954768,"5e3f1108e3cb34ee048634875d8482665b65ac713291a7e32396fb18f6ff0063","sha256"),
}


def inspect_file(path,expected_size,expected_digest,kind):
    sha=hashlib.sha256()
    git=hashlib.sha1(f"blob {expected_size}\0".encode("ascii"))
    count=0
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda:handle.read(1048576),b""):
            sha.update(chunk)
            git.update(chunk)
            count+=len(chunk)
    if count!=expected_size or (sha.hexdigest() if kind=="sha256" else git.hexdigest())!=expected_digest:
        raise ValueError("Pretrained asset integrity failure: "+str(path))
    return {"file":Path(path).name,"bytes":count,"sha256":sha.hexdigest(),
            "upstream_digest":expected_digest,"upstream_digest_type":kind}


def ensure_pretrained(directory:Path):
    """Fetch only declared assets; existing assets are verified, never overwritten."""
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    verified=[]
    for name,(size,digest,kind) in FILES.items():
        target=directory/name
        if not target.exists():
            partial=directory/(name+".partial")
            if partial.exists():
                raise FileExistsError("Interrupted download requires inspection before retry: "+str(partial))
            url=f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}"
            print("Downloading pinned pretrained asset: "+name,flush=True)
            with urlopen(Request(url,headers={"User-Agent":"ChainShield-neural/0.1",
                                             "Accept-Encoding":"identity"}),timeout=90) as response:
                if response.status!=200:
                    raise ValueError("Unexpected checkpoint download status")
                count=0
                progress=0
                with partial.open("xb") as handle:
                    while chunk:=response.read(1048576):
                        count+=len(chunk)
                        if count>size:
                            raise ValueError("Pretrained asset exceeds declared size")
                        handle.write(chunk)
                        if count-progress>=32*1048576:
                            print(f"  {name}: {count:,} / {size:,} bytes",flush=True)
                            progress=count
            inspect_file(partial,size,digest,kind)
            if target.exists():
                raise FileExistsError("Asset appeared during transfer")
            partial.rename(target)
        verified.append(inspect_file(target,size,digest,kind))
    manifest={"repository":REPOSITORY,"revision":REVISION,"license":"Apache-2.0",
              "files":verified,"trust_remote_code":False}
    path=directory/"manifest.json"
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8"))!=manifest:
            raise ValueError("Pretrained manifest changed")
    else:
        with path.open("x",encoding="utf-8") as handle:
            json.dump(manifest,handle,indent=2)
            handle.write("\n")
    return manifest


def make_tokenizer(directory):
    from transformers import AutoTokenizer
    return AutoTokenizer.from_pretrained(str(directory),local_files_only=True,trust_remote_code=False)


def make_model(directory,classes,from_pretrained=True):
    from transformers import AutoConfig,AutoModelForSequenceClassification
    arguments={"num_labels":len(classes),"id2label":dict(enumerate(classes)),
               "label2id":{name:i for i,name in enumerate(classes)}}
    if from_pretrained:
        return AutoModelForSequenceClassification.from_pretrained(
            str(directory),local_files_only=True,trust_remote_code=False,
            use_safetensors=True,**arguments)
    config=AutoConfig.from_pretrained(str(directory),local_files_only=True,
                                     trust_remote_code=False,**arguments)
    return AutoModelForSequenceClassification.from_config(config,trust_remote_code=False)


def encode_texts(texts,tokenizer,maximum_length=128):
    result=tokenizer(list(texts),padding="max_length",truncation=True,
                     max_length=maximum_length,return_tensors="pt")
    return {name:result[name] for name in ("input_ids","attention_mask")}
