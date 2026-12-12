"""Offline workflow tests. No account, repository, network or product access."""
import copy
import json
import unittest
import xod_flow as f

def doc(n,block):
    return f'<!-- XOD_LIVE_START -->CHECKPOINT_SECTION={n}\n{block}\n<!-- XOD_LIVE_END -->\n## {n}. checkpoint\n'

def snapshot(n,d):
    return f.parse(doc(n,f.BEGIN+json.dumps(d)+f.END))

class Flow(unittest.TestCase):
    def setUp(self):
        self.d={'main':'integrate one slice','reason':'shared result','flat':2,
                'route':'CLOSE','split':'POOL','cards':[
            ['E-1161/r1','MAIN-E','OFFER','-','§1161','audit','unknown'],
            ['G-1161/r1','MAIN-G','OFFER','-','§1161','portable','unknown'],
            ['ONE/r1','POOL','READY','-','S','case A','-'],
            ['TWO/r1','POOL','READY','-','S','case B','-']]}
        self.base=snapshot(1,self.d)
        self.cmd=f.invites(self.d)
        self.out='ТВОИ ДЕЙСТВИЯ\n'+'\n\n'.join(self.cmd)

    def test_old_omission(self):
        self.assertEqual(len(self.cmd),4)
        for s in ['ТВОИ ДЕЙСТВИЯ',self.out.replace(self.cmd[0],''),self.out+self.cmd[0],
                  self.out.replace('/r1','/r2'),self.out.replace('audit','other'),
                  self.out.replace(self.cmd[2],'АТР XOD MAIN · next')]:
            self.assertRaises(ValueError,f.answer,self.d,s)
        f.answer(self.d,self.out+'\nАТР XOD MAIN · next')

    def test_no_claim_on_publication(self):
        self.assertIsNone(f.candidate(self.d,'OTHER'))
        self.assertEqual(f.candidate(self.d,'POOL')[0],'ONE/r1')
        self.assertRaises(ValueError,f.preview,self.base,'POOL','p','-')
        self.assertRaises(ValueError,f.preview,self.base,'POOL','p','hash','G-1161/r1')

    def test_concurrent_claims(self):
        # Two readers of the same revision. CAS outside this tool must choose one.
        a=f.parse(doc(2,f.preview(self.base,'POOL','a','pin A')))
        b=f.parse(doc(2,f.preview(self.base,'POOL','b','pin B')))
        self.assertRaises(ValueError,f.validate_change,a,b,'b')
        self.assertRaises(ValueError,f.validate_change,a,(3,b[1]),'b')
        self.assertRaises(ValueError,f.preview,a,'POOL','a','pin B')
        self.assertRaises(ValueError,f.preview,a,'POOL','b','pin B','ONE/r1')
        c=f.parse(doc(3,f.preview(a,'POOL','b','pin B')))
        self.assertIsNone(f.candidate(c[1],'POOL'))
        self.assertEqual(len(f.invites(c[1])),2)

    def test_carry_and_history(self):
        self.assertRaises(ValueError,f.parse,doc(5,''))
        for i in range(4):
            d=copy.deepcopy(self.d)
            del d['cards'][i]
            self.assertRaises(ValueError,f.validate_change,self.base,(2,d),'MAIN')
        d=copy.deepcopy(self.d)
        d['cards'][0][4]='other'
        self.assertRaises(ValueError,f.validate_change,self.base,snapshot(2,d),'MAIN')
        d['cards'][0][0]='TWO/r1'
        self.assertRaises(ValueError,snapshot,2,d)

    def test_return_then_pull(self):
        a=f.parse(doc(2,f.preview(self.base,'POOL','a','pin')))
        d=copy.deepcopy(a[1])
        d['cards'][2][2]='RETURN'
        d['cards'][2][6]='packet+pin'
        b=snapshot(3,d)
        self.assertRaises(ValueError,f.validate_change,a,b,'b')
        f.validate_change(a,b,'a')
        self.assertEqual(f.candidate(d,'POOL')[0],'TWO/r1')
        c=f.parse(doc(4,f.preview(b,'POOL','a','new pin')))
        d=copy.deepcopy(c[1])
        d['cards'][2][2]='DONE'
        d['cards'][2][6]='independently verified'
        self.assertRaises(ValueError,f.validate_change,c,snapshot(5,d),'a')
        f.validate_change(c,snapshot(5,d),'MAIN')

    def test_resume_requires_release(self):
        a=f.parse(doc(2,f.preview(self.base,'MAIN-E','e','pin')))
        self.assertNotIn(self.cmd[0],f.invites(a[1]))
        self.assertRaises(ValueError,f.preview,a,'MAIN-E','second','pin')
        d=copy.deepcopy(a[1])
        d['cards'][0][2]='HANDOFF'
        d['cards'][0][6]='packet with remaining scope'
        b=snapshot(3,d)
        f.validate_change(a,b,'e')
        d=copy.deepcopy(d)
        d['cards'][0][2:4]=['OFFER','-']
        self.assertRaises(ValueError,f.validate_change,b,snapshot(4,d),'MAIN')
        d['cards'][0][6]='REOPEN=verified release and artifact'
        f.validate_change(b,snapshot(4,d),'MAIN')

    def test_flat_or_unintegrated(self):
        d=copy.deepcopy(self.d)
        d['route']='BUILD'
        self.assertRaises(ValueError,snapshot,2,d)
        d['flat']=0
        self.assertRaises(ValueError,f.validate_change,self.base,snapshot(2,d),'MAIN')
        d['reason']='ACCEPT=case A with evidence'
        f.validate_change(self.base,snapshot(2,d),'MAIN')
        d['cards'][0][2]='RETURN'
        self.assertRaises(ValueError,snapshot,2,d)
        d['route']='STOP'
        self.assertRaises(ValueError,snapshot,2,d)

    def test_worker_cannot_accept_or_spawn(self):
        d=copy.deepcopy(self.d)
        d['cards'].append(['THREE/r1','POOL','READY','-','S','case C','-'])
        self.assertRaises(ValueError,f.validate_change,self.base,snapshot(2,d),'a')
        d=copy.deepcopy(self.d)
        d['cards'][2][2]='DONE'
        d['cards'][2][6]='self-approved'
        self.assertRaises(ValueError,f.validate_change,self.base,snapshot(2,d),'MAIN')

if __name__=='__main__':
    unittest.main()
