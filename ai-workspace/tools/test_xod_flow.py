"""Offline coordination regressions. Synthetic messages. No product or network."""
import copy
import json
import unittest
import xod_flow as f

def doc(n,d):
    return ('<!-- XOD_LIVE_START -->CHECKPOINT_SECTION='+str(n)+'\n'+f.BEGIN+
            json.dumps(d,ensure_ascii=False)+f.END+'\n<!-- XOD_LIVE_END -->\n## '+str(n)+'. ok\n')

def snap(n,d):
    return f.parse(doc(n,d))

def frame(n=1):
    d={'main':'сверить точный вход стенда','reason':'§1 новая ветка открыла отдельную проверку',
       'flat':2,'route':'CLOSE','split':'POOL','cards':[
            ['E-1161/r1','MAIN-E','OFFER','-','§1161','audit E route','§1161 unknown'],
            ['G-1161/r1','MAIN-G','OFFER','-','§1161','portable G route','§1161 unknown'],
            ['ONE/r1','POOL','READY','-','§1 pin','case A','§1 open'],
            ['TWO/r1','POOL','READY','-','§1 pin','case B','§1 open']],
       'gate':{'at':n,'mode':'DO','axes':{'@':'CX','E-1161/r1':'ET','G-1161/r1':'GV',
          'ONE/r1':'AI','TWO/r1':'BN'},'blocks':[['DF','MAIN','§3 not admitted','new driver input']],
          'thin':[],'rescue':'§1 exact fixture, observer only'}}
    return d

def stamp(d,n):
    d['gate']['at']=n
    d['reason']='§'+str(n)+' выделена точная контрольная точка'
    d['gate']['thin']=proof() if f.free(d)<2 else []
    return d

def proof():
    return ['нет физического снимка результата','проверка модели уже принята',
            'следующий замер зависит от выхода','новый подтверждённый вход']

def narrow():
    d=stamp(frame(),2)
    d['cards']=[]
    d['split']='SERIAL'
    d['gate'].update(axes={'@':'CX'},blocks=[
        ['ABI','A','§12 root not available','published root'],
        ['DET','D','§15 fixture is missing','published fixture'],
        ['FGV','F','§21 no guest access','new provider route'],
        ['N','MAIN','§22 waiting for the last gate','published verdict']],thin=proof(),rescue='-')
    return d

def change(old,actor,edit):
    i,d=old
    a=copy.deepcopy(d)
    if actor in f.MANAGERS: stamp(a,i+1)
    edit(a)
    new=snap(i+1,a)
    f.validate_change(old,new,actor)
    return new

def claim(old,actor='p',lane='POOL',key=None):
    n,d=old
    raw=f.preview(old,lane,actor,'pins from §1 verified',key)
    return f.parse('<!-- XOD_LIVE_START -->CHECKPOINT_SECTION='+str(n+1)+'\n'+raw+
                   '\n<!-- XOD_LIVE_END -->\n## '+str(n+1)+'. new')

def finish(a,idx=2,phase='RETURN',ev='§3 result exact SHA'):
    a['cards'][idx][2]=phase
    a['cards'][idx][6]=ev
    if phase in {'HANDOFF','RETURN'} and a['route']=='BUILD': a['route']='CLOSE'
    if not any(r[2] in f.PENDING for r in a['cards']): a['split']='SERIAL'

