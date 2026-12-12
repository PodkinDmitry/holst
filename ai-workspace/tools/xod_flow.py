"""Read-only preflight for XOD. Python 3.9+, stdlib. No API, writes or launches.
  python xod_flow.py live.md                 # open launch prompts and integrations
  python xod_flow.py live.md --pick POOL    # first candidate. Claim via journal CAS
  python xod_flow.py live.md --pick POOL --claim p42 --evidence "§N1 verified input"
  python xod_flow.py before.md --next draft.md --actor MAIN --answer reply.txt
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

def parse(text):
    start, end = '<!-- XOD_LIVE_START -->', '<!-- XOD_LIVE_END -->'
    need(text.count(start)==text.count(end)==1, 'LIVE')
    hot = text.split(start)[1].split(end)[0]
    n = re.findall(r'CHECKPOINT_SECTION=(\d+)',hot)
    headings = re.findall(r'^## (\d+)\.',text,re.M)
    need(len(n)==1 and headings[-1:]==n,'CHECKPOINT')
    need(text.count(BEGIN)==text.count(END)==hot.count(BEGIN)==hot.count(END)==1,'MISSING_FLOW')
    d = json.loads(hot.split(BEGIN)[1].split(END)[0], object_pairs_hook=unique)
    need(isinstance(d,dict) and set(d)=={'cards','main','route','flat','split','reason'}, 'FORMAT')
    need(isinstance(d['cards'],list) and type(d['flat']) is int and d['flat']>=0, 'FORMAT')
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
    need(not (d['route']=='STOP' and any(r[2] in OPEN|{'RETURN'} for r in d['cards'])), 'PORTFOLIO_OPEN')
    need(d['split']!='POOL' or any(r[2] in OPEN|{'RUN','RETURN'} for r in d['cards']), 'EMPTY_POOL')
    return int(n[0]), d

def project(d):
    return {p:[r for r in d['cards'] if r[2]==p] for p in EDGES}

def candidate(d,lane):
    return next((r for r in d['cards'] if r[1]==lane and r[2] in OPEN),None)

def validate_change(old, new, actor):
    i,b = old
    j,a = new
    need(i+1==j, 'STALE_BASE')
    x={r[0]:r for r in b['cards']}
    y={r[0]:r for r in a['cards']}
    main = actor=='MAIN'
    need(actor and actor!='-', 'IDENTITY')
    if b['flat']>=2 and a['route']=='BUILD':
        need('ACCEPT=' in a['reason'] and a['reason']!=b['reason'],'NO_ACCEPTANCE')
    if not main:
        need({k:v for k,v in b.items() if k!='cards'}=={k:v for k,v in a.items() if k!='cards'}, 'MAIN_SCOPE')
        need(list(x)==list(y),'OTHER_SCOPE')
    for k,r in x.items():
        if k not in y:
            need(main and r[2] in FINAL, 'LOST_CARD '+k)
            continue
        t=y[k]
        if t==r:
            continue
        need(r[1]==t[1] and r[4:6]==t[4:6],'REVISE_ID '+k)
        before,after=r[2],t[2]
        need(after in EDGES[before], 'BAD_TRANSITION '+k)
        need(t[6]!='-' and t[6]!=r[6], 'FRESH_EVIDENCE '+k)
        if before in OPEN and after=='RUN':
            need(not main and t[3]==actor, 'CLAIM '+k)
        elif before=='RUN':
            need((actor==r[3] or (main and after=='RETURN')) and t[3]==r[3], 'OWNER '+k)
        elif before=='OFFER' and after=='RETURN':
            need((main or actor==t[3]) and t[3]!='-', 'RETURN '+k)
        elif before in OPEN and after=='HOLD':
            need(main or t[3]==actor,'HOLD '+k)
        else:
            need(main,'MAIN_ONLY '+k)
            if after in OPEN:
                need(t[3]=='-' and 'REOPEN=' in t[6],'NO_REOPEN_EVIDENCE')
            if after=='CANCEL':
                need('CANCEL=' in t[6],'NO_CANCEL_REASON')
    for k in y.keys()-x.keys():
        need(main and y[k][2] in OPEN|{'HOLD'}, 'UNASSIGNED '+k)
    if main and a['flat']<b['flat']:
        need(a['reason']!=b['reason'] and 'ACCEPT=' in a['reason'],'NO_ACCEPTANCE')

def preview(old,lane,actor,evidence,preferred=None):
    # A proposal carries no ownership until the current journal CAS and readback.
    n,b = old
    a = json.loads(json.dumps(b))
    pool = [r for r in a['cards'] if r[1]==lane and r[2] in OPEN]
    if preferred:
        pool = [r for r in pool if r[0]==preferred]
    need(pool,'NO_UNCLAIMED_TASK')
    need(isinstance(evidence,str) and evidence.strip() and evidence!='-','INPUT_REQUIRED')
    row=pool[0]
    row[2:4]=['RUN',actor]
    row[6]=evidence
    validate_change(old,(n+1,a),actor)
    raw=BEGIN+json.dumps(a,ensure_ascii=False,separators=(',',':'))+END
    parse('<!-- XOD_LIVE_START -->CHECKPOINT_SECTION='+str(n+1)+'\n'+raw+'\n<!-- XOD_LIVE_END -->\n## '+str(n+1)+'.')
    return raw

def prompt(r):
    key,lane,state,who,base,goal,_=r
    prefix='Если ещё не запущено · '+lane if state=='OFFER' else 'Свободный чат'
    return (prefix+' · '+key+'\nАТР XOD '+lane+' '+key+'. По живым HAO и PodkinDmitry/holst@ai-workspace '
            'прочти AGENTS, live, CAS и worker §0.10.4. '+base+' — '+goal+
            '. Только действующий мандат, сверить возврат и владельца. RUN под CAS до работы. '
            'Верни проверяемый результат в журнал. Без доплат и новых прав.')

def invites(d):
    # Conditional invitations never become starts merely through publication.
    p=project(d)
    return [prompt(r) for r in p['OFFER']+p['READY']]

def answer(d,s):
    # Check the actual visible plain-text action block, not a model-supplied count.
    need(s.count('ТВОИ ДЕЙСТВИЯ')==1,'ACTION_BLOCK')
    body=s.split('ТВОИ ДЕЙСТВИЯ')[1].strip()
    if 'АТР XOD MAIN ·' in body:
        body,tail=body.split('АТР XOD MAIN ·',1)
        need('АТР XOD' not in tail and tail.strip(),'MAIN_LAST')
    norm=lambda t:' '.join(t.split())
    need(norm(body)==norm('\n\n'.join(invites(d))), 'DISPATCH_MISMATCH')

def cli():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('live',type=Path)
    p.add_argument('--next',type=Path)
    p.add_argument('--actor')
    p.add_argument('--pick')
    p.add_argument('--answer',type=Path)
    p.add_argument('--claim')
    p.add_argument('--evidence')
    p.add_argument('--key')
    a=p.parse_args()
    raw=a.live.read_bytes()
    old=parse(raw.decode())
    new=old
    if a.next:
        new=parse(a.next.read_text(encoding='utf-8'))
        validate_change(old,new,a.actor)
    n,d=new
    if a.answer:
        answer(d,a.answer.read_text(encoding='utf-8'))
    print('read only | base blob',hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest())
    if a.claim:
        need(a.pick and not a.next and not a.answer,'USE_PICK_ONLY')
        print('PROPOSAL ONLY')
        print(preview(old,a.pick,a.claim,a.evidence,a.key))
        return
    if a.pick:
        print('CANDIDATE ONLY',candidate(d,a.pick) or 'NONE')
        return
    print(n,d['route'],d['main'])
    for phase,rows in project(d).items():
        if rows: print(phase,', '.join(r[0] for r in rows))
    print('ТВОИ ДЕЙСТВИЯ\n'+'\n\n'.join(invites(d)))

if __name__=='__main__':
    try:
        cli()
    except (ValueError,IndexError,TypeError,KeyError,OSError) as exc:
        sys.exit('STOP '+str(exc))
