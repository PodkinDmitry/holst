"""Read-only preflight for XOD. Python 3.9+, stdlib. No API, writes or launches.
  python xod_flow.py live.md                 # FLOW-2 in the existing journal
  python xod_flow.py before.json --compact --next after.json --actor MAIN  # [number,flow]
  python xod_flow.py live.md --pick POOL    # first candidate. Claim via journal CAS
  python xod_flow.py live.md --pick POOL --claim p42 --evidence "§N1 verified input"
  python xod_flow.py live.md --claim p42 --return-key OLD/r1 --receipt "§N2 actual return"
    Add --pick POOL --key NEW/r1 --evidence "§N2 verified input" for a single return + claim CAS.
    On a race re-read live. If the next key is taken, return alone or verify a new key first.
  python xod_flow.py before.md --next draft.md --actor MAIN --answer reply.txt
  python xod_flow.py before.md --next draft.md --actor MAIN --prepare > checked.md
  Only publish on exit 0, after verifying current CAS and archive.
Use worker §0.10.4 for event semantics and conflicts. Only the live journal owns state.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

BEGIN = '<!-- XOD_FLOW_V1 -->\n' + chr(96)*3 + 'json\n'
END = '\n' + chr(96)*3 + '\n<!-- /XOD_FLOW_V1 -->'
OPEN = {'OFFER', 'READY'}
FINAL = {'DONE', 'CANCEL'}
EDGES = {'OFFER': {'RUN', 'HOLD', 'RETURN', 'CANCEL'},
         'READY': {'RUN', 'HOLD', 'CANCEL'}, 'RUN': {'RETURN','HOLD','HANDOFF'},
         'RETURN': {'DONE', 'HOLD', 'CANCEL'}, 'HOLD': {'READY','OFFER','CANCEL'},
         'HANDOFF': {'READY','OFFER','CANCEL'}, 'DONE': set(), 'CANCEL': set()}

def need(ok, code):
    if not ok:
        raise ValueError(code)

def unique(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs), 'DUPLICATE_KEY')
    return d

def normalize_fence(raw):
    # Some manual writers append the existing closing fence to the JSON.
    # Only restore the missing newline. Every semantic check remains strict.
    joined='}'+END[1:]
    if (raw.count(BEGIN)==1 and END not in raw and raw.count(joined)==1
            and raw.count(END[1:])==1):
        fixed=raw.replace(joined,'}'+END,1)
        if fixed.index(BEGIN)<fixed.index(END):
            print('FLOW: восстановлена строка закрытия JSON. Сохраните её при записи.',file=sys.stderr)
            return fixed
    return raw

def parse(text,legacy=False):
    start, end = '<!-- XOD_LIVE_START -->', '<!-- XOD_LIVE_END -->'
    need(text.count(start)==text.count(end)==1, 'LIVE')
    hot = text.split(start)[1].split(end)[0]
    n = re.findall(r'CHECKPOINT_SECTION=(\d+)',hot)
    headings = re.findall(r'^## (\d+)\.',text,re.M)
    need(len(n)==1 and headings[-1:]==n,'CHECKPOINT')
    need(text.count(BEGIN)==text.count(END)==hot.count(BEGIN)==hot.count(END)==1,'MISSING_FLOW')
    d = json.loads(hot.split(BEGIN)[1].split(END)[0], object_pairs_hook=unique)
    fields={'cards','main','route','flat','split','reason'}
    need(isinstance(d,dict) and (set(d)==fields|{'gate'} or (legacy and set(d)==fields)), 'MISSING_GATE_OR_FORMAT')
    need(isinstance(d['cards'],list) and type(d['flat']) is int and 0<=d['flat']<=2, 'FORMAT')
    need(d['route'] in {'CLOSE','BUILD','STOP'} and d['split'] in {'POOL','SERIAL'},'MODE')
    need(all(isinstance(d[k],str) and d[k].strip() for k in ['main','reason']),'MAIN')
    seen, people, lanes = set(), set(), set()
    for row in d['cards']:
        need(isinstance(row,list) and len(row)==7 and all(isinstance(x,str) and x.strip() for x in row),'ROW')
        key, lane, phase, who, base, goal, ev = row
        need(re.fullmatch(r'[A-Z0-9-]+/r[1-9]\d*',key) and key not in seen,'DUPLICATE_OR_INVALID_ID')
        seen.add(key)
        need(re.fullmatch(r'[A-Z0-9-]+',lane) and phase in EDGES,'PHASE')
        if phase in OPEN:
            need((phase=='READY')==(lane=='POOL') and who=='-', 'INVITATION')
        if phase=='RUN':
            need(who!='-' and who not in people and ev!='-', 'WIP_OR_EVIDENCE')
            people.add(who)
        if phase not in OPEN:
            need(ev!='-', 'MISSING_EVIDENCE')
        if lane!='POOL' and phase not in FINAL|{'HOLD','HANDOFF'}:
            need(lane not in lanes, 'NAMED_LANE_BUSY')
            lanes.add(lane)
    need(d['route']!='BUILD' or (d['flat']<2 and not any(r[2]=='RETURN' for r in d['cards'])), 'CLOSE_FIRST')
    if 'gate' in d:
        audit(int(n[0]),d)
    else:
        need(d['split']!='POOL' or any(r[2] in OPEN|{'RUN','RETURN'} for r in d['cards']), 'EMPTY_POOL')
    return int(n[0]), d

def project(d):
    return {p:[r for r in d['cards'] if r[2]==p] for p in EDGES}

def candidate(d,lane):
    return next((r for r in d['cards'] if r[1]==lane and r[2] in OPEN),None)

# FLOW-2. Mechanical checks do not verify the truth of a human assertion.
CUTS = set('IXTVN')
LANES = set('ABCDEFG')
ALL = CUTS | LANES
PENDING = OPEN | {'RUN','RETURN','HANDOFF'}
MANAGERS = {'MAIN','ASTRA'}
LOW = 2  # review trigger, never a quota
RELAY_FROM = 2130  # first manager decision under the new rules, never a read/claim barrier

def fact(x):
    return (isinstance(x,str) and len(x.strip())>=6 and
            x.strip().lower() not in {'unknown','pending','nothing','serial','no work','нет задач','нет других задач','нет карточек','нет других карточек','нет готовых задач','тесно связано'})

def tagged(x,tags):
    parts=[x.split(t+'=',1)[-1].split('|',1)[0] if x.count(t+'=')==1 else '' for t in tags]
    return all(fact(s) for s in parts) and len(set(parts))==len(parts)

def restored_delivery(r,t):
    # Previously delivered ZIP was inaccessible. This checks the receipt's
    # structure and its original pin only. MAIN still examines the bytes.
    if not (r[2]=='HOLD' and t[2]=='RETURN' and t[3]==r[3] and
            t[3]!='-' and t[3] not in MANAGERS and tagged(t[6],('REOPEN','RECEIPT','CHECK'))):
        return False
    why=r[6].split('|',1)[0]
    pins=re.findall(r'(?i)\bZIP\s+SHA-?256[=: ]*([a-f0-9]{64})\b',why)
    m=re.fullmatch(r'REOPEN=([a-f0-9]{64}) *\| *RECEIPT=[^|\n]+ *\| *CHECK=[^|\n]+',t[6])
    return bool(why.startswith('WHY=') and len(pins)==1 and m and m[1]==pins[0].lower())

def free(d):
    return sum(r[2]=='READY' for r in d['cards'])

def review(d):
    # Empty READY is not proof of serial work. RUNs and OFFERs are not spare capacity.
    return free(d)<LOW or d['gate']['mode']!='DO'

def reserve(d):
    # Soft warning, not proof of simultaneous work. Count a worker only once
    # across returns and the next RUN. Exclude historical closed assignments.
    current=str(d['gate']['at'])
    words=set(d['reason'].split())
    seen=set()
    for key,_,state,who,_,_,evidence in d['cards']:
        if state in {'RUN','RETURN','HANDOFF'} or (
            state=='DONE' and ('§'+current in evidence.split()[:2] or
                               any(tag+'='+key in words for tag in ('ACCEPT','PARTIAL','REJECT')))):
            if who!='-' and who not in MANAGERS:
                seen.add(who)
    return max(LOW,len(seen))

def tags(s):
    need(isinstance(s,str) and s and set(s)<=ALL and len(s)==len(set(s)), 'BAD_AXIS')
    return set(s)

def pending(d):
    return {r[0] for r in d['cards'] if r[2] in {'RETURN','HANDOFF'}}

def joining(d):
    return (d['route']=='CLOSE' and d['gate']['mode']=='DO' and
            any('JOIN='+k in d['reason'].split() for k in pending(d)))

def audit(n,d,turn=False):
    g=d['gate']
    need(isinstance(g,dict) and set(g)=={'at','mode','axes','blocks','thin','rescue'},'GATE')
    need(type(g['at']) is int and 0<g['at']<=n and (not turn or g['at']==n),'OLD_DECISION')
    mode=g['mode']
    need(mode in ('DO','WAIT','END'),'NO_MAIN_ACTION')
    need(fact(d['main']) and fact(d['reason']) and '§'+str(g['at']) in d['reason'],'DECISION_PROOF')
    need((mode=='DO')==(d['route']!='STOP'),'ROUTE_ACTION')
    if mode=='DO':
        need(not re.match(r'(?i)^\s*(wait|stop|idle|жд\w*|ожида\w*|пауза)\b',d['main']),'PASSIVE_MAIN')
    rows={r[0]:r for r in d['cards'] if r[2] not in FINAL}
    work=any(r[2] in PENDING for r in rows.values())
    need((d['split']=='POOL')==work,'SPLIT_MISMATCH')
    if turn and mode!='DO':
        need(not any(r[2] in OPEN|{'RETURN','HANDOFF'} for r in rows.values()),'WORK_AVAILABLE')
    if mode=='END':
        need(not rows and not g['blocks'] and 'ACCEPT=' in d['reason'],'FALSE_FINISH')
    axes=g['axes']
    need(isinstance(axes,dict) and set(axes)==set(rows)|({'@'} if mode=='DO' else set()),'CARD_COVERAGE')
    covered=set()
    if mode=='DO':
        mine=tags(axes['@'])
        need(len(mine&CUTS)==1 and len(mine&LANES)<=1,'MAIN_MONOPOLY')
        covered.update(mine)
    seen=set()
    for key,r in rows.items():
        scope=tags(axes[key])
        need(1<=len(scope&CUTS)<=2 and len(scope&LANES)<=1,'SLICE')
        covered.update(scope)
        need(fact(r[5]) and re.search(r'§[1-9]\d*',r[4]) and fact(r[6]),'MANDATE '+key)
        goal=' '.join(r[5].lower().split())
        need(goal not in seen,'DUPLICATE_WORK')
        seen.add(goal)
        if r[2] in {'RUN','RETURN','HANDOFF'}:
            need(r[3]!='-' and r[3] not in MANAGERS,'NO_WORKER')
        if r[2]=='HOLD':
            need(tagged(r[6],('WHY','OWNER','ON')),'UNBOUNDED_HOLD')
        if r[2]=='HANDOFF':
            need(tagged(r[6],('PIN','LEFT','FREE')),'NO_RELEASE')
    need(isinstance(g['blocks'],list),'BLOCKS')
    for item in g['blocks']:
        need(isinstance(item,list) and len(item)==4,'BLOCK_ROW')
        cut,owner,why,event=item
        group=tags(cut)
        need(len(group&CUTS)<=1 and len(group&LANES)<=2,'BLANKET_BLOCK')
        need(isinstance(owner,str) and owner.strip() not in ('','-','?','UNKNOWN') and fact(why) and
             re.search(r'§[1-9]\d*',why) and fact(event) and why!=event,'MISSING_WAKE_EVENT')
        covered.update(group)
    if mode!='END':
        need(covered==ALL,'UNCOVERED '+''.join(sorted(ALL-covered)))
    if mode=='WAIT':
        need(('WAIT=' in d['reason'] and (g['blocks'] or rows)),'NO_SUPPLIER')
    if mode!='DO' or (turn and not work):
        need(g['rescue']=='-','NO_EXPANSION')
    need(isinstance(g['rescue'],str) and (g['rescue']=='-' or
        (fact(g['rescue']) and re.match(r'§[1-9]\d* ',g['rescue']))),'BAD_RESCUE')
    thin=g['thin']
    need(isinstance(thin,list),'THIN')
    if thin:
        need(len(thin)==4 and all(map(fact,thin)) and len(set(thin))==4,'WEAK_EXCEPTION')
    if turn and mode!='END':
        need(not review(d) or thin,'REFILL_OR_PROVE')
        need(not pending(d) or joining(d),'UNPROCESSED_RETURN')
        if mode=='DO' and free(d)<LOW:
            need('§'+str(n) in d['reason'],'MISSING_REVIEW')

def sober(t):
    return re.sub(r'§\d+|\s+', ' ', ' '.join(t)).strip().lower()

def observations(lines):
    # Preserve old comparisons on replay. For new reviews, section numbers,
    # optional labels, whitespace and row order alone do not describe a change.
    return sorted(' '.join(sober([re.sub(r'^(IN|EDIT|SAVE|BUILD)=','',line.strip())]).split())
                  for line in lines)

def scope_review(d):
    # §1941 requires labels only for SERIAL. Keep POOL's four facts and
    # suggest the labels without making their spelling a new prerequisite.
    j=d['gate']['at']
    if j<1941 or d['split']!='SERIAL' or d['gate']['mode']=='END':
        return
    proof={}
    for line in d['gate']['thin']:
        k,sep,body=line.strip().partition('=')
        if sep and k in ('IN','EDIT','SAVE','BUILD'):
            proof[k]=body
    normalized=(observations(proof.values()) if j>=RELAY_FROM else [sober([v]) for v in proof.values()])
    need(len(proof)==4 and all(fact(v) for v in proof.values()) and len(set(normalized))==4,
         'SERIAL_SCOPE: thin IN= EDIT= SAVE= BUILD=; each independent result or blocker, see AGENTS')

def manager_change(i,b,j,a,actor):
    if 'gate' not in b:
        need(actor=='ASTRA','MIGRATION_ONLY')
        if any(r[2] in {'RETURN','HANDOFF'} for r in b['cards']):
            need(a['gate']['at']==j and a['route']=='CLOSE' and a['gate']['mode']=='DO' and
                 all(r in a['cards'] for r in b['cards']) and (not review(a) or a['gate']['thin']),
                 'MIGRATION_KEEP_RETURNS')
        else:
            audit(j,a,True)
        return
    audit(j,a,True)
    # §1941. One local blocker must not make every deliverable serial.
    # Preserve historical reads and worker returns. This is a presence check,
    # not a judgment about the evidence. Never manufacture a READY or proof.
    scope_review(a)
    if pending(a):
        # Do not force one very large merge. Each decision must reduce the intake
        # queue or record a distinct actual effect. A policy-only edit preserves it.
        frozen=(actor=='ASTRA' and 'EVENT=POLICY' in a['reason'].split() and
                all(r in a['cards'] for r in b['cards']))
        received={v for v in a['reason'].split() if re.fullmatch(r'EVENT=RECEIPT-[A-Za-z0-9._-]+',v)}
        need(frozen or bool(pending(b)-pending(a)) or bool(received-set(b['reason'].split())),
             'NO_JOIN_PROGRESS')
    need(a['gate']['at']>b['gate']['at'],'STALE_REVIEW')
    if actor=='MAIN' and a['gate']['mode']=='DO' and a['flat']<2:
        need(a['flat']==b['flat']+1 or
             (a['flat']==0 and re.search(r'\bACCEPT=[^\s|]+',a['reason'])) or
             (a['flat']==b['flat'] and re.search(r'\bEVENT=[^\s|]+',a['reason'])), 'NO_DELTA_OR_COUNT')
    if review(a) and a['gate']['mode']!='END' and b['gate']['thin']:
        facts=observations if j>=RELAY_FROM else sober
        # A disposition, a new assignment or an actual reopening is fresh even if the other
        # four product constraints are unchanged. State transitions, ownership
        # and receipt requirements are still checked by validate_change().
        prior={r[0]:r[2] for r in b['cards']}
        arrived=bool(pending(b)-pending(a)) or any(
            (r[0] not in prior and r[2] in OPEN) or
            (prior.get(r[0])=='HOLD' and r[2] in OPEN|{'RETURN'}) or
            (prior.get(r[0]) in {'OFFER','RUN'} and r[2]=='DONE') for r in a['cards'])
        need((j>=RELAY_FROM and arrived) or facts(a['gate']['thin'])!=facts(b['gate']['thin']) or
             (a['gate']['blocks']!=b['gate']['blocks'] and sober([a['reason']])!=sober([b['reason']])),
             'STALE_EXCEPTION')
    need(sober([a['reason']])!=sober([b['reason']]) or
         (a['cards']!=b['cards'] and a['gate']['mode']=='DO'),'NO_NEW_FACT')

def worker_change(b,a,actor,extra):
    # Claims, returns and a single explicitly delegated read-only check.
    need('gate' in b and actor not in MANAGERS,'IDENTITY')
    aa,bb=a['gate'],b['gate']
    need({k:v for k,v in a.items() if k not in ('cards','gate','split','route')}==
         {k:v for k,v in b.items() if k not in ('cards','gate','split','route')},'MAIN_SCOPE')
    need({k:v for k,v in aa.items() if k!='axes'}=={k:v for k,v in bb.items() if k!='axes'},'PLAN_SCOPE')
    need({k:v for k,v in aa['axes'].items() if k not in extra}==bb['axes'],'PLAN_SCOPE')
    need(a['route']==b['route'] or (a['route']=='CLOSE' and b['route']=='BUILD' and
         any(r[2] in {'RETURN','HANDOFF'} for r in a['cards'])),'MAIN_ROUTE')
    if extra:
        need(len(extra)==1 and free(b)==0 and bb['mode']=='DO' and bb['rescue']!='-' and
             b['cards']==[r for r in a['cards'] if r[0] not in extra],'RESCUE_CLOSED')
        key=next(iter(extra))
        row=next(r for r in a['cards'] if r[0]==key)
        if pending(b):
            targets={('CHECK-'+r[0]) for r in b['cards'] if r[2]=='RETURN' and
                     not r[0].startswith('CHECK-') and r[3]!=actor}
            need(key in targets and ' VERIFY ' in bb['rescue'] and aa['axes'][key]=='V',
                 'PEER_CHECK_ONLY')
        need(key.startswith('CHECK-') and row[1:4]==['POOL','RUN',actor] and
             row[4]==bb['rescue'] and aa['axes'][key] in {'T','V'} and
             tagged(row[6],('PIN','GAP','NEG','USE')),'RESCUE_SCOPE')

def compact(s):
    # A selected transcript, never an assertion of remote blob identity.
    n,d=json.loads(s,object_pairs_hook=unique)
    need(type(n) is int and n>0,'CHECKPOINT')
    return parse('<!-- XOD_LIVE_START -->CHECKPOINT_SECTION='+str(n)+'\n'+
        BEGIN+json.dumps(d,ensure_ascii=False)+END+'\n<!-- XOD_LIVE_END -->\n## '+str(n)+'.')

def retire_rescue(d):
    # Expire only a previous checkpoint's valid, unused rescue. Never activate
    # work on WAIT, rewrite claims/returns or infer a manager's decision.
    if not isinstance(d,dict) or d.get('route')!='STOP':
        return False
    gate=d.get('gate')
    if not isinstance(gate,dict) or gate.get('mode')!='WAIT' or type(gate.get('at')) is not int:
        return False
    rescue=gate.get('rescue')
    m=re.match(r'^§([1-9][0-9]*) ',rescue) if isinstance(rescue,str) else None
    if not m or not fact(rescue) or int(m[1])>=gate['at']:
        return False
    rows=d.get('cards')
    if not isinstance(rows,list) or any(not isinstance(r,list) or len(r)!=7 or r[2] in OPEN|{'RETURN','HANDOFF'} for r in rows):
        return False
    gate['rescue']='-'
    return True

def read_base(raw, small=False, legacy=False):
    # Only the read base can carry an obsolete rescue after a manual WAIT.
    # A proposed --next without --prepare still goes through strict parse.
    if not small:
        raw=normalize_fence(raw)
    try:
        return compact(raw) if small else parse(raw,legacy=legacy)
    except ValueError as exc:
        if str(exc)!='NO_EXPANSION':
            raise
        if small:
            n,d=json.loads(raw,object_pairs_hook=unique)
        else:
            head,part=raw.split(BEGIN)
            body,tail=part.split(END)
            d=json.loads(body,object_pairs_hook=unique)
        if not retire_rescue(d):
            raise
        clean=compact(json.dumps([n,d])) if small else parse(head+BEGIN+json.dumps(d,ensure_ascii=False)+END+tail)
        print('FLOW: истёк прежний rescue на WAIT. Сохранить rescue=- в следующей CAS. Право подхвата отсутствует.',file=sys.stderr)
        return clean

def advice(d,checkpoint=None):
    mode=d['gate']['mode']
    if mode=='END':
        return 'ЗАВЕРШЕНО'
    ready=free(d)
    waiting=pending(d)
    todo=[]
    if mode=='DO':
        target=reserve(d)
        todo.append('READY '+str(ready)+' · ориентир запаса '+str(target)+' без потолка и без квоты')
    if waiting: todo.append('СВЕСТИ '+str(len(waiting))+' · можно частями с JOIN=ID')
    if mode=='WAIT' and not waiting:
        if checkpoint is not None and checkpoint>d['gate']['at']:
            todo.append('После решения §'+str(d['gate']['at'])+' появились записи. Сверь новый факт с условием WAIT до следующей остановки. Запись сама по себе не даёт допуска.')
        else:
            todo.append('Сверь IN/EDIT/SAVE/BUILD и владельца каждого HOLD. Если вход можно получить самому, действуй. Иначе зафиксируй событие и нужного участника.')
    elif review(d):
        label='thin' if d['split']=='SERIAL' else 'подсказка для thin'
        todo.append('ПОПОЛНИТЬ ИЛИ ДОКАЗАТЬ · '+label+' IN= EDIT= SAVE= BUILD=')
    elif mode=='DO' and ready<=target:
        # Early signal only. Never infer actual starts, promise availability or demand filler.
        todo.append('ДО ДЛИННОГО ШАГА · MAIN сам пополняет POOL и планирует следующий участок dot, не ждёт исчерпания READY или ASTRA')
    if mode=='DO' and not ready and d['gate']['rescue']!='-' and (not waiting or ' VERIFY ' in d['gate']['rescue']):
        todo.append('ДОПУЩЕН УЗКИЙ КОНТРОЛЬ '+d['gate']['rescue'])
    return ' · '.join(todo) or 'ПРОДОЛЖАТЬ'

def validate_change(old, new, actor):
    i,b = old
    j,a = new
    need(i+1==j, 'STALE_BASE')
    x={r[0]:r for r in b['cards']}
    y={r[0]:r for r in a['cards']}
    main = actor in MANAGERS
    extra=y.keys()-x.keys()
    need('gate' in a,'DOWNGRADE')
    audit(j,a)
    need(actor and actor!='-', 'IDENTITY')
    if b['flat']>=2 and a['route']=='BUILD':
        need('ACCEPT=' in a['reason'] and a['reason']!=b['reason'],'NO_ACCEPTANCE')
    if main:
        manager_change(i,b,j,a,actor)
    else:
        worker_change(b,a,actor,extra)
        need([k for k in y if k not in extra]==list(x),'OTHER_SCOPE')
    for k,r in x.items():
        if k not in y:
            need(main and r[2] in FINAL, 'LOST_CARD '+k)
            continue
        t=y[k]
        if t==r:
            continue
        need(r[1]==t[1] and r[4:6]==t[4:6],'REVISE_ID '+k)
        before,after=r[2],t[2]
        pull=(main and before in {'OFFER','RUN'} and after=='DONE' and
              tagged(t[6],('RECEIPT','CHECK')) and t[3]!='-' and t[3] not in MANAGERS and
              (before!='RUN' or t[3]==r[3]))
        recovered=(main and a['route']=='CLOSE' and restored_delivery(r,t))
        need(after in EDGES[before] or pull or recovered,'BAD_TRANSITION '+k)
        need(t[6]!='-' and t[6]!=r[6], 'FRESH_EVIDENCE '+k)
        if after=='DONE':
            ev=t[6]
            need((pull or (before=='RETURN' and t[3]==r[3])) and any(ev.startswith(v+k+' ') for v in
                 ['ACCEPT=','PARTIAL=','REJECT=']) and fact(ev.split(' ',1)[1]),'NO_DISPOSITION')
            if not ev.startswith('ACCEPT='):
                rest=re.search(r'\bNEXT=([A-Z0-9-]+/r[1-9]\d*)\b',ev)
                need(rest and rest[1] in y and y[rest[1]][2] not in FINAL,'LOST_REMAINDER')
        if pull:
            continue
        if before in OPEN and after=='RUN':
            need(not main and t[3]==actor, 'CLAIM '+k)
        elif before=='RUN':
            need((actor==r[3] or (main and after=='RETURN')) and t[3]==r[3], 'OWNER '+k)
        elif before=='OFFER' and after=='RETURN':
            need((main or actor==t[3]) and t[3]!='-', 'RETURN '+k)
        elif before in OPEN and after=='HOLD':
            need(main,'HOLD '+k)
        else:
            need(main,'MAIN_ONLY '+k)
            if after=='CANCEL' and before in {'RETURN','HANDOFF'}:
                need('NEXT=' in t[6] and any('NEXT='+cid in t[6] and y[cid][2] not in FINAL
                     for cid in y if cid!=k),'LOST_REMAINDER')
            if after in OPEN:
                need(t[3]=='-' and 'REOPEN=' in t[6],'NO_REOPEN_EVIDENCE')
            if after=='CANCEL':
                need(tagged(t[6],('CANCEL','PROOF')),'NO_CANCEL_REASON')
    if main:
        for k in extra:
            need(y[k][2] in OPEN|{'HOLD'},'UNASSIGNED '+k)
        if 'gate' in b:
            for k in x.keys() & y.keys():
                if x[k][2] not in FINAL and y[k][2] not in FINAL:
                    need(b['gate']['axes'][k]==a['gate']['axes'][k],'REVISE_SCOPE '+k)
    if main and a['flat']<b['flat']:
        need(a['reason']!=b['reason'] and 'ACCEPT=' in a['reason'],'NO_ACCEPTANCE')

def claim_ready(a,lane,actor,evidence,preferred):
    need(not any(r[2]=='RUN' and r[3]==actor for r in a['cards']),'ALREADY_RUNNING')
    pool = [r for r in a['cards'] if r[1]==lane and r[2] in OPEN]
    if preferred:
        pool = [r for r in pool if r[0]==preferred]
    need(pool,'NO_UNCLAIMED_TASK')
    need(isinstance(evidence,str) and evidence.strip() and evidence!='-','INPUT_REQUIRED')
    row=pool[0]
    row[2:4]=['RUN',actor]
    row[6]=evidence

def preview(old,lane,actor,evidence,preferred=None,return_key=None,receipt=None):
    # A proposal carries no ownership until the current journal CAS and readback.
    n,b = old
    a = json.loads(json.dumps(b))
    if return_key is not None:
        need(actor not in MANAGERS and fact(receipt),'RETURN_EVIDENCE_REQUIRED')
        own=[r for r in a['cards'] if r[0]==return_key and r[2:4]==['RUN',actor]]
        need(len(own)==1,'OWN_RUN_REQUIRED')
        own[0][2],own[0][6]='RETURN',receipt
        if a['route']=='BUILD': a['route']='CLOSE'
        # Never attach the verified input for a lost race to a different task.
        if lane is not None:
            need(lane=='POOL' and preferred and preferred!=return_key,'NEXT_POOL_KEY_REQUIRED')
            claim_ready(a,lane,actor,evidence,preferred)
        else:
            need(preferred is None and evidence is None,'RETURN_ONLY_ARGS')
    else:
        need(lane and receipt is None,'USE_PICK_ONLY')
        claim_ready(a,lane,actor,evidence,preferred)
    new=compact(json.dumps([n+1,a]))
    validate_change(old,new,actor)
    return BEGIN+json.dumps(a,ensure_ascii=False,separators=(',',':'))+END

def recovery(old,actor,key,goal,evidence,axis='T'):
    n,b=old
    a=json.loads(json.dumps(b))
    a['cards'].append([key,'POOL','RUN',actor,b['gate']['rescue'],goal,evidence])
    a['gate']['axes'][key]=axis
    raw=BEGIN+json.dumps(a,ensure_ascii=False,separators=(',',':'))+END
    new=compact(json.dumps([n+1,a]))
    validate_change(old,new,actor)
    return raw

POOL_CMD=('АТР XOD POOL. Живые HAO и PodkinDmitry/holst@ai-workspace, AGENTS, журнал, lock, worker §0.10.4. '
          'Продолжи свой RUN или возьми одну совместимую READY под короткой CAS. При гонке перечитай. '
          'Проверь, верни результат и подхвати следующую. Если READY нет, только разрешённая независимая проверка. '
          'Доступный исполнитель DOT или назначенный участник. Если нет права CAS, действуй через координатора. Без запуска Work/Codex, CI, доплат, новых прав и изменений продукта этим приглашением.')

def prompt(r):
    key,lane,state,who,base,goal,_=r
    prefix='Если ещё не запущено · '+lane if state=='OFFER' else 'Исполнитель POOL'
    return (prefix+' · '+key+'\nАТР XOD '+lane+' '+key+'. По живым HAO и PodkinDmitry/holst@ai-workspace '
            'прочти AGENTS, live, CAS и worker §0.10.4. '+base+' — '+goal+
            '. Только действующий мандат, сверить возврат и владельца. RUN под CAS до работы. '
            'Верни проверяемый результат в журнал. Без доплат и новых прав.')

def invites(d):
    # Conditional invitations never become starts merely through publication.
    p=project(d)
    out=[prompt(r) for r in p['OFFER']]
    if p['READY']:
        out.append('Готовые задачи POOL ×'+str(free(d))+' · '+', '.join(r[0] for r in p['READY'])+'\n'+POOL_CMD)
    return out

def answer(d,s):
    if d['gate']['mode']!='END' and review(d):
        need(d['gate']['thin'],'REFILL_OR_PROVE')
    need(not pending(d) or joining(d),'UNPROCESSED_RETURN')
    # Check the actual visible plain-text action block, not a model-supplied count.
    need(s.count('ТВОИ ДЕЙСТВИЯ')==1,'ACTION_BLOCK')
    body=s.split('ТВОИ ДЕЙСТВИЯ')[1].strip()
    if 'АТР XOD MAIN ·' in body:
        need(d['gate']['mode']=='DO','NO_ACTION_ON_WAIT')
        body,tail=body.split('АТР XOD MAIN ·',1)
        need('АТР XOD' not in tail and tail.strip(),'MAIN_LAST')
    norm=lambda t:' '.join(t.split())
    need(norm(body)==norm('\n\n'.join(invites(d))), 'DISPATCH_MISMATCH')

def shape(d, actor):
    """Derive mechanical fields on an untrusted draft. Does not assert evidence."""
    need(isinstance(d,dict) and isinstance(d.get('cards'),list),'DRAFT')
    rows=d['cards']
    need(all(isinstance(r,list) and len(r)==7 for r in rows),'ROW')
    live={r[0] for r in rows if r[2] not in FINAL}
    d['split']='POOL' if any(r[2] in PENDING for r in rows) else 'SERIAL'
    if pending(d) and d['route']=='BUILD':
        d['route']='CLOSE'
    if actor in MANAGERS:
        g=d['gate']
        need(isinstance(g,dict) and isinstance(g.get('axes'),dict),'GATE')
        g['axes']={k:v for k,v in g['axes'].items() if k=='@' or k in live}
        if retire_rescue(d):
            print('FLOW: снят прежний rescue при переходе в WAIT.',file=sys.stderr)
    return d

def prepare(old, raw, actor, small=False):
    """Return only a valid proposal. Never infer owners, decisions, evidence or work."""
    need(actor and actor!='-','IDENTITY')
    if small:
        n,d=json.loads(raw,object_pairs_hook=unique)
        out=json.dumps([n,shape(d,actor)],ensure_ascii=False,separators=(',',':'))
        new=compact(out)
    else:
        raw=normalize_fence(raw)
        need(raw.count(BEGIN)==1 and raw.count(END)==1,'MISSING_FLOW')
        prefix,part=raw.split(BEGIN)
        obj,suffix=part.split(END)
        d=shape(json.loads(obj,object_pairs_hook=unique),actor)
        out=prefix+BEGIN+json.dumps(d,ensure_ascii=False,separators=(',',':'))+END+suffix
        need(len(out)<=32000,'ARCHIVE_FIRST')
        new=parse(out)
    validate_change(old,new,actor)
    return out


def cli():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('live',type=Path)
    p.add_argument('--next',type=Path)
    p.add_argument('--actor')
    p.add_argument('--pick')
    p.add_argument('--answer',type=Path)
    p.add_argument('--claim')
    p.add_argument('--return-key',help='return your own exact RUN with --claim ID --receipt TEXT')
    p.add_argument('--receipt',help='actual worker evidence for --return-key')
    p.add_argument('--evidence')
    p.add_argument('--key')
    p.add_argument('--compact',action='store_true',help='both inputs are [section,flow], no remote SHA assertion')
    p.add_argument('--rescue',metavar='GOAL')
    p.add_argument('--axis',choices=['T','V'],default='T')
    p.add_argument('--prepare',action='store_true',help='validated next proposal to stdout; supports --compact')
    a=p.parse_args()
    if a.return_key is not None or a.receipt is not None:
        need(a.claim and a.return_key and a.receipt and a.actor in (None,a.claim)
             and a.rescue is None and not any((a.next,a.answer,a.prepare)),'RETURN_ARGS')
    raw=a.live.read_bytes()
    old=read_base(raw.decode(),small=a.compact,legacy=bool(a.next and a.actor=='ASTRA'))
    if a.prepare:
        need(a.next and a.actor and not any((a.pick,a.answer,a.claim,a.rescue,a.key,a.evidence)),'PREPARE_ARGS')
        out=prepare(old,a.next.read_bytes().decode('utf-8'),a.actor,a.compact)
        if a.actor in MANAGERS:
            # Keep the proposed journal alone on stdout, identical to --compact rules.
            _,draft=(compact if a.compact else parse)(out)
            print('MAIN',advice(draft),file=sys.stderr)
        sys.stdout.buffer.write(out.encode('utf-8'))
        return
    new=old
    if a.next:
        new=(compact if a.compact else parse)(a.next.read_text(encoding='utf-8'))
        validate_change(old,new,a.actor)
    n,d=new
    if a.answer:
        if (review(d) or pending(d)) and d['gate']['mode']!='END':
            need(n==d['gate']['at'],'REVIEW_SINCE_WORKER')
        answer(d,a.answer.read_text(encoding='utf-8'))
    need(not a.rescue or (a.claim and a.pick=='POOL' and a.key and a.evidence),'RESCUE_FIELDS')
    if a.claim:
        need((a.pick or a.return_key) and not a.next and not a.answer,'USE_PICK_ONLY')
        proposal=(recovery(old,a.claim,a.key,a.rescue,a.evidence,a.axis) if a.rescue else
                  preview(old,a.pick,a.claim,a.evidence,a.key,a.return_key,a.receipt))
    if a.compact: print('selected data only | verify live SHA separately')
    else: print('read only | base blob',hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest())
    if a.claim:
        print('PROPOSAL ONLY')
        print(proposal)
        return
    if a.pick:
        print('CANDIDATE ONLY',candidate(d,a.pick) or 'NONE')
        return
    print(n,d['route'],d['main'])
    print('MAIN',advice(d,n))
    for phase,rows in project(d).items():
        if rows: print(phase,', '.join(r[0] for r in rows))
    if a.answer:
        print('REQUESTS_MATCH')
    print('ТВОИ ДЕЙСТВИЯ\n'+'\n\n'.join(invites(d)))

if __name__=='__main__':
    try:
        cli()
    except (ValueError,IndexError,TypeError,KeyError,OSError) as exc:
        sys.exit('STOP '+str(exc))
