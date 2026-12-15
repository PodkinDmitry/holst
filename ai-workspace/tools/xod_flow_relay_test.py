"""FLOW-2 offline regressions. Python 3.9+, stdlib only.
Pass optional read-only journal snapshots, e.g. the sequence §§2105–2110.
No product inputs, API calls, activations, writes or claims.
"""
from pathlib import Path
import io, json, sys, unittest
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from unittest.mock import patch

import xod_flow as f

def checked(n,d):
    return f.compact(json.dumps([n,d]))

def original(n=None):
    if n is None:
        n=f.RELAY_FROM-2
    return checked(n,dict(main='свести текущий пакет',reason=f'§{n} вход проверен',flat=0,
       route='BUILD',split='POOL',cards=[
           ['ONE/r1','POOL','READY','-','§2110 A','первый модуль','§2110 OPEN'],
           ['TWO/r1','POOL','READY','-','§2110 B','второй модуль','§2110 OPEN']],
       gate=dict(at=n,mode='DO',axes={'@':'CX','ONE/r1':'EX','TWO/r1':'EX'},blocks=[
           ['ABI','A','§2104 нет исходной поставки','подлинный файл'],
           ['DET','D','§2104 нет доступного протокола','событие входа'],
           ['FGV','F','§2104 нет независимой проверки','оригинал результата'],
           ['N','MAIN','§2104 адрес неизвестен','место назначено']],
           thin=[],rescue='§2110 VERIFY exact open return')))
def propose(old,actor='w1',key=None,returned=None,result=None):
    raw=f.preview(old,'POOL' if key else None,actor,
                  f'§{old[0]} exact input read' if key else None,key,returned,result)
    d=json.loads(raw.split(f.BEGIN)[1].split(f.END)[0])
    new=checked(old[0]+1,d)
    f.validate_change(old,new,actor)
    return new
def stamp(old,edit=None):
    n,d=old[0]+1,deepcopy(old[1]);g=d['gate']
    g.update(at=n,thin=['IN=нет проверенного ввода','EDIT=внешний контроль не подключён',
                         'SAVE=назначение хранилища неизвестно','BUILD=нет адреса среды'])
    d['reason']=f'§{n} EVENT=RECEIPT-{n} сведение исходных модулей'
    if edit: edit(d,n)
    return checked(n,f.shape(d,'MAIN'))

def journal(pair):
    n,d=pair
    return (f'<!-- XOD_LIVE_START -->CHECKPOINT_SECTION={n}\n'+f.BEGIN+
            json.dumps(d,ensure_ascii=False,separators=(',',':'))+f.END+
            f'\n<!-- XOD_LIVE_END -->\n## {n}. offline\n')

def run_cli(files,*args):
    # Exercise the real argument parser and both output streams in memory.
    buf=io.BytesIO()
    out=io.TextIOWrapper(buf,encoding='utf-8',write_through=True)
    err=io.StringIO()
    with patch.object(sys,'argv',['xod_flow.py','before',*args]), \
         patch.object(Path,'read_bytes',lambda p:files[str(p)].encode()), \
         patch.object(Path,'read_text',lambda p,**kw:files[str(p)]), \
         redirect_stdout(out),redirect_stderr(err):
        try:
            f.cli()
        except ValueError as exc:
            if buf.getvalue():
                raise AssertionError('Invalid proposal leaked to stdout') from exc
            raise
    return buf.getvalue().decode(),err.getvalue()

