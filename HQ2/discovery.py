"""One cancellable background search. Only public search terms leave the laptop."""
import json,re,threading,learn
from concurrent.futures import ThreadPoolExecutor,as_completed
from urllib.parse import urlsplit
from fastapi import HTTPException
from pydantic import BaseModel,Field
import pilot,research,contacts,gmail_hq as gmail,writing,ranking,employers

lock=threading.RLock()
sessions={}
active=None
class Search(BaseModel):
    mode:str
    query:str=Field(max_length=160)
    goal:int|None=Field(default=None,ge=1,le=500)
    profile:str=Field(max_length=2200)
    account:str=''
    local:bool=False
    days:int=Field(default=7,ge=1,le=30)
def queries(mode,query):
    if mode=="companies":return employers.queries(query)
    terms=[q.strip() for q in re.split(r'\s+OR\s+|[،;]',query,flags=re.I) if q.strip()] or [query]
    if mode=='jobs':
        angles=['Riyadh Saudi Arabia junior jobs','Saudi Arabia graduate jobs site:linkedin.com/jobs/view','Saudi Arabia site:bayt.com','Saudi Arabia site:indeed.com','Riyadh site:jobs.lever.co','Saudi Arabia site:job-boards.greenhouse.io','Saudi Arabia site:jobs.smartrecruiters.com','Riyadh careers site:myworkdayjobs.com','Saudi Arabia careers junior vacancy','Riyadh site:gulftalent.com','Saudi Arabia site:naukrigulf.com','Saudi Arabia site:jobs.sa','Riyadh graduate careers','Jeddah entry level jobs','Dammam junior careers']
    else:raise ValueError('Unknown mode')
    queries=[terms[i%len(terms)]+' '+suffix for i,suffix in enumerate(angles)]
    if len(terms)>1:queries.insert(1,terms[1]+' Riyadh Saudi Arabia junior jobs' if mode=='jobs' else terms[1]+' Riyadh recruitment email')
    if mode=='jobs':
        queries.insert(3,'وظائف حديثي التخرج الرياض محلل نظم OR مطور برمجيات')
        queries.insert(5,'وظائف تقنية حديثي التخرج جدة الدمام نظم المعلومات برمجة')
        queries.insert(7,terms[-1]+' Riyadh Saudi Arabia entry level jobs')
    else:queries.insert(3,'الرياض التوظيف أرسل السيرة الذاتية '+('شركة برمجيات' if not re.search('[أ-ي]',query) else terms[0]))
    return queries

def lead(item,reason):
    host=urlsplit(item['url']).hostname
    title=item['title']
    if not re.search(r'\b(job|jobs|career|careers|hiring|developer|software|analyst|engineer|systems|IT|ERP|oracle|graduate|junior|recruitment|vacancy|application|programmer|technology)\b|وظائف|برمج|توظيف|محلل|تقنية',title,re.I):return None
    if re.search(r'\b(senior|director|manager|help\s*desk|IT support|technical support|service desk)\b|الدعم الفني',title,re.I):return None
    if not re.search(r'Riyadh|Saudi|Jeddah|KSA|Dammam|Khobar|السعودية|الرياض|جدة|الدمام|الخبر',title+' '+item.get('snippet','')+' '+host,re.I) and not host.endswith('.sa'):return None
    if re.search(r'\b\d+ (?:months?|years?) ago',item.get('snippet',''),re.I):return None
    return {'title':title,'source':item['url'],'reason':reason,'host':host}
def inspect(item,req,prior):
    if req.mode=="companies":return employers.inspect(item,req,prior)
    try:
        html=pilot.page(item['url'])
        r=pilot.evidence(item,html,req.mode,req.days)
        if r and not r.get('reason') and req.mode=='jobs' and not r.get('company'):
            r['reason']='Employer not confirmed.'
        if not r:return [],'filtered',None
        if r.get('reason'):
            return [],'unconfirmed',lead(item,r['reason']) if req.mode=='jobs' else None
        rows=verify(item,req,prior,r)
        return rows,'matched' if rows else 'filtered',None
    except Exception:
        return [],'unreadable',lead(item,'Source could not be read.') if req.mode=='jobs' else None

