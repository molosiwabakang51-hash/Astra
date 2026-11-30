import os,pathlib,subprocess,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import acie_native_runtime_profile as p
import run_acie_private_model_only as runner
from acie_private_adaptive import adaptive_policy_ok,STRATEGY
class NativeRuntimeProfileTests(unittest.TestCase):
    def test_policy_and_frozen_digest(self):
        base=dict(system="system",max_new_tokens=96,temperature=0.,top_k=1,top_p=1.,min_p=0.,seed=1,enable_thinking=False,threads=4)
        record=dict(protocol="acie-native-runtime-profile-v1",binary_sha256="a"*64,repack=True,
            kernel="k",architecture="x86_64",cpus=[{"cpu":0,"flags":"sse"}],executables=[{"name":"llama-server","sha256":"a"*64}])
        spec=dict(repack=True,sha256=p.digest(record))
        self.assertTrue(runner.policy_ok(base,1024))
        self.assertTrue(runner.policy_ok(dict(base,native_profile=spec),1024))
        self.assertTrue(adaptive_policy_ok(dict(base,native_profile=spec,strategy=STRATEGY),1024))
        self.assertFalse(runner.policy_ok(dict(base,native_profile=dict(spec,repack=1)),1024))
        self.assertEqual(p.validate_record(record,spec,"a"*64),record)
        for altered in (dict(record,repack=False),dict(record,kernel="other"),dict(record,executables=[])):
            with self.assertRaises(ValueError):p.validate_record(altered,spec,"a"*64)
    def test_cpu_features_canonical_not_volatile(self):
        one="processor : 0\nmodel name : Test\nflags : z a\ncpu MHz : 123\n\nprocessor : 1\nflags : b a\n"
        two=one.replace("z a","a z").replace("123","456")
        self.assertEqual(p.cpu_identity(one,{0}),p.cpu_identity(two,{0}))
        self.assertNotEqual(p.cpu_identity(one,{0}),p.cpu_identity(one,{1}))
        with self.assertRaises(ValueError):p.cpu_identity(one,{2})
    def test_mapping_identity_and_dedup(self):
        from types import SimpleNamespace
        raw="001-002 r-xp 00000000 08:01 12 /x/libggml.so\n002-003 r-xp 00000001 08:01 12 /x/libggml.so\n003-004 r--p 00000000 08:01 13 /private/model.gguf\n004-005 r-xp 00000000 00:00 0 [vdso]"
        stat=lambda _:SimpleNamespace(st_dev=os.makedev(8,1),st_ino=12)
        self.assertEqual(p.executable_mappings(raw,stat,lambda _:"a"*64),[dict(name="libggml.so",sha256="a"*64)])
        for bad in (raw.replace("12 /x","15 /x"),raw.replace("/x/libggml.so","/x/libggml.so (deleted)"),raw+"\n005-006 rwxp 00000000 00:00 0"):
            with self.assertRaises(ValueError):p.executable_mappings(bad,stat,lambda _:"a"*64)
    @unittest.skipUnless(sys.platform.startswith("linux") and hasattr(os,"sched_getaffinity"),"Linux procfs needed")
    def test_actual_child_profile_and_no_secret(self):
        child=subprocess.Popen([sys.executable,"-c","import time; print('ready',flush=True); time.sleep(30)","--repack","PRIVATE_SENTINEL"],stdout=subprocess.PIPE,text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(),"ready")
            sha=p.sha(pathlib.Path(sys.executable))
            a=p.capture(child.pid,sha,True)
            self.assertEqual(a,p.capture(child.pid,sha,True))
            self.assertNotIn("PRIVATE_SENTINEL",repr(a))
            self.assertTrue(any(x["sha256"]==sha for x in a["executables"]))
            with self.assertRaises(ValueError):p.capture(child.pid,sha,False)
            with self.assertRaises(ValueError):p.capture(child.pid,"0"*64,True)
        finally:
            child.terminate();child.wait(timeout=5);child.stdout.close()
if __name__=="__main__":unittest.main()
