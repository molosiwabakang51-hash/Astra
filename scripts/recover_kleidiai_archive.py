"""Recover the exact pinned KleidiAI source archive before Android CMake.

Preserves the upstream URL_HASH check and native backend flags. No substitute
archive, no disabled optimisation, no extraction or unverified cache use.
"""
import hashlib
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.request
import urllib.error

TAG="v1.32.0"
MD5="05f1953428ffe8e8c7f585dc6d508887"
URL="https://github.com/ARM-software/kleidiai/releases/download/v1.32.0/kleidiai-v1.32.0-src.tar.gz"
ORIGINAL='set(KLEIDIAI_DOWNLOAD_URL "https://github.com/ARM-software/kleidiai/releases/download/${KLEIDIAI_COMMIT_TAG}/kleidiai-${KLEIDIAI_COMMIT_TAG}-src.tar.gz")'
NAME="astra-kleidiai-v1.32.0-src.tar.gz"
LOCAL='set(KLEIDIAI_DOWNLOAD_URL "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/'+NAME+'")'
MAX=64*1024*1024

def hashes(path):
    if not path.is_file() or path.is_symlink() or not 0<path.stat().st_size<=MAX:return None
    m=hashlib.md5(usedforsecurity=False);s=hashlib.sha256();size=0
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            size+=len(block)
            if size>MAX:return None
            m.update(block);s.update(block)
    return m.hexdigest(),s.hexdigest()

def checked_source(source):
    if len(re.findall(r'set\(KLEIDIAI_COMMIT_TAG\s+"v1\.32\.0"\)',source))!=1 or len(re.findall(r'set\(KLEIDIAI_RELEASE_ARCHIVE_MD5\s+"'+MD5+r'"\)',source))!=1 or "URL_HASH MD5=${KLEIDIAI_RELEASE_ARCHIVE_MD5}" not in source:
        raise ValueError("upstream KleidiAI identity drift")
    if source.count(ORIGINAL)+source.count(LOCAL)!=1:raise ValueError("ambiguous upstream download URL")
    return source.replace(ORIGINAL,LOCAL)

def recover_archive(path,opener=urllib.request.urlopen,sleep=time.sleep):
    cached=hashes(path)
    if cached and cached[0]==MD5:return cached[1]
    if path.is_symlink():raise ValueError("unexpected archive symlink")
    path.unlink(missing_ok=True)
    last=None
    for attempt in range(3):
        fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".astra-kleidiai-")
        p=Path(tmp)
        try:
            with os.fdopen(fd,"wb") as f:
                req=urllib.request.Request(URL,headers={"User-Agent":"Astra-pinned-native-build"})
                with opener(req,timeout=90) as resp:
                    size=0
                    for block in iter(lambda:resp.read(1024*1024),b""):
                        size+=len(block)
                        if size>MAX:raise ValueError("archive exceeds size bound")
                        f.write(block)
            identity=hashes(p)
            if not identity or identity[0]!=MD5:raise ValueError("pinned upstream archive MD5 mismatch")
            os.replace(p,path);return identity[1]
        except (urllib.error.URLError,TimeoutError,ConnectionError) as e:
            last=e
            if attempt<2:sleep(2**(attempt+1))
        finally:p.unlink(missing_ok=True)
    raise RuntimeError("KleidiAI release download failed after three attempts") from last

def apply(upstream):
    path=upstream/"ggml/src/ggml-cpu/CMakeLists.txt"
    if path.is_symlink():raise ValueError("unexpected CMake symlink")
    old=path.read_text(encoding="utf-8");new=checked_source(old)
    archive=path.parent/NAME
    sha=recover_archive(archive)
    if new!=old:path.write_text(new,encoding="utf-8")
    print("Verified local KleidiAI upstream MD5 "+MD5+"; observed SHA256 "+sha,flush=True)
    return sha
