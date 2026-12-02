"""CPU-only single-worker research queue, durable status and Windows process resource logs."""
from pathlib import Path
from datetime import datetime,timezone
import os,sys,json,subprocess,time,csv,hashlib,ctypes
from ctypes import wintypes
RUN=Path(__file__).resolve().parent
WORK=RUN/"workspace"
def utc():return datetime.now(timezone.utc).isoformat()
def sha(p):
    h=hashlib.sha256()
    with Path(p).open("rb") as f:
        for data in iter(lambda:f.read(1048576),b""):h.update(data)
    return h.hexdigest()
def atomic(path,data):
    pending=path.with_suffix(path.suffix+".pending")
    pending.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8");os.replace(pending,path)
def say(message):
    line=utc()+" "+message
    print(line,flush=True)
    with (RUN/"training.log").open("a",encoding="utf-8") as f:f.write(line+"\n")
def sample(process):
    size=ctypes.c_size_t
    class Counters(ctypes.Structure):
        _fields_=[("cb",wintypes.DWORD),("PageFaultCount",wintypes.DWORD),("PeakWorkingSetSize",size),("WorkingSetSize",size),
        ("QuotaPeakPagedPoolUsage",size),("QuotaPagedPoolUsage",size),("QuotaPeakNonPagedPoolUsage",size),("QuotaNonPagedPoolUsage",size),
        ("PagefileUsage",size),("PeakPagefileUsage",size)]
    kernel=ctypes.WinDLL("kernel32",use_last_error=True);api=ctypes.WinDLL("psapi",use_last_error=True)
    api.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
    api.GetProcessMemoryInfo.restype=wintypes.BOOL
    kernel.GetProcessTimes.argtypes=[wintypes.HANDLE]+[ctypes.POINTER(wintypes.FILETIME)]*4
    kernel.GetProcessTimes.restype=wintypes.BOOL
    counters=Counters();counters.cb=ctypes.sizeof(counters)
    handle=wintypes.HANDLE(int(process._handle))
    if not api.GetProcessMemoryInfo(handle,ctypes.byref(counters),counters.cb):raise ctypes.WinError(ctypes.get_last_error())
    times=[wintypes.FILETIME() for _ in range(4)]
    if not kernel.GetProcessTimes(handle,*[ctypes.byref(t) for t in times]):raise ctypes.WinError(ctypes.get_last_error())
    ticks=lambda t:(t.dwHighDateTime<<32)+t.dwLowDateTime
    return {"cpu_seconds":(ticks(times[2])+ticks(times[3]))/1e7,"working_set_bytes":counters.WorkingSetSize,"lifetime_peak_working_set_bytes":counters.PeakWorkingSetSize}
def verify_completed():
    for base in ("artifacts/baselines","artifacts/generalization","artifacts/neural","artifacts/research-v2/selected"):
        for marker in (WORK/base).glob("**/completion.json"):
            for name,digest in json.loads(marker.read_text())["file_sha256"].items():
                if sha(marker.parent/name)!=digest:raise ValueError("Completed model changed: "+str(marker))
