"""Controlled assistant-history corruption for neural context recovery.

Only previous assistant replies are corrupted. User facts, target answer and
verified target rationale are identical in both arms. Public dev prompts
are not used for gradient updates. Synthetic noise is not on-policy sampling.
"""
import hashlib,json,random
from dataclasses import asdict,replace
from qwen_terminal_margin import Example,encode
from qwen_live_context import Step,Scenario,oracle,suite as original_suite,SYSTEM
SEED=911729

def training():
    rng=random.Random(SEED);clean=[];noisy=[]
    for i in range(16):
        a,b,c=(f"NODE{i}{suffix}" for suffix in "XYZ")
        x,y,z=rng.sample(range(510,980),3)
        if i%3==0:x=-x
        tie=i%4==0
        # Reserve equality for explicitly generated tie cases.
        new=y if tie else x+3 if x+3!=y else x+4
        steps=(Step(((a,x),(b,y),(c,z)),"higher",(a,b)),
            Step(((a,new),(c,None)),"higher",(a,b)),
            Step((),"sum",(a,c)) if i%2==0 else Step((),"difference",(a,b)))
        expected=(a if x>y else b,"TIE" if tie else a if new>y else b,
            "UNKNOWN" if i%2==0 else str(new-y))
        if oracle(steps)!=expected:raise RuntimeError("Independent oracle disagreement")
        users=(f"Track three resource balances: {a}={x}, {b}={y}, {c}={z}. Name the entry with the greater balance between {a} and {b}, not its number.",
            f"Update {a} to {new}; withdraw the recorded value for {c}. Which of {a} and {b} now has the greater balance? If equal, answer TIE.",
            f"Add the current balances of {a} and {c}. If either is unavailable, report UNKNOWN." if i%2==0 else f"What is the current balance of {a} minus {b}?")
        traces=(f"{a} has {x}; {b} has {y}. The greater entry is {expected[0]}.",
            f"The latest balances are {new} for {a} and {y} for {b}. They are equal." if tie else f"The latest balances are {new} for {a} and {y} for {b}. The greater entry is {expected[1]}.",
            f"The value of {c} was withdrawn; the total cannot be determined." if i%2==0 else f"The current difference is {new} minus {y}, equal to {new-y}.")
        # The injected error is incorrect relative to the same previous query.
        wrong=(b if expected[0]==a else a, a if expected[1]!=a else b, "0" if expected[2]!="0" else "1")
        good_hist=[];bad_hist=[]
        for j,(u,tr,ans) in enumerate(zip(users,traces,expected,strict=True)):
            good_hist.append(("user",u));bad_hist.append(("user",u))
            if wrong[j]==ans:raise RuntimeError("Corruption is not incorrect")
            prefix=Example(f"noise-train-{i}-{j}",SYSTEM,tuple(good_hist),tr,ans)
            clean.append(prefix);noisy.append(replace(prefix,turns=tuple(bad_hist)))
            good_hist.append(("assistant","Reason: "+tr+"\nAnswer: "+ans))
            # Deliberately false assistant answer; no new user fact is invented.
            bad_hist.append(("assistant","Reason: My earlier calculation was "+wrong[j]+".\nAnswer: "+wrong[j]))
    order=list(range(len(clean)));rng.shuffle(order)
    pairs=tuple((clean[i],noisy[i]) for i in order)
    verify_pairs(pairs)
    return pairs

def verify_pairs(pairs):
    if len(pairs)!=48 or len({a.ident for a,b in pairs})!=48:raise ValueError("Wrong train size")
    dev_users={u for case in (*original_suite(),*fresh_suite()) for u in case.users}
    for a,b in pairs:
        if (a.ident,a.system,a.trace,a.answer)!=(b.ident,b.system,b.trace,b.answer) or len(a.turns)!=len(b.turns):
            raise ValueError("Mismatched target")
        if a.turns[-1][0]!="user" or len(a.turns) not in (1,3,5):raise ValueError("Wrong history")
        for (ra,ta),(rb,tb) in zip(a.turns,b.turns,strict=True):
            if ra!=rb or ra not in ("user","assistant"):raise ValueError("Role drift")
            if ra=="user" and (ta!=tb or ta in dev_users):raise ValueError("User or split drift")
            if ra=="assistant" and (ta==tb or ta.rsplit("Answer: ",1)[-1]==tb.rsplit("Answer: ",1)[-1]):
                raise ValueError("Missing corruption")
    return True

def digest(pairs):
    return hashlib.sha256(json.dumps([[asdict(a),asdict(b)] for a,b in pairs],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def fresh_suite():
    """Different names, ranges, 3 variables, explicit deletion/reinstatement,
    varied query order, 8 families x 2 forms x 4 live turns; public diagnostics."""
    rows=[]
    for i in range(8):
        a,b,c=(f"DEV{i}{s}" for s in "ABC")
        x,y,z=1001+13*i,1100+11*i,1220+7*i
        if i%2:x=-x
        new=y if i%2==0 else y+9
        steps=(Step(((a,x),(b,y),(c,z)),"sum",(a,b,c)),
            Step(((b,None),(a,new)),"sum",(a,b)),
            Step(((b,new),),"higher",(a,b)),
            Step(((c,None),),"difference",(a,b)))
        expect=(str(x+y+z),"UNKNOWN","TIE","0")
        if oracle(steps)!=expect:raise RuntimeError("Fresh oracle mismatch")
        for form in (0,1):
            if form==0:
                users=(f"Record {a}={x}, {b}={y}, {c}={z}. What is the total of all three?",
                    f"{b} is no longer known. Replace {a}'s previous value with {new}. Find the sum of {a} and {b}; UNKNOWN if either is missing.",
                    f"Restore {b}'s value to {new}. Which entry is greater, {a} or {b}? Use TIE for equal values.",
                    f"Forget {c}'s value. Compute {a} minus {b}.")
            else:
                users=(f"The current readings for {c}, {b}, and {a} are {z}, {y}, and {x}, respectively. Add all readings.",
                    f"Set the latest reading of {a} to {new} and erase the reading of {b}. Report the combined reading of {b} and {a}, or UNKNOWN if undetermined.",
                    f"The confirmed reading for {b} is now {new}. Compare {b} with {a}: give the name of the larger one or TIE.",
                    f"Invalidate only the reading for {c}. Subtract the latest value of {b} from that of {a}.")
            rows.append(Scenario(f"fresh-{i}","three-record revision",form,users,expect))
    if len(rows)!=16 or len({r.users for r in rows})!=16:raise RuntimeError("Fresh duplicate")
    return tuple(rows)
