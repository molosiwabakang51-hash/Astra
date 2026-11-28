"""Frozen-source self-distillation for continued LoRA training.

Match the full vocabulary distribution on assistant suffix positions, including
EOS, using teacher-forced original training traces. No development examples.
"""
TEMPERATURE=2.
DISTILL_WEIGHT=1.
TEACHER="rationale"

def forward_kl(student,teacher,temperature=TEMPERATURE):
    import torch
    import torch.nn.functional as F
    if (type(temperature) not in (float,int) or not 0<temperature<=4 or
        student.ndim!=2 or student.shape!=teacher.shape or student.numel()==0 or
        student.shape[-1]<2 or not torch.isfinite(student).all().item() or
        not torch.isfinite(teacher).all().item()):
        raise ValueError("Invalid distillation logits")
    s=F.log_softmax(student.float()/temperature,dim=-1)
    t=F.log_softmax(teacher.detach().float()/temperature,dim=-1)
    # Mean per supervised position, not a mean over vocabulary entries.
    kl=(t.exp()*(t-s)).sum(dim=-1).mean()*temperature**2
    if not torch.isfinite(kl).item() or kl.detach().item() < -1e-5:
        raise RuntimeError("Invalid KL divergence")
    return kl

def suffix_logits(model,ids,prefix,mask):
    import torch
    n=len(ids)-len(prefix)
    if (not prefix or ids[:len(prefix)]!=prefix or n!=len(mask) or
        not 1<=n<=256 or any(type(i) is not int or i<0 for i in ids) or
        any(m not in (0,1) for m in mask) or mask[-1]!=1):
        raise ValueError("Invalid teacher-forced suffix")
    x=torch.tensor([ids],dtype=torch.long)
    result=model(input_ids=x,attention_mask=torch.ones_like(x),use_cache=False,logits_to_keep=n+1)
    if result.logits.ndim!=3 or result.logits.shape[:2]!=(1,n+1):
        raise RuntimeError("Unexpected projection shape")
    # Position immediately before first suffix token through EOS prediction.
    return result.logits[0,:-1,:]

def teacher_loss(model,student,ids,prefix,mask):
    import torch
    if student==TEACHER or not isinstance(student,str) or not student or model.active_adapter!=student:
        raise ValueError("Wrong active student")
    training=model.training
    try:
        model.set_adapter(TEACHER)
        model.eval()
        with torch.no_grad():
            teacher=suffix_logits(model,ids,prefix,mask).detach()
    finally:
        model.set_adapter(student)
        model.train(training)
    if model.active_adapter!=student:
        raise RuntimeError("Student not restored")
    current=suffix_logits(model,ids,prefix,mask)
    if not current.requires_grad or teacher.requires_grad:
        raise RuntimeError("Teacher/student gradient isolation failed")
    return forward_kl(current,teacher)
