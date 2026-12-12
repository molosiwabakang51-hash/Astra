import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import evaluate_qwen_native_repack_replay as q
class NativeRepackTests(unittest.TestCase):
    def test_backend_evidence(self):
        self.assertEqual(q.backend_warnings("cannot use buft 'AMX', fallback to CPU\ncannot use buft 'CPU_REPACK', fallback to CPU\ncannot use buft 'AMX', fallback to CPU"),["AMX","CPU_REPACK"])
        self.assertEqual(q.backend_warnings("CPU_REPACK compiled"),[])
    def test_exact_versus_correctness(self):
        a=dict(ident="a",domain="math",expected="4",prompt_sha256="x",output_sha256="one",correct=True,complete=True,tokens=3,elapsed_ms=9)
        b=dict(a,elapsed_ms=14)
        self.assertEqual(q.compare([a],[b])["exact"],1)
        b.update(output_sha256="two",correct=False)
        c=q.compare([a],[b])
        self.assertEqual((c["exact"],c["changed_output"],c["losses"],c["gains"]),(0,1,1,0))
        with self.assertRaises(ValueError):q.compare([a],[dict(b,prompt_sha256="y")])
    def test_counterbalanced_order(self):
        self.assertEqual([v for _,v in q.ARMS],[True,False,False,True])
        self.assertEqual(len({n for n,_ in q.ARMS}),4)
if __name__=="__main__":unittest.main()
