"""Sample the actual Windows training process tree; do not alter running models."""
from pathlib import Path
from datetime import datetime,timezone
import json,os,subprocess,time,csv
RUN=Path(__file__).resolve().parent
def utc():return datetime.now(timezone.utc).isoformat()
def atomic(path,data):
    pending=path.with_suffix(path.suffix+".pending");pending.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8");os.replace(pending,path)
def main():
    summary={"started_at_utc":utc(),"status":"running","scope":"Actual worker launcher and descendants; five-second snapshots. Aggregate RAM peak is sampled; individual process peaks come from Windows.",
        "historical_limit":"Earlier queue resource fields measured the venv launcher only and are not model peaks. Actual process-tree measurements begin at started_at_utc; earlier true peaks cannot be recovered.","jobs":{}}
    (RUN/"resource-measurement-notes.md").write_text("# Resource measurement correction\n\n"+summary["historical_limit"]+"\n\nUse process-tree-resources.csv and process-tree-resource-peaks.json for training resource reporting.\n")
    with (RUN/"training.log").open("a",encoding="utf-8") as f:f.write(utc()+" RESOURCE CORRECTION: launcher-only CPU/RAM fields are not model peaks; process-tree-resource-peaks.json is authoritative from now.\n")
    previous={};cpu_seen={}
    fields=["timestamp_utc","job","process_count","observed_cpu_seconds","sampled_cpu_percent_all_logical_cpus","tree_working_set_bytes","maximum_individual_lifetime_peak_bytes"]
    with (RUN/"process-tree-resources.csv").open("x",encoding="utf-8",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        while True:
            queue=json.loads((RUN/"queue.json").read_text());active=next((j for j in queue["jobs"] if j["status"]=="running"),None)
            if queue["status"] in ("completed","failed"):
                summary.update(status="finished",queue_status=queue["status"],finished_at_utc=utc());atomic(RUN/"process-tree-resource-peaks.json",summary);break
            if active and active.get("pid"):
                pid=int(active["pid"]);controller=int(queue["controller_pid"])
                script=f"""$rootPid={pid};$controllerPid={controller};
$snapshot=Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId;
$root=$snapshot | Where-Object {{ $_.ProcessId -eq $rootPid -and $_.ParentProcessId -eq $controllerPid }};
$result=@();
if($root) {{
 $wanted=@($rootPid);
 do {{
  $new=@($snapshot | Where-Object {{ $_.ParentProcessId -in $wanted -and $_.ProcessId -notin $wanted }});
  foreach($item in $new) {{$wanted+=[int]$item.ProcessId}}
 }} while($new.Count -gt 0);
 foreach($ownedPid in $wanted) {{
  try {{
   $p=Get-Process -Id $ownedPid -ErrorAction Stop;
   $result+=[pscustomobject]@{{pid=$p.Id;name=$p.ProcessName;start_ticks=$p.StartTime.ToUniversalTime().Ticks;cpu_seconds=$p.TotalProcessorTime.TotalSeconds;working_set_bytes=$p.WorkingSet64;lifetime_peak_bytes=$p.PeakWorkingSet64}}
  }} catch {{}}
 }}
}}
ConvertTo-Json -InputObject @($result) -Compress
"""
                result=subprocess.run(["powershell","-NoProfile","-Command",script],capture_output=True,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
                if result.returncode:raise RuntimeError(result.stderr)
                records=json.loads(result.stdout) or []
                if records:
                    job=active["id"];seen=cpu_seen.setdefault(job,{})
                    stats=summary["jobs"].setdefault(job,{"first_sample_at_utc":utc(),"samples":0,"observed_peak_tree_working_set_bytes":0,"sampled_peak_cpu_percent_all_logical_cpus":0,"per_process_lifetime_peak_bytes":{}})
                    for row in records:
                        key=str(row["pid"])+":"+str(row["start_ticks"]);seen[key]=max(seen.get(key,0),row["cpu_seconds"])
                        stats["per_process_lifetime_peak_bytes"][key]=max(stats["per_process_lifetime_peak_bytes"].get(key,0),row["lifetime_peak_bytes"])
                    total=sum(seen.values());now=time.monotonic()
                    cpu=0 if job not in previous else max(0,100*(total-previous[job][1])/(now-previous[job][0])/(os.cpu_count() or 1))
                    previous[job]=(now,total);rss=sum(row["working_set_bytes"] for row in records)
                    stats.update(samples=stats["samples"]+1,last_sample_at_utc=utc(),observed_cpu_seconds=total,
                        observed_peak_tree_working_set_bytes=max(stats["observed_peak_tree_working_set_bytes"],rss),
                        sampled_peak_cpu_percent_all_logical_cpus=max(stats["sampled_peak_cpu_percent_all_logical_cpus"],cpu),latest_processes=records)
                    writer.writerow({"timestamp_utc":utc(),"job":job,"process_count":len(records),"observed_cpu_seconds":total,
                        "sampled_cpu_percent_all_logical_cpus":cpu,"tree_working_set_bytes":rss,
                        "maximum_individual_lifetime_peak_bytes":max(stats["per_process_lifetime_peak_bytes"].values())});stream.flush()
                    atomic(RUN/"process-tree-resource-peaks.json",summary)
            time.sleep(5)
if __name__=="__main__":main()
