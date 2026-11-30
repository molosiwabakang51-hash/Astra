import hashlib,io,sys,tempfile,unittest,urllib.error
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import recover_kleidiai_archive as k
class KleidiRecoveryTests(unittest.TestCase):
    def test_upstream_contract_and_idempotency(self):
        s='set(KLEIDIAI_COMMIT_TAG "v1.32.0")\n'+k.ORIGINAL+'\nset(KLEIDIAI_RELEASE_ARCHIVE_MD5  "'+k.MD5+'")\nURL_HASH MD5=${KLEIDIAI_RELEASE_ARCHIVE_MD5}\n'
        result=k.checked_source(s)
        self.assertIn(k.LOCAL,result)
        self.assertEqual(k.checked_source(result),result)
        for bad in (s.replace("v1.32.0","v1.33.0"),s.replace(k.MD5,"0"*32),s+k.ORIGINAL):
            with self.assertRaises(ValueError):k.checked_source(bad)
    def test_transient_retry_and_validated_cache(self):
        payload=b"exact synthetic archive bytes"
        calls=[];delays=[]
        def open_url(req,timeout):
            calls.append(req.full_url)
            if len(calls)==1:raise urllib.error.URLError("simulated transient failure")
            return io.BytesIO(payload)
        with tempfile.TemporaryDirectory() as root,patch.object(k,"MD5",hashlib.md5(payload).hexdigest()):
            path=Path(root)/"archive"
            self.assertEqual(k.recover_archive(path,open_url,delays.append),hashlib.sha256(payload).hexdigest())
            self.assertEqual(calls,[k.URL,k.URL]);self.assertEqual(delays,[2])
            self.assertEqual(path.read_bytes(),payload)
            k.recover_archive(path,lambda *a,**kw:self.fail("valid cache must not fetch"))
            self.assertEqual(list(Path(root).iterdir()),[path])
    def test_bad_payload_not_promoted_or_retried(self):
        calls=[]
        def open_url(req,timeout):calls.append(1);return io.BytesIO(b"wrong")
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"archive"
            with self.assertRaises(ValueError):k.recover_archive(path,open_url,lambda _:None)
            self.assertEqual(calls,[1]);self.assertFalse(path.exists());self.assertEqual(list(Path(root).iterdir()),[])
    def test_three_failures_preserve_no_partial(self):
        calls=[];delays=[]
        def fail(*a,**kw):calls.append(1);raise urllib.error.URLError("offline")
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"archive"
            with self.assertRaises(RuntimeError):k.recover_archive(path,fail,delays.append)
            self.assertEqual(len(calls),3);self.assertEqual(delays,[2,4]);self.assertEqual(list(Path(root).iterdir()),[])
if __name__=="__main__":unittest.main()
