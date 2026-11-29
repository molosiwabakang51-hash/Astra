"""Predeclared interpolation of effective LoRA deltas and developmental gate."""
from qwen_adapter_composition import compose,verify
from qwen_cross_domain_transfer import paired
from qwen_continued_retention_gate import evaluate_gate

WEIGHTS=(.75,.25)

def interpolate(source,continued):
    return compose(source,continued,weights=WEIGHTS)

def verify_interpolation(source,continued,loaded):
    return verify(source,continued,loaded,weights=WEIGHTS)

def semantic_compare(before,after):
    if len(before)!=32 or len(after)!=32:
        raise ValueError("Incomplete semantic evidence")
    for rows in (before,after):
        if any(type(r["complete"]) is not bool or type(r["correct"]) is not bool or r["correct"] and not r["complete"] for r in rows):
            raise ValueError("Malformed semantic scoring")
    p=paired(before,after)
    return dict(p,net_prompt_gain=p["prompt_gains"]-p["prompt_losses"],
        net_robust_gain=p["robust_gains"]-p["robust_losses"])

def gate(source,candidate,archive_reproduced):
    if type(archive_reproduced) is not bool:
        raise ValueError("Invalid archive flag")
    retention=evaluate_gate(source["reasoning"],candidate["reasoning"],source["knowledge"],candidate["knowledge"])
    semantic=semantic_compare(source["semantic"],candidate["semantic"])
    failures=list(retention["failed_conditions"])
    if not archive_reproduced:failures.append("archived_source_not_reproduced")
    if semantic["prompt_losses"] or semantic["robust_losses"]:failures.append("semantic_regression")
    if semantic["net_prompt_gain"]<=0 or semantic["net_robust_gain"]<=0:failures.append("no_joint_semantic_improvement")
    return dict(retention=retention,semantic=semantic,failed_conditions=failures,
        development_pass=not failures,production_approved=False,official_ai_rating=None)
