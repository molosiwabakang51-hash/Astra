"""Reviewer-local preflight of all committed private v2 rubric files.

No inference, grading, upload, prompt export or certification. Run on isolated
reviewer hardware before opening any evaluation run.
"""
import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import unicodedata
from evaluate_acie_strategic_v2 import (FORMS,ROUTES,HEX,require,matches,index_manifest,manifest_digest,read_json)
from run_acie_private_model_only import private_plan

def normalized(turns):
    # Keep ordered turn boundaries; conservative normalization only. This
    # catches cosmetic changes, not paraphrases or conceptual contamination.
    return tuple(" ".join(unicodedata.normalize("NFKC",t).casefold().split()) for t in turns)

def audit(manifest,expected,root):
    require(matches(HEX,expected) and hmac.compare_digest(manifest_digest(manifest),expected),"external commitment mismatch")
    _,planned=index_manifest(manifest)
    require(not root.is_symlink() and root.is_dir(),"invalid private rubric directory")
    root=root.resolve()
    expected_files={v+".json" for run in planned.values() for v in run}
    actual={p.name for p in root.iterdir()}
    require(actual==expected_files,"missing or unexpected private rubric entries")
    fingerprints=set()
    counts={};total_turns=0;maximum=0
    for f in FORMS:
        for r in ROUTES:
            cases=private_plan(root,planned[f,r])
            for case,turns in cases:
                norm=normalized(turns)
                require(all(norm),"empty normalized user turn")
                # Deliberately never return these hashes: short private prompts
                # could be recovered through dictionary guessing.
                fp=hashlib.sha256(json.dumps(norm,ensure_ascii=False,separators=(",",":")).encode()).digest()
                require(fp not in fingerprints,"duplicate normalized user-turn sequence")
                fingerprints.add(fp)
                total_turns+=len(turns);maximum=max(maximum,len(turns))
            counts[f+":"+r]=len(cases)
    require(len(fingerprints)==2400,"incomplete prompt coverage")
    return dict(status="PRIVATE_PREFLIGHT_COMPLETE",protocol="ACIE-strategic-v2",
        freeze_sha256=expected,verified_rubrics=len(fingerprints),runs=counts,
        total_user_turns=total_turns,max_turns_per_case=maximum,
        normalized_duplicate_sequences=0,independent_rating_certified=False,
        release_ready=False,limitations="Verifies committed bytes, cardinality and cosmetic duplicates only. No semantic overlap, reviewer independence, prior custody, route behavior, scoring or device validation established.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest",type=Path)
    p.add_argument("private_rubrics",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--expected-freeze-sha256",required=True)
    a=p.parse_args()
    try:
        result=audit(read_json(a.manifest),a.expected_freeze_sha256,a.private_rubrics)
        fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(result,f,indent=2,allow_nan=False)
    except (ValueError,TypeError,KeyError,OSError,RecursionError):
        # Never emit a raw traceback or private filename/prompt to console.
        print("Private preflight failed. Inspect local inputs securely.")
        return 1
    return 0

if __name__=="__main__":raise SystemExit(main())
