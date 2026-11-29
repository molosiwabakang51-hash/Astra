import hashlib,os,pathlib,sys,tempfile,time,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import acie_sampled_rss as q
class SampledRSSTests(unittest.TestCase):
    def fake(self,root,start=7,rss=20):
        p=root/"123";p.mkdir(exist_ok=True)
        # State (field 3), 18 fields (4..21), then starttime (22).
        (p/"stat").write_text("123 (server) name) S "+"0 "*18+str(start)+" 0\n")
        (p/"status").write_text(f"Name:\tserver\nVmRSS:\t{rss} kB\n")
        return p
    def test_samples_and_final_observation(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);p=self.fake(root)
            with q.Sampler(123,proc=root,interval_ms=10) as s:
                (p/"status.tmp").write_text("VmRSS: 45 kB\n")
                (p/"status.tmp").replace(p/"status")
            v=s.observation();self.assertEqual(v["status"],"sampled")
            self.assertEqual(v["observed_peak_rss_bytes"],45*1024)
            self.assertGreaterEqual(v["samples"],2)
    def test_pid_reuse_and_missing_data_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);self.fake(root)
            with q.Sampler(123,proc=root) as s:
                p=root/"123"
                (p/"stat.tmp").write_text("123 (server) S "+"0 "*18+"8 0\n")
                (p/"stat.tmp").replace(p/"stat")
            self.assertIsNone(s.observation()["observed_peak_rss_bytes"])
            self.assertEqual(s.observation()["status"],"unavailable")
        with tempfile.TemporaryDirectory() as d:
            with q.Sampler(123,proc=pathlib.Path(d)) as s:pass
            self.assertIsNone(s.observation()["observed_peak_rss_bytes"])
    @unittest.skipUnless(pathlib.Path("/proc/self/status").exists(),"Linux procfs required")
    def test_actual_process(self):
        with q.Sampler(os.getpid()) as s:
            data=bytearray(2*1024*1024);data[::4096]=b"x"*512
            time.sleep(.06)
        v=s.observation();self.assertEqual(v["status"],"sampled")
        self.assertGreater(v["observed_peak_rss_bytes"],0)
        self.assertGreaterEqual(v["samples"],2)
    def test_binding_and_no_text(self):
        obs={"status":"sampled","observed_peak_rss_bytes":1024}
        raw=b'{"secret":"private"}\n'
        r=q.bind_observation({"variant_id":"v"},raw,obs)
        self.assertEqual(r["line_sha256"],hashlib.sha256(raw).hexdigest())
        self.assertNotIn("secret",repr(r))
        with self.assertRaises(ValueError):q.bind_observation({"variant_id":"v"},raw[:-1],obs)
if __name__=="__main__":unittest.main()