class StopGate(unittest.TestCase):
    def setUp(self):
        n,d=original(2315)
        d.update(cards=[],route='STOP',split='SERIAL',reason='§2315 WAIT=resource',main='Ресурс до §2315 не подтверждён')
        d['gate'].update(mode='WAIT',axes={},rescue='§2187 exact source VERIFY only',
          thin=['IN=нет нового входа','EDIT=ожидается решение о ресурсе','SAVE=нет реальной проверки','BUILD=нет подписанной поставки'])
        d['gate']['blocks'].append(['CX','MAIN','§2315 реальный ресурс не доступен','подтверждение доступа к ресурсу'])
        self.pair=(2316,d)

    def test_read_stale_rescue_strict_proposal(self):
        n,d=self.pair
        for small in (False,True):
            base=json.dumps(self.pair) if small else journal(self.pair)
            with self.assertRaisesRegex(ValueError,'NO_EXPANSION'):
                (f.compact if small else f.parse)(base)
            got=f.read_base(base,small)
            expected=deepcopy(d)
            expected['gate']['rescue']='-'
            self.assertEqual(got,(n,expected))
            self.assertFalse(f.invites(got[1]))
            self.assertIn('появились записи',f.advice(got[1],n))
            self.assertNotIn('появились записи',f.advice(got[1],2315))

    def test_manager_only_preparation(self):
        n,d=self.pair
        self.assertNotEqual(f.shape(deepcopy(d),'peer')['gate']['rescue'],'-')
        self.assertEqual(f.shape(deepcopy(d),'MAIN')['gate']['rescue'],'-')
        self.assertEqual(f.shape(deepcopy(d),'ASTRA')['gate']['rescue'],'-')
        a,b=original(2314)
        new=deepcopy(d)
        new['gate']['at']=2315
        # No claim should be dropped just to make a WAIT valid.
        with self.assertRaises(ValueError):f.prepare((a,b),journal((2315,new)),'MAIN')

    def test_refuse_ambiguous_wait(self):
        for val in ('§2315 same event','§2317 future','broken','§0 bad input'):
            n,d=deepcopy(self.pair)
            d['gate']['rescue']=val
            with self.assertRaises(ValueError):f.read_base(journal((n,d)))
        n,d=deepcopy(self.pair)
        d['route']='CLOSE'
        with self.assertRaisesRegex(ValueError,'ROUTE_ACTION'):f.read_base(journal((n,d)))
        for kind in ('RETURN','HANDOFF','READY','OFFER'):
            n,d=deepcopy(self.pair)
            d['cards'].append(['KEY/r1','POOL',kind,'agent','§2315 actual','actual work','§2316 evidence'])
            self.assertFalse(f.retire_rescue(d))
        n,d=deepcopy(self.pair)
        d['gate']['blocks'].pop()
        with self.assertRaisesRegex(ValueError,'UNCOVERED'):f.read_base(journal((n,d)))
        self.assertFalse(f.retire_rescue(original()[1]))

