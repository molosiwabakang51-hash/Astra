"""Screen Qwen3 target-learning gradients against disjoint capability-retention gradients.

This is a screening experiment only: it does not train or promote an adapter.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path

import qwen_history_lure_contrastive as target_data
import qwen_full_answer_retention as heldout
import qwen_retention_curriculum as retention_data
import qwen_terminal_margin as terminal
from train_qwen_rationale_transfer import MODEL, REVISION, BASE_HASHES, state_digest
from train_qwen_neural_pilot import file_digest

THRESHOLD = -0.05

def matching(matrix):
    n = len(matrix)
    if n == 0 or any(len(row) != n for row in matrix):
        raise ValueError("Expected nonempty square matrix")
    if any(not math.isfinite(x) or abs(x) > 1.000001 for row in matrix for x in row):
        raise ValueError("Invalid cosine matrix")
    edges = [sorted((j for j, value in enumerate(row) if value <= THRESHOLD),
                    key=lambda j: (row[j], j)) for row in matrix]
    owner = {}
    def augment(i, seen):
        for j in edges[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in owner or augment(owner[j], seen):
                owner[j] = i
                return True
        return False
    for i in range(n):
        augment(i, set())
    matched = {i: j for j, i in owner.items()}
    remaining = iter(j for j in range(n) if j not in owner)
    return [matched[i] if i in matched else next(remaining) for i in range(n)], len(matched)

def run(output):
    import torch
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer, AutoModelForCausalLM
    from peft import LoraConfig, get_peft_model, get_peft_model_state_dict, set_peft_model_state_dict

    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    torch.manual_seed(830127)
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    targets = target_data.suite(True)
    target_dev = target_data.suite(False)
    retention = retention_data.curriculum()
    heldout_cases = heldout.cases()
    target_text = {u for c in targets for u in (c.initial, c.current)}
    dev_text = {u for c in target_dev for u in (c.initial, c.current)}
    retention_text = {x.question for x in retention}
    heldout_text = {x.question for x in heldout_cases}
    if target_text & dev_text or retention_text & heldout_text or target_text & retention_text:
        raise RuntimeError("Train/held-out or objective overlap")
    if len(targets) != 24 or len(retention) != 24 or len(heldout_cases) != 32:
        raise RuntimeError("Unexpected frozen denominators")

    root = Path(snapshot_download(repo_id=MODEL, revision=REVISION,
        allow_patterns=["*.json", "*.safetensors", "*.txt", "*.model"]))
    hashes = {p.name: file_digest(p) for p in sorted(root.glob("*.safetensors"))}
    if root.name != REVISION or hashes != BASE_HASHES:
        raise RuntimeError("Unpinned base checkpoint")
    tok = AutoTokenizer.from_pretrained(root, trust_remote_code=False, local_files_only=True)
    base = AutoModelForCausalLM.from_pretrained(root, torch_dtype=torch.float32,
        trust_remote_code=False, local_files_only=True, low_cpu_mem_usage=True,
        attn_implementation="sdpa")
    if (base.config.model_type, base.config.num_hidden_layers, base.config.hidden_size,
        tok.eos_token_id) != ("qwen3", 28, 2048, 151645):
        raise RuntimeError("Unexpected Qwen3 architecture/tokenizer")

    def config():
        return LoraConfig(task_type="CAUSAL_LM", r=8, lora_alpha=16, lora_dropout=0.,
            bias="none", target_modules=["q_proj"], layers_to_transform=[20, 21, 22, 23],
            layers_pattern="layers")
    model = get_peft_model(base, config(), adapter_name="target")
    model.add_adapter("retention", config())
    model.set_adapter("target")
    params = [p for p in model.parameters() if p.requires_grad]
    if len(params) != 8 or sum(p.numel() for p in params) != 131072:
        raise RuntimeError("Unexpected trainable adapter scope")
    initial = {k: v.detach().clone() for k, v in
               get_peft_model_state_dict(model, adapter_name="target").items()}
    initial_hash = state_digest(initial)
    set_peft_model_state_dict(model, initial, adapter_name="retention")
    if state_digest(get_peft_model_state_dict(model, adapter_name="retention")) != initial_hash:
        raise RuntimeError("Adapters do not share identical initialization")

    encoded_targets = [target_data.encode(tok, c)[:3] for c in targets]
    encoded_retention = [retention_data.encode(tok, c) for c in retention]
    eos = tok.eos_token_id
    model.train()

    def normalized_gradient(loss):
        model.zero_grad(set_to_none=True)
        loss.backward()
        if any(p.grad is None or not torch.isfinite(p.grad).all().item() for p in params):
            raise RuntimeError("Missing or nonfinite screening gradient")
        vector = torch.cat([p.grad.detach().flatten().double() for p in params])
        model.zero_grad(set_to_none=True)
        norm = vector.norm()
        if not torch.isfinite(norm).item() or norm.item() == 0:
            raise RuntimeError("Zero or nonfinite objective gradient")
        return vector / norm

    target_vectors = []
    for ids, prefix, mask in encoded_targets:
        loss, *_ = terminal.objective(model, ids, prefix, mask, eos, True)
        target_vectors.append(normalized_gradient(loss))
    retention_vectors = []
    for ids, labels, prefix in encoded_retention:
        suffix = ids[len(prefix):]
        if not suffix or labels != [-100] * len(prefix) + suffix:
            raise RuntimeError("Retention label masking contract")
        x = torch.tensor([ids], dtype=torch.long)
        logits = model(input_ids=x, attention_mask=torch.ones_like(x),
                       use_cache=False, logits_to_keep=len(suffix) + 1).logits[0, :-1]
        loss = torch.nn.functional.cross_entropy(logits.float(), torch.tensor(suffix, dtype=torch.long))
        retention_vectors.append(normalized_gradient(loss))
    matrix = (torch.stack(target_vectors) @ torch.stack(retention_vectors).T).clamp(-1, 1).tolist()
    pairs, count = matching(matrix)
    if state_digest(get_peft_model_state_dict(model, adapter_name="target")) != initial_hash:
        raise RuntimeError("Screening mutated target adapter")
    if state_digest(get_peft_model_state_dict(model, adapter_name="retention")) != initial_hash:
        raise RuntimeError("Screening mutated retention adapter")

    flat = [x for row in matrix for x in row]
    report = {
        "status": "SCREENED_CONFLICTS_FOUND" if count else "BLOCKED_NO_SCREENED_CONFLICTS",
        "model": MODEL, "revision": REVISION, "base_weight_sha256": hashes,
        "target_curriculum_sha256": target_data.digest(targets),
        "retention_curriculum_sha256": retention_data.digest(retention),
        "heldout_retention_sha256": heldout.suite_digest(heldout_cases),
        "initial_adapter_sha256": initial_hash,
        "matrix_shape": [len(matrix), len(matrix[0])],
        "cosine_min": min(flat), "cosine_max": max(flat),
        "cosine_mean": sum(flat) / len(flat),
        "negative_count": sum(x < 0 for x in flat),
        "threshold": THRESHOLD, "conflict_count": count,
        "matching": pairs, "matrix": matrix,
        "official_ai_rating": None, "production_approved": False,
        "scope": "24 target-history objectives × 24 disjoint factual/language/arithmetic/grounding retention objectives; FP32 public CPU screening only. No adapter training, checkpoint comparison, GGUF transfer or independent score."
    }
    (output / "screening-report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return report

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
