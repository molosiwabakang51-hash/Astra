import hashlib,pathlib,sys,tempfile,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_noisy_recovery_artifact as q

class RecoveryTests(unittest.TestCase):
    def test_bytes_pin_and_size(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"weights";p.write_bytes(b"abc")
            h=hashlib.sha256(b"abc").hexdigest()
            self.assertEqual(q.verified_bytes(p,h,3),b"abc")
            for pin,limit in (("0"*64,3),(h,2)):
                with self.assertRaises(ValueError):q.verified_bytes(p,pin,limit)
    def test_identity_only_trainer_replaced(self):
        name="clean_history";f,w=q.PINS[name]
        identity=dict(source_sha256={"train_qwen_noisy_history.py":"current","other":"unchanged"},seed=3)
        prior=dict(identity,source_sha256={"train_qwen_noisy_history.py":q.TRAINER_SHA,"other":"unchanged"})
        row=dict(identity=prior,steps=48,original_factors_preserved=True,
            trainable_parameters=229376,total_adapter_parameters=458752,
            adapter_file_sha256=f,final_parameter_sha256=w)
        self.assertEqual(q.verify_record(name,row,identity),row)
        for bad in (dict(identity,seed=4),dict(identity,source_sha256={"train_qwen_noisy_history.py":"current","other":"changed"})):
            with self.assertRaises(ValueError):q.verify_record(name,row,bad)
        with self.assertRaises(ValueError):q.verify_record(name,dict(row,steps=47),identity)
    def test_exact_archive_drift(self):
        a=[dict(id="k",reference_nll=1.0,correct=True,elapsed=1)]
        b=[dict(id="k",reference_nll=1.0,correct=True,elapsed=2)]
        self.assertTrue(q.compare_rows(a,b,keys=("id",),timing=("elapsed",))["exact"])
        d=q.compare_rows(a,[dict(b[0],reference_nll=1.00000001,correct=False)],keys=("id",),timing=("elapsed",))
        self.assertFalse(d["exact"]);self.assertEqual(d["differences"][0]["fields"],["correct","reference_nll"])
        with self.assertRaises(ValueError):q.compare_rows(a,[dict(b[0],id="other")],keys=("id",),timing=("elapsed",))
        with self.assertRaises(ValueError):q.compare_rows(a,[],keys=("id",),timing=("elapsed",))

if __name__=="__main__":unittest.main()