class Flow(unittest.TestCase):
    def test_fence_recovery(self):
        pair=original()
        good=journal(pair)
        broken=good.replace(f.END,f.END[1:])
        with self.assertRaises(ValueError): f.parse(broken)
        self.assertEqual(f.normalize_fence(good),good)
        self.assertEqual(f.normalize_fence(broken),good)
        self.assertEqual(f.normalize_fence(broken+broken),broken+broken)
        bad=broken.replace(f.BEGIN,f.BEGIN+'{')
        with self.assertRaises(ValueError): f.parse(f.normalize_fence(bad))
        self.assertIn('MAIN сам пополняет',f.advice(pair[1]))

    def setUp(self):
        self.base=original()
        self.first=propose(self.base,key='ONE/r1')
    def test_atomic_return_and_pick(self):
        a=propose(self.first,key='TWO/r1',returned='ONE/r1',result='§2112 verified stock return')
        self.assertEqual([r[2] for r in a[1]['cards']],['RETURN','RUN'])
        self.assertEqual(a[1]['route'],'CLOSE')
        self.assertEqual(f.reserve(a[1]),2)
        self.assertEqual(a[1]['gate'],self.base[1]['gate'])
        self.assertEqual(f.free(self.first[1]),1)
        self.assertEqual(self.first[1]['cards'][0][2],'RUN')
        self.assertEqual(self.first[1]['route'],'BUILD')
        self.assertEqual(a[1]['cards'][0][6],'§2112 verified stock return')
        self.assertEqual(a[1]['cards'][1][6],f'§{self.first[0]} exact input read')
    def test_collision_no_retarget_return_preserved(self):
        two=propose(self.first,'w2','TWO/r1')
        stale=propose(self.first,'w1','TWO/r1','ONE/r1','§2112 exact input evidence')
        with self.assertRaisesRegex(ValueError,'STALE_BASE'):
            f.validate_change(two,stale,'w1')
        with self.assertRaisesRegex(ValueError,'NO_UNCLAIMED_TASK'):
            propose(two,'w1','TWO/r1','ONE/r1','§2112 exact input evidence')
        release=propose(two,'w1',None,'ONE/r1','§2112 exact input evidence')
        self.assertEqual(release[1]['cards'][1],two[1]['cards'][1])
        with self.assertRaisesRegex(ValueError,'OWN_RUN_REQUIRED'):
            propose(release,'w1',None,'ONE/r1','§2112 duplicate')
        # A different READY remains free despite the lost race. Never attach
        # the old evidence to it, even if it is the only remaining candidate.
        rebased=deepcopy(two)
        rebased[1]['cards'].append(['THREE/r1','POOL','READY','-','§2110 C','third module','§2110 OPEN'])
        rebased[1]['gate']['axes']['THREE/r1']='EX'
        with self.assertRaisesRegex(ValueError,'NO_UNCLAIMED_TASK'):
            propose(checked(*rebased),'w1','TWO/r1','ONE/r1','§2112 evidence')
        self.assertEqual(f.free(rebased[1]),1)
    def test_wrong_identity_or_input(self):
        def bad(*args):
            with self.assertRaises(ValueError):f.preview(self.first,*args)
        for user in ('MAIN','ASTRA','w2'):
            bad('POOL',user,'input accepted','TWO/r1','ONE/r1','§2112 evidence')
        bad('POOL','w1','input accepted',None,'ONE/r1','§2112 evidence')
        bad('POOL','w1','input accepted','TWO/r1','ONE/r1','-')
        bad('POOL','w1','-','TWO/r1','ONE/r1','§2112 evidence')
        bad('POOL','w1','input accepted','TWO/r1')
        bad('POOL','w1','input accepted','TWO/r1','ONE/r1',self.first[1]['cards'][0][6])
        bad('MAIN-E','w1','input accepted','TWO/r1','ONE/r1','§2112 evidence')

    def test_cli_proposals_and_old_pick(self):
        args=['--claim','w1','--return-key','ONE/r1','--receipt','§2112 checked output']
        take=['--pick','POOL','--key','TWO/r1','--evidence','verified second module']
        for flags,render in [([],journal),(['--compact'],json.dumps)]:
            files={'before':render(self.first)}
            for more,state in [([], 'READY'),(take,'RUN')]:
                out,err=run_cli(files,*flags,*args,*more)
                self.assertFalse(err)
                self.assertIn('PROPOSAL ONLY\n'+f.BEGIN,out)
                obj=json.loads(out.split(f.BEGIN)[1].split(f.END)[0])
                f.validate_change(self.first,checked(self.first[0]+1,obj),'w1')
                self.assertEqual([r[2] for r in obj['cards']],['RETURN',state])
            self.assertIn('CANDIDATE ONLY',run_cli(files,*flags,'--pick','POOL')[0])
            self.assertIn('PROPOSAL ONLY',run_cli(files,*flags,'--pick','POOL','--claim',
                                                  'w2','--evidence','read verified input')[0])
            for wrong in [args[:-2],args[2:],args+take[:2],args+take[:-2],args+['--actor','w2'],
                          args+['--prepare'],args+['--rescue','ineligible'],args+take[2:]]:
                with self.assertRaises(ValueError):run_cli(files,*flags,*wrong)

    def test_prepare_stdout_is_only_the_validated_draft(self):
        new=stamp(self.first)
        for flags,render,read in [([],journal,f.parse),(['--compact'],json.dumps,f.compact)]:
            files={'before':render(self.first),'draft':render(new)}
            args=[*flags,'--next','draft','--actor','MAIN','--prepare']
            out,err=run_cli(files,*args)
            self.assertEqual(read(out),new)
            self.assertEqual(out,f.prepare(self.first,files['draft'],'MAIN',bool(flags)))
            self.assertIn('READY 1',err)
            files['draft']=files['before']
            with self.assertRaisesRegex(ValueError,'STALE_BASE'):run_cli(files,*args)
        files={'before':journal(self.first),'draft':journal(new)+'z'*32000}
        with self.assertRaisesRegex(ValueError,'ARCHIVE_FIRST'):
            run_cli(files,'--next','draft','--actor','MAIN','--prepare')
    def test_pool_labels_are_advisory_but_thin_is_required(self):
        def no_labels(d,n):
            d['gate']['thin']=[s.partition('=')[2] for s in d['gate']['thin']]
        for base in (original(2105),self.base):
            first=propose(base,key='ONE/r1')
            new=stamp(first,no_labels)
            f.validate_change(first,new,'MAIN')
            f.answer(new[1],'ТВОИ ДЕЙСТВИЯ\n'+f.invites(new[1])[0])
            propose(new,'w2','TWO/r1')
            new[1]['gate']['thin']=[]
            with self.assertRaisesRegex(ValueError,'REFILL_OR_PROVE'):
                f.validate_change(first,new,'MAIN')

    def test_serial_and_restored_zip_history(self):
        pin='a'*64
        def hold(d,n):
            for row in d['cards']:
                row[2]='HOLD'
                row[6]=f'WHY=ZIP SHA256 {pin} unavailable | OWNER=MAIN-C | ON=actual archive readable'
            d['gate']['rescue']='-'
        def restore(d,n):
            d['cards'][0][2]='RETURN'
            d['cards'][0][6]=f'REOPEN={pin} | RECEIPT=archive bytes | CHECK=exact SHA and CRC'
            d.update(route='CLOSE',reason=d['reason']+' JOIN=ONE/r1')
        with self.assertRaisesRegex(ValueError,'OWNER'):
            f.validate_change(self.first,stamp(self.first,hold),'MAIN')
        received=propose(self.first,'w1',None,'ONE/r1',f'original ZIP SHA256 {pin} verified')
        old=stamp(received,hold)
        f.validate_change(received,old,'MAIN')
        self.assertEqual(old[1]['split'],'SERIAL')
        for field in ['MISC=старое основание','EDIT=unknown','EDIT=нет §2222 проверенного ввода']:
            bad=deepcopy(old)
            bad[1]['gate']['thin'][1]=field
            with self.assertRaisesRegex(ValueError,'SERIAL_SCOPE'):
                f.validate_change(received,bad,'MAIN')
            self.assertEqual(checked(*bad),bad)  # historical reads remain available
        restored=stamp(old,restore)
        f.validate_change(old,restored,'MAIN')
        restored[1]['cards'][0][6]=restored[1]['cards'][0][6].replace(pin,'b'*64)
        with self.assertRaisesRegex(ValueError,'BAD_TRANSITION'):
            f.validate_change(old,restored,'MAIN')

    def test_one_useful_new_ready_can_be_published_immediately(self):
        both=propose(self.first,'w2','TWO/r1')
        baseline=stamp(both)
        def add(d,n):
            d['cards'].append(['THREE/r1','POOL','READY','-',f'§{n} C','third module','verified scope'])
            d['gate']['axes']['THREE/r1']='EX'
        new=stamp(baseline,add)
        f.validate_change(baseline,new,'MAIN')
        self.assertEqual(f.free(new[1]),1)
    def test_section_number_and_reorder_are_not_fresh_evidence(self):
        new=stamp(self.first)
        def reorder(d,n):
            d['gate']['thin'].reverse()
        def rename(d,n):
            d['gate']['thin'][0]='IN=нет §777 проверенного ввода'
        for tweak in (reorder,rename):
            with self.assertRaisesRegex(ValueError,'STALE_EXCEPTION'):
                f.validate_change(new,stamp(new,tweak),'MAIN')
        # The previous validator accepted reordered facts. Preserve old replay
        # up to and including the last decision before activation.
        start=propose(original(f.RELAY_FROM-4),key='ONE/r1')
        old=stamp(start)
        f.validate_change(old,stamp(old,reorder),'MAIN')
    def test_join_and_hold_reopen_with_same_real_constraints(self):
        m=stamp(self.first)
        one=propose(m,'w1','TWO/r1','ONE/r1','§2113 verified first module')
        both=propose(one,'w1',None,'TWO/r1','§2114 verified second module')
        def accept(d,n):
            d['cards'][0][2]='DONE'
            d['cards'][0][6]=f'ACCEPT=ONE/r1 §{n} exact receipt and comparison'
            d['reason']=f'§{n} ACCEPT=ONE/r1 JOIN=TWO/r1 next module'
        partial=stamp(both,accept)
        f.validate_change(both,partial,'MAIN')
        self.assertTrue(f.joining(partial[1]))
        def hold(d,n):
            d['cards'][1][2]='HOLD'
            d['cards'][1][6]='WHY=missing destination | OWNER=MAIN-C | ON=physical reservation'
            d['gate']['rescue']='-'
        stalled=stamp(partial,hold)
        f.validate_change(partial,stalled,'MAIN')
        def reopen(d,n):
            d['cards'][1][2:4]=['READY','-']
            d['cards'][1][6]='REOPEN=physical reservation received'
        f.validate_change(stalled,stamp(stalled,reopen),'MAIN')
    def test_reserve_deduplicates_and_never_caps(self):
        n,d=deepcopy(self.base)
        self.assertIn('ДО ДЛИННОГО ШАГА',f.advice(d))
        for i in range(7):
            tag='D%d/r1'%i
            d['cards'].append([tag,'POOL','DONE','p%d'%i,'§2110 X','closed task '+str(i),
                               f'ACCEPT={tag} §{n} receipt checked'])
        for i in range(2):
            tag='K%d/r1'%i
            d['cards'].append([tag,'POOL','RUN','p%d'%i,'§2110 X','new task '+str(i),'input read'])
            d['gate']['axes'][tag]='EX'
        d['cards'].append(['Z/r1','POOL','DONE','old','§100 document','closed old','ACCEPT=Z/r1 §2100 valid return'])
        self.assertEqual(f.reserve(checked(n,d)[1]),7)
        self.assertFalse(f.review(d))
        self.assertEqual(len(f.invites(d)),1)
        self.assertIn('×2',f.invites(d)[0])
        f.answer(d,'ТВОИ ДЕЙСТВИЯ\n'+f.invites(d)[0])
        # A reserve signal of 7 is not an admission requirement.
        after=deepcopy(d)
        after['gate']['at']=n+1
        after.update(flat=1,reason=f'§{n+1} verified real follow-up')
        f.validate_change((n,d),checked(n+1,after),'MAIN')

    def test_wait_still_receives_worker_result(self):
        both=propose(self.first,'w2','TWO/r1')
        def wait(d,n):
            d.update(route='STOP',reason=f'§{n} WAIT=two independent receipts')
            g=d['gate']
            g.update(mode='WAIT',rescue='-')
            del g['axes']['@']
            g['blocks'].append(['CX','MAIN','§2110 отсутствует исходник','вход получен'])
        paused=stamp(both,wait)
        f.validate_change(both,paused,'MAIN')
        self.assertNotIn('ПОПОЛНИТЬ',f.advice(paused[1]))
        received=propose(paused,'w2',None,'TWO/r1','§2115 receipt verified')
        self.assertIn('СВЕСТИ',f.advice(received[1]))
        self.assertEqual(paused[1]['gate'],received[1]['gate'])

