import pathlib
import sys
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_frozen_teacher as q

class FrozenTeacherTests(unittest.TestCase):
    def setUp(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        self.torch=torch
    def test_exact_kl_and_gradient(self):
        t=self.torch
        teacher=t.tensor([[2.,-1.,.4],[0.,1.,2.]],requires_grad=True)
        student=t.tensor([[0.,1.,-.4],[1.,0.,2.]],requires_grad=True)
        loss=q.forward_kl(student,teacher,2.)
        p=(teacher.detach()/2).softmax(-1)
        s=(student.detach()/2).softmax(-1)
        expected=(p*(p.log()-s.log())).sum(-1).mean()*4
        t.testing.assert_close(loss,expected)
        loss.backward()
        t.testing.assert_close(student.grad,(s-p)*2/2)
        self.assertIsNone(teacher.grad)
        self.assertAlmostEqual(q.forward_kl(teacher,teacher).item(),0.,places=6)
    def test_invalid_logits(self):
        t=self.torch
        for a,b,temp in [(t.zeros(1,2),t.zeros(2,2),2.),(t.zeros(1,2),t.zeros(1,2),0.),
            (t.tensor([[float("nan"),0.]]),t.zeros(1,2),2.),(t.zeros(1,2),t.zeros(1,2),True)]:
            with self.assertRaises(ValueError):q.forward_kl(a,b,temp)
    def test_projection_alignment_and_teacher_isolation(self):
        t=self.torch
        from types import SimpleNamespace
        class Model(t.nn.Module):
            def __init__(self):
                super().__init__()
                self.teacher=t.nn.Parameter(t.tensor([2.,1.,0.,-1.]))
                self.student=t.nn.Parameter(t.tensor([0.,1.,2.,-1.]))
                self.active_adapter="student"
                self.calls=[]
            def set_adapter(self,n):self.active_adapter=n
            def forward(self,input_ids,attention_mask,use_cache,logits_to_keep):
                self.calls.append((self.active_adapter,self.training,t.is_grad_enabled(),input_ids.tolist(),logits_to_keep))
                p=self.teacher if self.active_adapter==q.TEACHER else self.student
                offsets=t.arange(logits_to_keep).float()[None,:,None]*t.tensor([0.,.1,.2,.3])[None,None,:]
                return SimpleNamespace(logits=p[None,None,:]+offsets)
        m=Model()
        loss=q.teacher_loss(m,"student",[1,2,3,0],[1,2],[0,1])
        self.assertEqual(m.calls,[(q.TEACHER,False,False,[[1,2,3,0]],3),("student",True,True,[[1,2,3,0]],3)])
        self.assertEqual(m.active_adapter,"student")
        loss.backward()
        self.assertIsNone(m.teacher.grad)
        self.assertGreater(m.student.grad.abs().sum().item(),0.)
        z=q.suffix_logits(m,[1,2,3,0],[1,2],[0,1])
        self.assertEqual(tuple(z.shape),(2,4))
        with self.assertRaises(ValueError):q.teacher_loss(m,"student",[1,2],[1,2],[])
        self.assertEqual(m.active_adapter,"student")
        self.assertTrue(m.training)
if __name__=="__main__":unittest.main()