def verify(item,req,prior,r=None):
    if r is None:r=pilot.evidence(item,pilot.page(item['url']),req.mode,req.days)
    if not r or r.get('reason'):return []
    host=urlsplit(item['url']).hostname.removeprefix('www.')
    company=r['company'] or host
    if req.mode=='jobs' and not r['company']:return []
    if req.mode=='companies' and not r['company']:
        title=re.split(r'\s+[|–—-]\s+',r['role'])
        candidates=[x.strip() for x in title if not re.search(r'career|recruit|job|vacanc|توظيف|وظائف|careers|contact us|apply|^home$',x,re.I)]
        if len(candidates)==1 and len(candidates[0])<75:company=candidates[0]
    if req.mode=='companies' and any(host==x or host.endswith('.'+x) for x in ('linkedin.com','indeed.com','bayt.com','glassdoor.com','facebook.com','x.com','instagram.com','youtube.com','tiktok.com','pinterest.com')):return []
    role=r['role'] if req.mode=='jobs' else 'General inquiry'
    if req.mode=='jobs' and re.search(r'\b(manager|senior|director|principal|head of|lead|[5-9]\+? years)\b|مدير|كبير',role,re.I):return []
    if req.mode=='jobs' and re.search(r'\b(?:[4-9]|[1-9]\d)\+?\s*(?:years? of (?:work )?experience|years? experience)\b',r['excerpt'],re.I):return []
    evidence=r['excerpt']
    found=ranking.prioritize(role,writing.matches(req.profile,role+' '+evidence))
    missing=[k for k in writing.skills(evidence) if k not in writing.skills(req.profile)]
    loc=r['location']
    if req.mode=='companies' and not loc and host.endswith('.sa'):loc='Saudi Arabia'
    if req.mode=='companies' and not loc:return []
    if req.mode=='jobs' and not found and not re.search(r'\b(?:software|developer|programmer|systems?|analyst|erp|oracle|integration|IT|information technology|data|database|applications?|digital|technology|computer)\b|برمج|تقنية|نظم|محلل',role,re.I):return []
    size=employers.sizes.get(host,{})
    rank=employers.score(employers.area(loc))+(45 if size else 0)+len(found)
    rows=[]
    for addr in r['contacts'] if req.mode=='companies' else [next((a for a in r['contacts'] if a not in prior),'')]:
        if addr in prior:continue
        key=addr if req.mode=='companies' else '|'.join([company,role,loc]).casefold()
        rows.append(dict(key=key,company=company,role=role,location=loc,source=item['url'],posted=r['posted'],to=addr,
                    days=req.days,evidence=evidence,matched=found,missing=missing,rank=rank,size=size.get('size',''),size_source=size.get('source',''))) 
    return rows
def path(mode):
    return gmail.LOCAL.parent/('career-'+mode+'.json')
def save(mode,job):
    p=path(mode);p.parent.mkdir(parents=True,exist_ok=True)
    temp=p.with_suffix('.tmp')
    temp.write_text(json.dumps({k:v for k,v in job.items() if k!='stop'},ensure_ascii=False),encoding='utf8')
    temp.replace(p)
def get(mode):
    if mode not in ('jobs','companies'):raise HTTPException(400,'Choose jobs or employer emails.')
    if mode not in sessions:
        try:
            job=json.loads(path(mode).read_text(encoding='utf8'))
            if job['running']:job.update(running=False,note='Interrupted. Start a new search to continue.')
        except (OSError,ValueError,KeyError):job=dict(rows=[],running=False,query='',note='',checked=0,goal=None)
        sessions[mode]=job
    return sessions[mode]
def state(mode):
    with lock:
        job=get(mode)
        rows=[r for r in job['rows'] if not r['posted'] or pilot.recent(pilot.date(r['posted']),job.get('days',7))]
        return {**{k:v for k,v in job.items() if k!='stop'},'rows':rows,'busy':bool(active)}
def start(req,automatic=False):
    global active
    if not pilot.public_query(req.query):raise HTTPException(400,'Enter public search terms only, without email addresses or private data.')
    with lock:
        if active:raise HTTPException(409,'Stop the current search first.')
        old=get(req.mode)
        if automatic and old.get('rows'):
            archive=path(req.mode).with_name('career-jobs-previous.json')
            archive.write_text(json.dumps({k:v for k,v in old.items() if k!='stop'},ensure_ascii=False),encoding='utf8')
        prior=set()
        if req.account:
            cur=gmail.account(req.account)
            with contacts.db() as c:
                prior={r[0] for r in c.execute('SELECT address FROM recipients WHERE account=?',(contacts.owner(cur),))}
        job=dict(rows=[],running=True,query=req.query,goal=req.goal,checked=0,stop=threading.Event(),note='Searching public pages…',
                 checked_sent=bool(req.account and contacts.status(cur)['done']),excluded=0,leads=[],unreadable=0,unconfirmed=0,filtered=0,days=req.days,providers=[],queries=0)
        job['automatic']=automatic
        job['previous']=[r['key'] for r in old['rows']] if automatic and req.mode=='jobs' else []
        if automatic:job['saved_rows']=old.get('rows',[])
        active=req.mode
        sessions[req.mode]=job
        threading.Thread(target=run,args=(req,job,prior),daemon=True).start()
    return state(req.mode)
def stop():
    with lock:
        if active:sessions[active]['stop'].set()
    return {'stopping':True}
