import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_residual_strength as q
class ResidualStrengthTests(unittest.TestCase):
    def test_scale_isolation(self):
        old=dict(lora=[dict(id=0,scale=1.)],cache_prompt=False,seed=7,prompt=[1],repeat_penalty=1.)
        for scale in (0.,.5,1.):
            seen=[]
            q.scaled_request(lambda e,p:seen.append((e,p)),scale)("/completion",old)
            self.assertEqual(seen,[("/completion",dict(old,lora=[dict(id=0,scale=scale)]))])
            self.assertEqual(old["lora"],[dict(id=0,scale=1.)])
        for bad in (True,.25,2.,float("nan")):
            with self.assertRaises(ValueError):q.scaled_request(None,bad)
        with self.assertRaises(ValueError):q.scaled_request(None,.5)("/completion",dict(old,cache_prompt=True))
    def test_actual_selection_acknowledgment(self):
        path=pathlib.Path("residual.f32.gguf").resolve();seen=[]
        def request(e,p=None):
            seen.append((e,p))
            return [{"id":0,"path":str(path),"scale":.5}] if p is None else {"success":True}
        q.select(request,path,.5)
        self.assertEqual(seen[0][1],[dict(id=0,scale=.5)])
        with self.assertRaises(ValueError):q.select(request,path,1.)
        with self.assertRaises(ValueError):q.select(lambda *args:{"success":False},path,.5)
if __name__=="__main__":unittest.main()