class Flow(unittest.TestCase):
    def setUp(self):
        self.d=frame()
        self.base=snap(1,self.d)
        self.cmd=f.invites(self.d)
        self.out='ТВОИ ДЕЙСТВИЯ\n'+'\n\n'.join(self.cmd)
    def bad(self,fun,*args):
        self.assertRaises(ValueError,fun,*args)

    def test_output_exact_count_ids_and_one_copy(self):
        self.assertEqual(len(self.cmd),3)
        self.assertEqual(self.out.count(f.POOL_CMD),1)
        for s in ['ТВОИ ДЕЙСТВИЯ',self.out.replace(self.cmd[0],''),self.out+self.cmd[0],
                  self.out.replace('/r1','/r2'),self.out.replace('audit','other'),self.out.replace('×2','×1'),
                  self.out.replace('ONE/r1, ',''),self.out.replace(self.cmd[1],'АТР XOD MAIN · next')]:
            self.bad(f.answer,self.d,s)
        f.answer(self.d,self.out+'\nАТР XOD MAIN · next')

    def test_claim_is_only_proposal(self):
        self.assertIsNone(f.candidate(self.d,'OTHER'))
        self.assertEqual(f.candidate(self.d,'POOL')[0],'ONE/r1')
        self.bad(f.preview,self.base,'POOL','p','-')
        self.bad(f.preview,self.base,'POOL','p','hash','G-1161/r1')
        self.bad(f.preview,self.base,'POOL','MAIN','hash confirmed')
        self.assertEqual(f.free(self.d),2)

    def test_concurrent_claims_rebase_and_instance_limit(self):
        a=claim(self.base,'a')
        b=claim(self.base,'b')
        self.bad(f.validate_change,a,b,'b')
        self.bad(f.validate_change,a,(3,b[1]),'b')
        self.bad(claim,a,'a')
        self.bad(claim,a,'b','POOL','ONE/r1')
        self.bad(claim,a,'a','MAIN-E')
        c=claim(a,'b')
        self.assertIsNone(f.candidate(c[1],'POOL'))
        self.assertEqual(len(f.invites(c[1])),2)
        self.assertIn('ПОПОЛНИТЬ',f.advice(c[1]))
        self.bad(f.answer,c[1],'ТВОИ ДЕЙСТВИЯ\n'+'\n\n'.join(f.invites(c[1])))

    def test_carry_history_frozen_scope(self):
        self.bad(f.parse,doc(5,{}))
        for i in range(4):
            def remove(a):
                k=a['cards'].pop(i)[0]
                a['gate']['axes'].pop(k)
            self.bad(change,self.base,'MAIN',remove)
        self.bad(change,self.base,'MAIN',lambda a:a['cards'][0].__setitem__(4,'§8 other'))
        self.bad(change,self.base,'MAIN',lambda a:a['cards'][0].__setitem__(0,'TWO/r1'))
        self.bad(change,self.base,'p',lambda a:a['gate'].update(mode='WAIT'))
        self.bad(change,self.base,'p',lambda a:a['gate']['axes'].update({'ONE/r1':'VI'}))
        self.bad(change,self.base,'MAIN',lambda a:a['cards'][2].__setitem__(5,'case B'))

    def test_return_and_claim_same_checkpoint(self):
        b=claim(self.base)
        def edit(d):
            finish(d)
            d['cards'][3][2:4]=['RUN','p']
            d['cards'][3][6]='§2 second input'
        c=change(b,'p',edit)
        self.bad(change,b,'b',edit)
        self.assertIn('СВЕСТИ',f.advice(c[1]))
        self.bad(change,c,'MAIN',lambda d:None)
        def accept(d):
            finish(d,2,'DONE','ACCEPT=ONE/r1 §3 proof verified')
            d['gate']['axes'].pop('ONE/r1')
            d['gate']['blocks'].append(['AI','A','§3 verified control','changed A input'])
        self.bad(change,c,'p',accept)
        change(c,'MAIN',accept)

    def test_handoff_only_with_owner_and_pin(self):
        b=claim(self.base,'e','MAIN-E')
        self.assertNotIn(self.cmd[0],f.invites(b[1]))
        self.bad(claim,b,'other','MAIN-E')
        self.bad(change,b,'MAIN',lambda a:finish(a,0,'HANDOFF'))
        self.bad(change,b,'e',lambda a:finish(a,0,'HANDOFF'))
        c=change(b,'e',lambda a:finish(a,0,'HANDOFF','PIN=§2 packet|LEFT=read result|FREE=scope released'))
        def reopen(a,ev):
            a['cards'][0][2:4]=['OFFER','-']
            a['cards'][0][6]=ev
        self.bad(change,c,'MAIN',lambda a:reopen(a,'vague proof'))
        change(c,'MAIN',lambda a:reopen(a,'REOPEN=verified release and artifact'))

    def test_worker_can_return_during_build(self):
        self.bad(change,self.base,'MAIN',lambda d:d.update(route='BUILD'))
        self.bad(change,self.base,'MAIN',lambda d:d.update(route='BUILD',flat=0))
        def accept(d): d.update(route='BUILD',flat=0,reason='§2 ACCEPT=case A verified delta')
        b=change(self.base,'MAIN',accept)
        c=claim(b)
        r=change(c,'p',finish)
        self.assertEqual(r[1]['route'],'CLOSE')
        self.bad(change,r,'MAIN',lambda d:d.update(route='BUILD'))
        self.bad(change,r,'MAIN',lambda d:d.update(route='STOP'))

    def test_worker_cannot_claim_as_main_or_block_all(self):
        self.bad(change,self.base,'a',lambda d:finish(d,2,'HOLD','WHY=no local data|OWNER=MAIN-C|ON=alternate access'))
        self.bad(change,self.base,'a',lambda d:d['cards'].append(['THREE/r1','POOL','READY','-','§1','case C','§1 open']))
        self.bad(change,self.base,'MAIN',lambda d:finish(d,2,'DONE','self-approved'))
        self.bad(change,self.base,'MAIN',lambda d:finish(d,2,'HOLD','temporary unknown'))

    def test_historical_empty_pool_or_rename_to_serial(self):
        a=narrow()
        legacy={k:v for k,v in a.items() if k!='gate'}
        legacy['reason']='No other active cards'
        legacy['split']='POOL'
        self.bad(f.parse,doc(1,legacy),True)
        legacy['split']='SERIAL'
        old=f.parse(doc(1,legacy),True)
        self.bad(f.parse,doc(1,legacy))
        self.bad(f.validate_change,old,snap(2,a),'MAIN')
        f.validate_change(old,snap(2,a),'ASTRA')
        a['gate']['thin']=[]
        self.bad(f.validate_change,old,snap(2,a),'ASTRA')
        self.bad(change,self.base,'MAIN',lambda d:d.update(split='SERIAL'))

    def test_lone_offer_or_one_ready_requires_refill(self):
        b=claim(self.base)
        self.bad(change,b,'MAIN',lambda a:a['gate'].update(thin=[]))
        c=change(b,'MAIN',lambda a:None)
        self.bad(change,c,'MAIN',lambda a:None)
        self.bad(change,c,'MAIN',lambda a:a['gate'].update(thin=['нет задач']*4))
        self.bad(change,c,'MAIN',lambda a:a['gate'].update(at=3))

    def test_all_axes_and_main_do_work(self):
        self.bad(change,self.base,'MAIN',lambda a:a['gate'].update(blocks=[]))
        self.bad(change,self.base,'MAIN',lambda a:a['gate']['axes'].update({'@':'CXV'}))
        self.bad(change,self.base,'MAIN',lambda a:a.update(main='WAIT for worker'))
        self.bad(change,self.base,'MAIN',lambda a:a['gate']['blocks'].append(['ABCDEFG','MAIN','§1 blocked','updated state']))
        self.bad(change,self.base,'MAIN',lambda a:a['gate']['blocks'].append(['A','-','§1 blocked','updated state']))
        self.bad(change,self.base,'MAIN',lambda a:a['gate'].update(mode='WAIT'))

    def test_true_wait_vs_blanket_stop(self):
        d=narrow()
        d['route']='STOP'
        d['gate']['mode']='WAIT'
        del d['gate']['axes']['@']
        d['gate']['blocks'].append(['CX','MAIN','§2 service absent','service status changes'])
        self.bad(snap,2,d)
        d['reason']='§2 WAIT=provider explicit scheduled delivery'
        f.audit(2,snap(2,d)[1],True)
        d['gate']['mode']='END'
        self.bad(snap,2,d)

    def test_transferable_small_slice(self):
        self.assertEqual(f.compact(json.dumps(self.base)),self.base)
        self.bad(f.compact,'[0,{}]')
        self.bad(f.parse,doc(1,self.d).replace('"flat": 2','"flat": 2, "flat": 0'))
        self.bad(f.parse,doc(1,self.d).replace('## 1.','## 3.'))
        self.bad(f.parse,doc(1,self.d)+doc(1,self.d))

    def test_partial_needs_addressed_residual(self):
        c=change(claim(self.base),'p',finish)
        def edit(a,next_key):
            finish(a,2,'DONE','PARTIAL=ONE/r1 §3 verified bit NEXT='+next_key)
            a['gate']['axes'].pop('ONE/r1')
            a['gate']['blocks'].append(['AI','MAIN','§3 verified subcase','changed A input'])
        self.bad(change,c,'MAIN',lambda a:edit(a,'UNKNOWN/r1'))
        change(c,'MAIN',lambda a:edit(a,'TWO/r1'))

    def test_delegated_readonly_check_when_empty(self):
        args=['x','CHECK-PENDING/r1','negative case on frozen fixture',
              'PIN=§1 SHA-1|GAP=missing branch|NEG=swap two inputs|USE=reject prior frame']
        self.bad(f.recovery,self.base,*args)
        a=claim(claim(self.base),'p2')
        raw=f.recovery(a,*args)
        self.assertIn('CHECK-PENDING/r1',raw)
        self.bad(f.recovery,a,*args,'X')
        self.bad(f.recovery,a,'p',*args[1:])
        self.bad(f.recovery,a,*args[:3],'no evidence')
        a[1]['gate']['rescue']='-'
        self.bad(f.recovery,a,*args)


    def test_new_actor_cannot_bypass_low_water(self):
        b=claim(self.base,'a')
        c=claim(b,'b')
        d=change(c,'MAIN',lambda t:t['gate'].update(thin=proof()))
        self.bad(change,d,'MAIN',lambda t:t['gate'].update(thin=['§81 '+s for s in proof()]))
        self.bad(change,d,'MAIN',lambda t:t['gate'].update(thin=[]))
        self.bad(change,d,'MAIN',lambda t:t.update(split='SERIAL'))

    def test_last_worker_block_keeps_receipt(self):
        b=claim(self.base)
        d=b[1]
        d['cards']=d['cards'][2:3]
        d['gate']['axes']={'@':'CX','ONE/r1':'AI'}
        d['gate']['blocks']+=[['ET','MAIN','§1 missing source','new E bytes'],
            ['GV','MAIN','§2 suspended','new G support'],['BN','MAIN','§3 pending','new B grant']]
        c=change(b,'p',lambda t:finish(t,0,'HOLD','WHY=missing file|OWNER=MAIN-C|ON=fresh bytes'))
        self.assertEqual(c[1]['split'],'SERIAL')
        self.assertEqual(c[1]['cards'][0][2],'HOLD')
        self.bad(change,c,'MAIN',lambda t:None)
        change(c,'MAIN',lambda t:t['gate'].update(rescue='-'))

    def test_main_pickup_receipt_without_retrigger(self):
        b=claim(self.base)
        def done(t,s):
            finish(t,2,'DONE',s)
            del t['gate']['axes']['ONE/r1']
            t['gate']['blocks'].append(['AI','MAIN','§4 accepted proof','on new A input'])
        self.bad(change,b,'MAIN',lambda t:done(t,'ACCEPT=ONE/r1 direct claim'))
        change(b,'MAIN',lambda t:done(t,'ACCEPT=ONE/r1 verified |RECEIPT=external bounded return|CHECK=exact negative test'))

    def test_no_false_progress_or_reset(self):
        self.d['flat']=0
        b=snap(1,self.d)
        self.bad(change,b,'MAIN',lambda a:None)
        change(b,'MAIN',lambda a:a.update(flat=1))
        change(b,'MAIN',lambda a:a.update(reason='§2 EVENT=receipt preserved'))
        self.bad(change,b,'MAIN',lambda a:a.update(flat=3))
        b[1]['flat']=2
        self.bad(change,b,'MAIN',lambda a:a.update(flat=0))

    def test_stalled_worker_not_reassigned(self):
        b=claim(self.base)
        self.bad(change,b,'MAIN',lambda a:finish(a,2,'CANCEL','CANCEL=worker missing|PROOF=elapsed clock'))
        self.bad(change,b,'MAIN',lambda a:finish(a,2,'HOLD','WHY=worker missing|OWNER=MAIN-C|ON=fresh bytes'))
        self.bad(change,b,'second',lambda a:a['cards'][2].__setitem__(3,'second'))
        self.bad(change,b,'p',lambda a:a['cards'][1].__setitem__(6,'arbitrary other evidence'))

    def test_valid_single_operation_not_blocked(self):
        d=narrow()
        f.audit(2,snap(2,d)[1],True)
        f.answer(d,'ТВОИ ДЕЙСТВИЯ\nАТР XOD MAIN · проверенный шаг')
        self.bad(change,(2,d),'MAIN',lambda a:None)

    def test_long_queue_no_lane_cap(self):
        d=frame()
        for i in range(100):
            k='SLICE-'+str(i)+'/r1'
            d['cards'].append([k,'POOL','READY','-','§1 fixture','oracle '+str(i),'§1 open'])
            d['gate']['axes'][k]='CV'
        b=snap(1,d)
        self.assertEqual(f.free(d),102)
        self.assertEqual(len(f.invites(d)),3)
        for i in range(15):
            b=claim(b,'instance'+str(i))
        self.assertEqual(len(f.project(b[1])['RUN']),15)
        self.assertEqual(f.free(b[1]),87)

    def test_rolling_join_multiple_returns(self):
        b=claim(claim(self.base),'second')
        c=change(b,'p',finish)
        c=change(c,'second',lambda a:finish(a,3))
        def roll(d):
            finish(d,2,'DONE','ACCEPT=ONE/r1 §5 verified source')
            del d['gate']['axes']['ONE/r1']
            d['gate']['blocks'].append(['AI','A','§5 verified control','different root'])
            d['reason']='§6 ACCEPT=ONE/r1 JOIN=TWO/r1 second result open'
        a=change(c,'MAIN',roll)
        self.assertEqual(f.pending(a[1]),{'TWO/r1'})
        f.answer(a[1],'ТВОИ ДЕЙСТВИЯ\n'+'\n\n'.join(f.invites(a[1])))
        self.bad(change,a,'MAIN',lambda d:d.update(reason='§7 JOIN=TWO/r1 next unverified'))
        self.bad(change,a,'MAIN',lambda d:d.update(reason='§7 JOIN=ONE/r1 fake residual'))
        def receipt(d):
            d['reason']='§7 EVENT=RECEIPT-123 JOIN=TWO/r1 measured job exit'
            d['gate']['thin'][0]='job complete, next requires artifact'
        b=change(a,'MAIN',receipt)
        self.bad(change,b,'MAIN',lambda d:d.update(reason='§8 EVENT=RECEIPT-123 JOIN=TWO/r1 repeated receipt'))

    def test_policy_update_does_not_accept_for_main(self):
        a=change(claim(self.base),'p',finish)
        updates=lambda d:d.update(reason='§4 EVENT=POLICY JOIN=ONE/r1 new check')
        self.bad(change,a,'MAIN',updates)
        b=change(a,'ASTRA',updates)
        self.assertEqual(b[1]['cards'],a[1]['cards'])

    def test_review_requires_scoped_permission_distinct_author_and_unique_target(self):
        b=claim(claim(self.base),'second')
        b=change(b,'p',finish)
        ev='PIN=§4 verified bytes|GAP=other control|NEG=wrong pair|USE=review decision'
        args=['x','CHECK-ONE/r1','different test under the same mandate',ev,'V']
        self.bad(f.recovery,b,*args)
        b[1]['gate']['rescue']='§4 VERIFY other report only'
        self.bad(f.recovery,b,'p',*args[1:])
        self.bad(f.recovery,b,'x','CHECK-OTHER/r1',*args[2:])
        self.bad(f.recovery,b,*args[:-1])
        raw=f.recovery(b,*args)
        c=f.parse('<!-- XOD_LIVE_START -->CHECKPOINT_SECTION=5\n'+raw+'\n<!-- XOD_LIVE_END -->\n## 5. new')
        self.bad(f.recovery,c,'another',*args[1:])
        self.assertEqual(b[1]['cards'],c[1]['cards'][:-1])

if __name__=='__main__':
    unittest.main()
