"""Fixed-strength native residual trial: no learned parameter changes."""
from evaluate_qwen_rationale_gguf import check_adapters
SCALES={"base":0.,"half":.5,"full":1.,"repeat_base":0.}
def validate(scale):
    if type(scale) not in (float,int) or scale not in (0.,.5,1.):
        raise ValueError("Unregistered trial scale")
def select(request,path,scale):
    validate(scale)
    reply=request("/lora-adapters",[{"id":0,"scale":scale}])
    if not isinstance(reply,dict) or reply.get("success") is not True:
        raise ValueError("Adapter scale not acknowledged")
    check_adapters(request("/lora-adapters"),path,scale)
def scaled_request(request,scale):
    validate(scale)
    def wrapped(endpoint,payload):
        # Existing public helpers accept only 0/1. They supply a canonical
        # scale-1 request; the only changed field is this per-request scale.
        if endpoint!="/completion" or payload.get("lora")!=[{"id":0,"scale":1.}] or payload.get("cache_prompt") is not False:
            raise ValueError("Unexpected completion payload")
        return request(endpoint,dict(payload,lora=[{"id":0,"scale":scale}]))
    return wrapped
def stable_live(rows):
    from qwen_dialogue_termination import stable_dialogues
    return stable_dialogues(rows)
