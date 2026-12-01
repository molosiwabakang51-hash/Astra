import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import evaluate_acie_adaptive_live_challenge as q
class AdaptiveLiveChallengeTests(unittest.TestCase):
    def test_frozen_families_and_oracles(self):
        cases=q.cases()
        self.assertEqual(len(cases),14)
        self.assertEqual(len({c[0] for c in cases}),14)
        self.assertEqual(sum(len(c[1]) for c in cases),23)
        for _,turns,answers in cases:self.assertEqual(len(turns),len(answers))
        ans={n:a for n,_,a in cases}
        self.assertEqual(ans["permutation"],("B A D C",))
        self.assertEqual(ans["schedule"],("12",))
        self.assertEqual(len(ans["long-count"][0].split()),32)
        self.assertEqual(ans["long-context"][1].split()[-1],"99")
    def test_recovery_suite_fresh_and_frozen(self):
        cases=q.recovery_cases()
        self.assertEqual(len(cases),14)
        self.assertEqual(len({c[0] for c in cases}),14)
        self.assertEqual(sum(len(c[1]) for c in cases),21)
        self.assertTrue(all(len(turns)==len(answers) for _,turns,answers in cases))
        self.assertFalse({t for _,ts,_ in q.cases() for t in ts}&{t for _,ts,_ in cases for t in ts})
        answers={name:a for name,_,a in cases}
        self.assertEqual(answers["critical-path"],("9",))
        self.assertEqual(answers["reverse-order"],("A E D C B",))
        self.assertEqual(answers["long-update"][1].split()[0],"100")
        self.assertEqual(answers["long-sort"][0].split().count("19"),2)

    def test_strict_completion_and_missing_turn(self):
        good=dict(text="  yes ",stop="eos",truncated=False)
        self.assertEqual(q.score({"outputs":[good]},("YES","NO")),[True,False])
        for bad in (dict(good,stop="limit"),dict(good,truncated=True),dict(good,text="YES.")):
            self.assertEqual(q.score({"outputs":[bad]},("YES",)),[False])
    def test_paired_turn_and_dialogue_outcomes(self):
        a=[dict(family="x",correct=[True,False]),dict(family="y",correct=[False])]
        b=[dict(family="x",correct=[False,True]),dict(family="y",correct=[True])]
        self.assertEqual(q.compare(a,b),dict(turns=3,before=1,after=2,gains=2,losses=1,before_cases=0,after_cases=1))
        with self.assertRaises(ValueError):q.compare(a,list(reversed(b)))
if __name__=="__main__":unittest.main()
