"""Pinned recovery of completed #597 weights; archive drift is never a pass."""
import hashlib
import json
from pathlib import Path

MANIFEST_SHA="4ad8feaba25a31d986eddc1c095604722b57152412159c6380b9fb8756ff06b9"
TRAINER_SHA="b47adeca6892687cb9c8655be988fcfdb3453a69670a6bb6de87e33a5999e109"
PINS={
    "clean_history":("fcbb533fbb8da04302eabefbf8a52fcacc53bb503ad8da1e555b6b668fa791b6","e22ac44d9e5b097cc66d6ebf34e859a003f9e5479b3fbe36ecf996b90752a7eb"),
    "noisy_history":("649b1599f798421f7f1c31f315a694a8accc5fefd3d85f15a79861b9fed67bf1","4ac18e4c1881d16cb72a0a5a8878335cfb0f2bda88c4a5c4650ffaa18c69a005"),
}

def verified_bytes(path, expected, limit):
    path=Path(path)
    if not path.is_file() or not 0<path.stat().st_size<=limit:
        raise ValueError("Missing or oversized recovery file")
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected:
        raise ValueError("Recovery file digest mismatch")
    return raw

def verify_record(name, record, identity):
    file_pin,params_pin=PINS[name]
    # Only the recovery-enabled trainer itself may differ from the executed
    # training source. Every other original source/setting must match.
    old_identity=dict(identity,source_sha256=dict(identity["source_sha256"]))
    old_identity["source_sha256"]["train_qwen_noisy_history.py"]=TRAINER_SHA
    if record.get("identity")!=old_identity:
        raise ValueError("Recovered training identity mismatch")
    if (type(record.get("steps")) is not int or record["steps"]!=48
        or record.get("original_factors_preserved") is not True
        or record.get("trainable_parameters")!=229376
        or record.get("total_adapter_parameters")!=458752
        or record.get("adapter_file_sha256")!=file_pin
        or record.get("final_parameter_sha256")!=params_pin):
        raise ValueError("Recovered parameter metadata mismatch")
    return record

def recover(root,name,identity):
    root=Path(root)
    doc=json.loads(verified_bytes(root/"training.json",MANIFEST_SHA,1024*1024))
    if doc.get("status")!="TRAINED_UNEVALUATED" or set(doc.get("training",{}))!=set(PINS):
        raise ValueError("Unexpected training report")
    record=verify_record(name,doc["training"][name],identity)
    path=root/"trained"/name/"adapter_model.safetensors"
    verified_bytes(path,PINS[name][0],4*1024*1024)
    return path,record

def compare_rows(current, archived, *, keys, timing):
    """Exact comparison except declared timing fields; identity drift fails closed."""
    if len(current)!=len(archived) or not current:
        raise ValueError("Archive row count mismatch")
    result=[]
    for i,(a,b) in enumerate(zip(current,archived,strict=True)):
        if any(k not in a or k not in b or a[k]!=b[k] for k in keys):
            raise ValueError("Archive row identity mismatch")
        differences=sorted(k for k in (a.keys()|b.keys())-set(timing)
            if k not in a or k not in b or a[k]!=b[k])
        if differences:result.append(dict(index=i,fields=differences))
    return dict(exact=not result,n=len(current),different=len(result),differences=result)
