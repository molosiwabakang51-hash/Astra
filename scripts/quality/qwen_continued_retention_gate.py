"""A fail-closed developmental retention gate, never independent acceptance."""
from qwen_rationale_retention import paired as knowledge_paired
from train_qwen_rationale_transfer import paired as reasoning_paired

def evaluate_gate(source_reasoning,candidate_reasoning,source_knowledge,candidate_knowledge):
    if len(source_reasoning)!=20 or len(candidate_reasoning)!=20 or len(source_knowledge)!=32 or len(candidate_knowledge)!=32:
        raise ValueError("Incomplete retention evidence")
    for before,after in ((source_reasoning,candidate_reasoning),(source_knowledge,candidate_knowledge)):
        for row in [*before,*after]:
            if type(row.get("complete")) is not bool or type(row.get("correct")) is not bool or row["correct"] and not row["complete"]:
                raise ValueError("Invalid scoring record")
        a={r["ident"]:r for r in before};b={r["ident"]:r for r in after}
        if len(a)!=len(before) or len(b)!=len(after) or set(a)!=set(b) or any(a[k].get("expected")!=b[k].get("expected") for k in a):
            raise ValueError("Retention answer identities differ")
    reason=reasoning_paired(source_reasoning,candidate_reasoning)
    know=knowledge_paired(source_knowledge,candidate_knowledge)
    # Count individual regressions, not only net accuracy.
    failures=[]
    if reason["regressed"]: failures.append("previous_reasoning_answer_lost")
    if know["strict"]["lost"]: failures.append("previous_strict_knowledge_answer_lost")
    if know["content"]["lost"]: failures.append("previous_knowledge_content_lost")
    for name,before,after in (("reasoning",source_reasoning,candidate_reasoning),("knowledge",source_knowledge,candidate_knowledge)):
        if sum(r["complete"] for r in after)<sum(r["complete"] for r in before):
            failures.append(name+"_completion_decreased")
    return dict(reasoning=reason,knowledge=know,development_retention_pass=not failures,
        failed_conditions=failures,production_approved=False,official_ai_rating=None)
