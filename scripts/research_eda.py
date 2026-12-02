"""Generate training-only EDA evidence; never fit a model or change source data."""
from pathlib import Path
import argparse,json,os,sys,time
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
os.environ["PYTHONDONTWRITEBYTECODE"]="1"
os.environ["TOKENIZERS_PARALLELISM"]="false"
from chainshield.research.eda import build_profiles,export_profiles,digest

def memory_peak():
    if sys.platform=="win32":
        import ctypes
        from ctypes import wintypes
        size=ctypes.c_size_t
        class Counters(ctypes.Structure):
            _fields_=[("cb",wintypes.DWORD),("PageFaultCount",wintypes.DWORD),
              ("PeakWorkingSetSize",size),("WorkingSetSize",size),
              ("QuotaPeakPagedPoolUsage",size),("QuotaPagedPoolUsage",size),
              ("QuotaPeakNonPagedPoolUsage",size),("QuotaNonPagedPoolUsage",size),
              ("PagefileUsage",size),("PeakPagefileUsage",size)]
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        api=ctypes.WinDLL("psapi",use_last_error=True)
        kernel.GetCurrentProcess.restype=wintypes.HANDLE
        api.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
        api.GetProcessMemoryInfo.restype=wintypes.BOOL
        counters=Counters();counters.cb=ctypes.sizeof(counters)
        if not api.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return {"peak_working_set_bytes":counters.PeakWorkingSetSize,"scope":"This EDA Python process lifetime"}
    import resource
    scale=1 if sys.platform=="darwin" else 1024
    return {"peak_working_set_bytes":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*scale,"scope":"This EDA Python process lifetime"}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-tokenizer",action="store_true",help="Measure pinned local DistilBERT token lengths without downloads")
    parser.add_argument("--include-redacted-examples",action="store_true",help="Private examples still require manual review before sharing")
    parser.add_argument("--output",default=None)
    parser.add_argument("--prepared-root",default=None)
    parser.add_argument("--tokenizer-dir",default="artifacts/neural/pretrained/distilbert")
    args=parser.parse_args()
    started=datetime.now(timezone.utc);clock=time.perf_counter();cpu=time.process_time()
    output=(ROOT/args.output).resolve() if args.output else ROOT/"artifacts/research-v2/eda"/started.strftime("initial_%Y%m%dT%H%M%SZ")
    output.relative_to((ROOT/"artifacts/research-v2/eda").resolve())
    if output.exists():raise FileExistsError(output)
    tokenizer=ROOT/args.tokenizer_dir if args.with_tokenizer else None
    print("EDA: eligible training records only; no model fitting or final-test scoring",flush=True)
    prepared=(ROOT/args.prepared_root).resolve() if args.prepared_root else None
    profile=build_profiles(ROOT,tokenizer,args.include_redacted_examples,prepared)
    profile["analysis_code_sha256"]={name:digest(ROOT/name) for name in ("src/chainshield/research/eda.py","scripts/research_eda.py")}
    export_profiles(profile,output)
    summary={"started_at_utc":started.isoformat(),"finished_at_utc":datetime.now(timezone.utc).isoformat(),
       "wall_seconds":time.perf_counter()-clock,"process_cpu_seconds":time.process_time()-cpu,
       "logical_processors":os.cpu_count(),"interpreter":sys.executable,
       "interpreter_role":"Existing interpreter used for analysis; fresh project-2 training environment remains pending",
       "model_training":False,"test_scoring":False,**memory_peak()}
    (output/"execution-summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    marker=json.loads((output/"completion.json").read_text())
    marker["file_sha256"]["execution-summary.json"]=digest(output/"execution-summary.json")
    (output/"completion.json").write_text(json.dumps(marker,indent=2)+"\n",encoding="utf-8")
    print("DataCo training orders:",profile["datasets"]["dataco"]["records"],flush=True)
    for task,result in profile["text_tasks"].items():
        print(task,"training rows:",result["records"],"true-token p99:",result["lengths"].get("distilbert_tokens_including_special",{}).get("p99"),flush=True)
    print("Evidence:",output,flush=True)
    print(json.dumps(summary,indent=2),flush=True)
if __name__=="__main__":main()