def snapshot(path):
    raw=Path(path).read_bytes().decode('utf-8')
    n,d=f.parse(raw)
    f.need(checked(n,d)==(n,d),'COMPACT_DRIFT')
    ready=f.project(d)['READY']
    if len(ready)>=2:
        one=propose((n,d),'qa-proposal',ready[0][0])
        end=propose(one,'qa-proposal',ready[1][0],ready[0][0],'§2110 offline test only')
        f.need(f.free(end[1])==len(ready)-2 and len(f.pending(end[1]))==len(f.pending(d))+1,
               'OFFLINE_PROPOSAL_DRIFT')
    print(n,'ready',len(ready),'reserve',f.reserve(d),'pending',len(f.pending(d)))
    return n,(d,raw)

def history(paths):
    # Optional actual historical fixtures. Validate known roles for each edge.
    # In particular §2108 and §2110 are policy decisions, not MAIN acceptance.
    snapshots=dict(snapshot(path) for path in paths)
    actors={2106:'POOL-PASTE-20261213-1710Z',2107:'POOL-OBS-NET-20261213T2157Z',
            2108:'ASTRA',2109:'POOL-OBS-NET-20261213T2157Z',2110:'ASTRA'}
    for n,actor in actors.items():
        if n in snapshots and n-1 in snapshots:
            before=(n-1,snapshots[n-1][0])
            obj,raw=snapshots[n]
            after=(n,obj)
            f.validate_change(before,after,actor)
            f.need(f.compact(f.prepare(before,json.dumps(after),actor,True))==after,'REPLAY_DRIFT')
            f.need(f.prepare(before,raw,actor)==raw,'JOURNAL_BYTES_DRIFT')
            print(f'§{n-1} → §{n} compact and exact journal replay OK')

if __name__=='__main__':
    history(sys.argv[1:])
    unittest.main(argv=sys.argv[:1])