def main():
    binding=json.loads((RUN/"binding.json").read_text())
    for name,expected in binding["workspace_input_sha256"].items():
        if sha(WORK/name)!=expected:raise ValueError("Frozen training input changed: "+name)
    verify_completed()
    queue=json.loads((RUN/"queue.json").read_text())
    if queue.get("status")=="running":
        # An active controller is protected by an exclusive lock below; interrupted queue state is recoverable.
        pass
    lock=RUN/"controller.lock"
    with lock.open("x",encoding="utf-8") as f:json.dump({"pid":os.getpid(),"started_at_utc":utc()},f)
    env=os.environ.copy();env.update(CUDA_VISIBLE_DEVICES="-1",PYTHONDONTWRITEBYTECODE="1",OMP_NUM_THREADS="2",MKL_NUM_THREADS="2",
        OPENBLAS_NUM_THREADS="2",NUMEXPR_NUM_THREADS="2",TOKENIZERS_PARALLELISM="false",HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",TEMP=str(WORK/".tmp"),TMP=str(WORK/".tmp"),TMPDIR=str(WORK/".tmp"),MPLCONFIGDIR=str(WORK/".tmp/matplotlib"))
    python=str(WORK/".venv/Scripts/python.exe")
    try:
        queue.update(status="running",controller_pid=os.getpid(),started_at_utc=queue.get("started_at_utc",utc()),device="cpu",threads=2)
        atomic(RUN/"queue.json",queue)
        for index,job in enumerate(queue["jobs"],1):
            terminal=WORK/job["terminal"]
            terminal_ready=lambda:terminal.exists() and (job["id"]!="neural-domain" or json.loads(terminal.read_text()).get("complete") is True)
            if terminal_ready():
                verify_completed();job.update(status="completed",reused_verified=True);atomic(RUN/"queue.json",queue);continue
            args=list(job["arguments"])
            if job["id"]=="classical-domain" and (WORK/"artifacts/generalization/protocol.json").exists():args.append("--resume")
            log=RUN/(job["id"]+".log");resources=RUN/(job["id"]+"-resources.csv")
            say(f"START [{index}/{len(queue['jobs'])}] {job['id']}; CPU only, two threads")
            job.update(status="running",started_at_utc=utc(),log=log.name)
            queue["active_job"]=job["id"];atomic(RUN/"queue.json",queue)
            start=time.monotonic();cpu_peak=0.;ram_peak=0;previous=None
            with log.open("a",encoding="utf-8",buffering=1) as output,resources.open("a",encoding="utf-8",newline="") as stream:
                process=subprocess.Popen([python,"-B","-u"]+args,cwd=WORK,env=env,stdout=output,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
                job["pid"]=process.pid;atomic(RUN/"queue.json",queue)
                fields=["timestamp_utc","pid","cpu_seconds","cpu_percent_all_logical_cpus","working_set_bytes","lifetime_peak_working_set_bytes"]
                writer=csv.DictWriter(stream,fieldnames=fields)
                if stream.tell()==0:writer.writeheader()
                while True:
                    code=process.poll()
                    if code is not None:break
                    try:
                        row=sample(process);now=time.monotonic()
                        cpu=0. if previous is None else 100*(row["cpu_seconds"]-previous[1])/(now-previous[0])/(os.cpu_count() or 1)
                        previous=(now,row["cpu_seconds"]);cpu_peak=max(cpu_peak,cpu);ram_peak=max(ram_peak,row["lifetime_peak_working_set_bytes"])
                        writer.writerow({"timestamp_utc":utc(),"pid":process.pid,"cpu_percent_all_logical_cpus":max(0,cpu),**row});stream.flush()
                        job.update(cpu_seconds=row["cpu_seconds"],observed_peak_working_set_bytes=ram_peak,sampled_peak_cpu_percent=cpu_peak,
                                   wall_seconds=now-start,updated_at_utc=utc())
                        # Persist the actual latest worker output, not a fabricated percent complete.
                        with log.open(encoding="utf-8",errors="replace") as progress:
                            progress.seek(max(0,log.stat().st_size-4096));job["latest_progress"]=progress.read()[-1500:]
                        atomic(RUN/"queue.json",queue)
                    except OSError as exc:
                        if process.poll() is None:say("Resource sample unavailable: "+str(exc))
                    time.sleep(5)
                process.wait()
            job.update(exit_code=process.returncode,finished_at_utc=utc(),wall_seconds=time.monotonic()-start)
            if process.returncode!=0:raise RuntimeError(job["id"]+" failed; inspect "+log.name)
            if not terminal_ready():raise RuntimeError("Missing expected terminal: "+str(terminal))
            verify_completed();job["status"]="completed";atomic(RUN/"queue.json",queue)
            say(f"DONE [{index}/{len(queue['jobs'])}] {job['id']}; observed process RAM peak {ram_peak/1024**3:.3f} GiB")
        queue.update(status="completed",active_job=None,finished_at_utc=utc());atomic(RUN/"queue.json",queue);say("All declared fitting/evaluation jobs complete; final tests remain sealed.")
    except BaseException as exc:
        if "process" in locals() and process.poll() is None:
            process.terminate();process.wait(timeout=30)
        if "job" in locals():job.update(status="failed",error=type(exc).__name__+": "+str(exc))
        queue.update(status="failed",error=type(exc).__name__+": "+str(exc),updated_at_utc=utc());atomic(RUN/"queue.json",queue);say(queue["error"]);raise
    finally:
        # Own lock only; no directory deletion or unrelated process control.
        if lock.exists() and json.loads(lock.read_text()).get("pid")==os.getpid():lock.unlink()
if __name__=="__main__":main()
