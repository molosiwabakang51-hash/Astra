"""Reviewer-local native backend identity, without prompts or credentials.

For a prospectively frozen host policy, capture the *actual* executable mappings
after native startup, not just the server file. Strict Linux mode, no network.
A fingerprint is evidence of comparability, not proof of independent custody.
"""
import argparse,hashlib,json,os,re
from pathlib import Path

HEX=re.compile(r"[0-9a-f]{64}")
def digest(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1048576),b""):h.update(block)
    return h.hexdigest()
def require(flag,msg):
    if not flag:raise ValueError(msg)
def spec_ok(spec):
    return (isinstance(spec,dict) and set(spec)=={"repack","sha256"} and type(spec["repack"]) is bool
            and isinstance(spec["sha256"],str) and HEX.fullmatch(spec["sha256"]) is not None)

def cpu_identity(raw,affinity):
    # Capture only hardware identifiers/feature flags, never hostname,
    # serial, clock rate, process environment or private data.
    keys={"vendor_id","model name","cpu family","model","stepping","flags","Features",
        "CPU implementer","CPU architecture","CPU variant","CPU part","CPU revision"}
    records={}
    for block in raw.strip().split("\n\n"):
        d={}
        for line in block.splitlines():
            if ":" in line:
                k,v=line.split(":",1);d[k.strip()]=v.strip()
        if "processor" not in d:continue
        cpu=int(d["processor"])
        if cpu not in affinity:continue
        require(cpu not in records,"duplicate CPU record")
        rec={k:(" ".join(sorted(v.split())) if k in ("flags","Features") else v) for k,v in d.items() if k in keys}
        require(bool(rec.get("flags") or rec.get("Features")),"missing CPU features")
        records[cpu]=rec
    require(set(records)==set(affinity) and bool(records),"CPU affinity not covered")
    return [{"cpu":k,**records[k]} for k in sorted(records)]

def executable_mappings(raw,stat,hash_file):
    entries=set()
    seen={}
    for line in raw.splitlines():
        parts=line.split(None,5)
        require(len(parts)>=5,"invalid mapping")
        if "x" not in parts[1]:continue
        name=parts[5] if len(parts)==6 else ""
        if not name or name.startswith("["):
            # Kernel-provided mappings are covered by kernel identity;
            # anonymous executable/JIT pages are not equivalent to pinned ELF.
            require(name in ("[vdso]","[vsyscall]"),"unidentified executable mapping")
            continue
        require(name.startswith("/") and not name.endswith(" (deleted)") and "\\" not in name,"unverifiable executable mapping")
        path=Path(name)
        dev=tuple(int(v,16) for v in parts[3].split(":"));ino=int(parts[4])
        s=stat(path)
        require((os.major(s.st_dev),os.minor(s.st_dev))==dev and s.st_ino==ino and ino>0,"mapping identity changed")
        if path not in seen:seen[path]=hash_file(path)
        entries.add((path.name,seen[path]))
    require(bool(entries),"missing executable mappings")
    return [{"name":n,"sha256":h} for n,h in sorted(entries)]

def capture(pid,binary_sha,repack):
    require(type(pid) is int and pid>0 and isinstance(binary_sha,str) and HEX.fullmatch(binary_sha) and type(repack) is bool,"bad capture input")
    root=Path("/proc")/str(pid)
    require(sha(root/"exe")==binary_sha,"process executable differs")
    args=(root/"cmdline").read_bytes().split(b"\0")
    expected=b"--repack" if repack else b"--no-repack"
    require([x for x in args if x in (b"--repack",b"--no-repack")]==[expected],"explicit repack setting missing")
    # Process identity stable across the read; avoid binding a reused PID.
    start=(root/"stat").read_text().rsplit(")",1)[1].split()[19]
    affinity=os.sched_getaffinity(pid)
    cpu=cpu_identity(Path("/proc/cpuinfo").read_text(),affinity)
    maps=executable_mappings((root/"maps").read_text(),lambda p:p.stat(),sha)
    require(any(x["sha256"]==binary_sha for x in maps),"runtime missing from maps")
    end=(root/"stat").read_text().rsplit(")",1)[1].split()[19]
    require(start==end and sha(root/"exe")==binary_sha,"process identity changed")
    u=os.uname()
    return dict(protocol="acie-native-runtime-profile-v1",binary_sha256=binary_sha,repack=repack,
        kernel=u.release,architecture=u.machine,cpus=cpu,executables=maps)

def validate_record(record,spec,binary_sha):
    require(spec_ok(spec) and isinstance(record,dict) and set(record)=={"protocol","binary_sha256","repack","kernel","architecture","cpus","executables"},"invalid runtime profile")
    require(record["protocol"]=="acie-native-runtime-profile-v1" and record["binary_sha256"]==binary_sha
        and record["repack"] is spec["repack"] and digest(record)==spec["sha256"],"runtime profile differs from frozen policy")
    return record

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pid",type=int);p.add_argument("binary",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--repack",choices=("on","off"),required=True)
    a=p.parse_args();record=capture(a.pid,sha(a.binary),a.repack=="on")
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w") as f:json.dump(record,f,indent=2)
    print(digest(record))
if __name__=="__main__":main()
