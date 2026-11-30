import copy,math,pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import evaluate_acie_statistical_acceptance as q
from test_acie_strategic_v2 import fixture

class StatisticalAcceptanceTests(unittest.TestCase):
    def calculate(self,m,r):
        p=q.policy_for(m)
        return q.evaluate(r,m,q.v.manifest_digest(m),p,q.digest(p))
    def test_extreme_exact_and_monotonic(self):
        self.assertEqual(q.lower(0,200,.025),0)
        self.assertAlmostEqual(q.lower(1,200,.025),.025**(1/200),places=13)
        self.assertEqual(q.interval(0,200)[0],0)
        self.assertEqual(q.interval(1,200)[1],1)
        for p in (.1,.5,.8,.9):
            lo,hi=q.interval(p,200)
            self.assertLess(lo,p);self.assertGreater(hi,p)
            self.assertAlmostEqual(q.kl(p,lo),math.log(40)/200,places=12)
        self.assertGreater(q.lower(.9,400,.025),q.lower(.9,200,.025))
    def test_perfect_all_routes_but_only_ef_eligible(self):
        m,r=fixture();x=self.calculate(m,r)
        self.assertTrue(x["both_complete_routes_numeric"]["90"])
        self.assertFalse(x["routes"]["optimized"]["thresholds"]["80"]["conditional_statistical_gate_met"])
        self.assertFalse(x["independent_rating_certified"])
        self.assertFalse(x["release_ready"])
        self.assertEqual(x["paired"]["complete__android"]["families"],400)
    def test_point_estimate_not_acceptance(self):
        m,r=fixture()
        for run in r["runs"]:
            if run["route"]=="android":
                for i,c in enumerate(run["cases"]):
                    if i%5==0:c["credits"]=0
        x=self.calculate(m,r)
        self.assertEqual(x["routes"]["android"]["conservative_score"],80)
        self.assertFalse(x["both_complete_routes_numeric"]["80"])
        self.assertFalse(x["routes"]["android"]["thresholds"]["80"]["lower_bound_met"])
    def test_domain_floor_and_pairs(self):
        m,r=fixture()
        for run in r["runs"]:
            if run["route"]=="complete":
                for c in run["cases"]:
                    if c["dimension"]=="planning":c["credits"]=0
        x=self.calculate(m,r)
        self.assertEqual(x["routes"]["complete"]["conservative_score"],95)
        self.assertFalse(x["both_complete_routes_numeric"]["80"])
        self.assertEqual(x["routes"]["complete"]["thresholds"]["80"]["domain_failures"],["A:planning","B:planning"])
        p=x["paired"]["complete__android"]
        self.assertEqual(p["gains"],20);self.assertAlmostEqual(p["mean_change_pp"],5)
        self.assertLess(p["ci95_pp"][0],5);self.assertGreater(p["ci95_pp"][1],5)
    def test_policy_commitment_and_missing_attempts(self):
        m,r=fixture();p=q.policy_for(m);d=q.digest(p)
        bad=copy.deepcopy(p);bad["domain_floors_percent"]["80"]=0
        with self.assertRaises(ValueError):q.evaluate(r,m,q.v.manifest_digest(m),bad,d)
        with self.assertRaises(ValueError):q.evaluate(r,m,q.v.manifest_digest(m),bad,q.digest(bad))
        r["runs"][0]["cases"].pop()
        with self.assertRaises(ValueError):q.evaluate(r,m,q.v.manifest_digest(m),p,d)
if __name__=="__main__":unittest.main()