def run(req,job,prior):
    global active
    seen=set();keys=set(job.pop('previous',[]));failures=0;pool=ThreadPoolExecutor(max_workers=8)
    saved_rows=job.pop('saved_rows',[])
    lead_keys=set()
    seeds,snapshots=employers.seeds(req.query,prior) if req.mode=='companies' else ([],[])
    job['leads']=snapshots
    job['excluded']=0
    job['sources']=[]
    note='Search finished. No more verified matches in the sources checked.'
    try:
        mailbox=gmail.account(req.account) if job['checked_sent'] else None
        key=contacts.owner(mailbox) if mailbox else ''
        terms=queries(req.mode,req.query)
        if req.mode=='companies':terms=learn.order(terms,key)
        batches=[seeds[i:i+12] for i in range(0,len(seeds),12)]
        tasks_to_run=[]
        for ix,q in enumerate(terms):
            if ix<len(batches):tasks_to_run.append(batches[ix])
            tasks_to_run.append(q)
        for q in tasks_to_run:
            if job['stop'].is_set():break
            if failures>=5 and req.mode=='companies' and not isinstance(q,list):continue
            try:
                if isinstance(q,list):
                    provider,items='Employer directory',q
                else:
                    provider,items=research.search(q,24,req.mode=='jobs',local=req.local)
                    job['queries']+=1
                if provider not in job['providers']:job['providers'].append(provider)
            except ValueError as exc:
                failures+=1
                if req.local and not isinstance(exc,research.NoMatches):
                    req.local=False;job['sources'].append('Local engine unavailable; using web search.')
                elif failures>=3 and not seen:
                    note='No usable search results. Check your internet connection or try another query later.'
                    break
                elif failures>=5 and req.mode=='companies':
                    note='Search provider unavailable. Showing directory results only.'
                    if not batches or all(batch[0]['url'] in seen for batch in batches):break
                continue
            before=len(job['rows'])
            tasks=[]
            for item in items:
                if item['url'] in seen:continue
                seen.add(item['url']);tasks.append(pool.submit(inspect,item,req,prior))
            for task in as_completed(tasks):
                if job['stop'].is_set():break
                rows,outcome,candidate=task.result()
                if mailbox:
                    new=[]
                    for r in rows:
                        if r['to'] and pilot.contacted(gmail.account(req.account),r['to']):
                            job['excluded']+=1
                            if req.mode=='jobs':r['to']=''
                            else:continue
                        new.append(r)
                    rows=new
                with lock:
                    if outcome!='matched':job[outcome]+=1
                    if outcome!='unreadable':job['checked']+=1
                    if candidate:
                        lead_key=candidate['host'] if req.mode=='companies' else candidate['source']
                        if lead_key not in lead_keys and lead_key not in keys:
                            lead_keys.add(lead_key)
                            if req.mode=='companies':
                                old=next((x for x in job['leads'] if x['host']==lead_key),None)
                                if old is None:job['leads'].append(candidate)
                                elif old.get('kind')!='snapshot':old.update(candidate)
                            else:job['leads'].append(candidate)
                    for r in rows:
                        if r['key'] in keys:continue
                        keys.add(r['key']);job['rows'].append(r)
                        if req.mode=='companies':job['leads']=[x for x in job['leads'] if x['host']!=r['key']]
                    job['rows'].sort(key=lambda r:-r['rank'])
                    if req.mode=='companies':job['leads'].sort(key=lambda x:-employers.lead_score(x))
            if req.mode=='companies':learn.record(key,q,len(tasks),len(job['rows'])-before)
            with lock:
                if not job.get('automatic'):save(req.mode,job)
            if req.goal and len(job['rows'])>=req.goal:
                job['rows']=job['rows'][:req.goal]
                note='Target reached.';break
        if job['stop'].is_set():note='Stopped. Verified results kept.'
        elif not job['rows'] and job['leads']:note='No new verified addresses. Check the separate leads below.' if req.mode=='companies' else 'No verified jobs. Check the separate leads below.'
    except HTTPException:note='Gmail check interrupted. Reconnect or check your Gmail permissions, then retry.'
    except Exception:note='Search interrupted. Check connectivity and local storage.'
    finally:
        pool.shutdown(wait=False,cancel_futures=True)
        with lock:
            if job.get('automatic'):
                matches=len(job['rows'])
                job['rows'].extend(r for r in saved_rows if not r.get('posted') or pilot.recent(pilot.date(r['posted']),7))
                job['rows'].sort(key=lambda r:-r['rank'])
                note='Weekly search: '+str(matches)+' new results. '+note
            job.update(running=False,note=note);active=None
            try:save(req.mode,job)
            except OSError:job.update(note='Results are available but could not be saved locally.')
