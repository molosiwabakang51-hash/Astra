"""Optional Linux host RSS observations, not physical-device or exact peak evidence."""
import hashlib
import threading
import time
from pathlib import Path

INTERVAL_MS=20
MAX_STATUS=65536

def _read(path,limit):
    with path.open("rb") as f:raw=f.read(limit+1)
    if len(raw)>limit:raise ValueError("Proc entry too large")
    return raw.decode("ascii")

def _start_time(root):
    # comm may contain spaces and parentheses; last ')' ends the name.
    stat=_read(root/"stat",4096)
    tail=stat[stat.rfind(")")+1:].split()
    # Field 22 (starttime), tail starts at field 3 (state).
    if len(tail)<20 or not tail[19].isdigit():raise ValueError("Invalid process identity")
    return int(tail[19])

def read_rss(root,identity):
    if _start_time(root)!=identity:raise ValueError("Process identity changed")
    status=_read(root/"status",MAX_STATUS)
    rows=[s.split() for s in status.splitlines() if s.startswith("VmRSS:")]
    if len(rows)!=1 or len(rows[0])!=3 or rows[0][2]!="kB" or not rows[0][1].isdigit():
        raise ValueError("RSS unavailable")
    value=int(rows[0][1])*1024
    if value<=0 or _start_time(root)!=identity:raise ValueError("Process identity changed or RSS missing")
    return value

class Sampler:
    def __init__(self,pid,*,proc=Path("/proc"),interval_ms=INTERVAL_MS):
        if type(pid) is not int or pid<1 or type(interval_ms) is not int or not 10<=interval_ms<=1000:
            raise ValueError("Invalid observation parameters")
        self.root=proc/str(pid);self.interval_ms=interval_ms
        self.peak=None;self.samples=0;self.failed=False;self.identity=None
        self.stop=threading.Event();self.thread=None

    def _sample(self):
        if self.failed:return
        try:
            value=read_rss(self.root,self.identity)
            self.peak=max(self.peak or 0,value);self.samples+=1
        except (OSError,UnicodeError,ValueError):
            self.failed=True

    def _loop(self):
        while not self.stop.wait(self.interval_ms/1000):
            self._sample()

    def __enter__(self):
        if self.thread is not None:raise RuntimeError("Sampler not reusable")
        try:self.identity=_start_time(self.root)
        except (OSError,UnicodeError,ValueError):self.failed=True
        self._sample()
        self.thread=threading.Thread(target=self._loop,daemon=True,name="acie-rss-observation")
        self.thread.start()
        return self

    def __exit__(self,*_):
        self.stop.set();self.thread.join()
        self._sample()

    def observation(self):
        if self.thread is None or self.thread.is_alive() or not self.stop.is_set():raise RuntimeError("Observation not finished")
        return dict(method="linux_proc_vm_rss_sampled_lower_bound",interval_ms=self.interval_ms,
            samples=self.samples,observed_peak_rss_bytes=None if self.failed or not self.samples else self.peak,
            status="unavailable" if self.failed or not self.samples else "sampled",
            scope="single native server process; not exact peak RAM, aggregate system RAM, Android or independent evidence")

def bind_observation(case,transcript_line,observation):
    # Exact transcript line (including newline); no raw prompts or answers.
    if not isinstance(transcript_line,bytes) or not transcript_line.endswith(b"\n"):
        raise ValueError("Invalid transcript line")
    return dict(variant_id=case["variant_id"],line_sha256=hashlib.sha256(transcript_line).hexdigest(),**observation)
