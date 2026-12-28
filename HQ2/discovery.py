"""One cancellable background search. Only public search terms leave the laptop."""
import json,re,threading,learn
from concurrent.futures import ThreadPoolExecutor,as_completed
from urllib.parse import urlsplit
from fastapi import HTTPException
from pydantic import BaseModel,Field
import pilot,postings,research,contacts,gmail_hq as gmail,writing,ranking,employers
import search_plan,partner_directory,time,bulk_search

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
    google:bool=False
    days:int=Field(default=7,ge=1,le=30)
    routing:bool=False
    saver:bool=True
def queries(mode,query):
    if mode=="companies":return employers.queries(query)
    query=re.sub(r'\bengeneer\b','engineer',query,flags=re.I)
    terms=[q.strip() for q in re.split(r'\s+OR\s+|[،;]',query,flags=re.I) if q.strip()] or [query]
    if mode=='jobs':
        angles=['Riyadh Saudi Arabia junior jobs','Saudi Arabia graduate jobs site:linkedin.com/jobs/view','Saudi Arabia site:bayt.com','Saudi Arabia site:indeed.com','Riyadh site:jobs.lever.co','Saudi Arabia site:job-boards.greenhouse.io','Saudi Arabia site:jobs.smartrecruiters.com','Riyadh careers site:myworkdayjobs.com','Saudi Arabia careers junior vacancy','Riyadh site:gulftalent.com','Saudi Arabia site:naukrigulf.com','Saudi Arabia site:jobs.sa','Riyadh graduate careers','Jeddah entry level jobs','Dammam junior careers']
    else:raise ValueError('Unknown mode')
    queries=[terms[i%len(terms)]+' '+suffix for i,suffix in enumerate(angles)]
    if len(terms)>1:queries.insert(1,terms[1]+' Riyadh Saudi Arabia junior jobs' if mode=='jobs' else terms[1]+' Riyadh recruitment email')
    if mode=='jobs':
        queries.insert(2,terms[0]+' Riyadh Saudi Arabia site:linkedin.com/jobs/view')
        queries.insert(3,terms[-1]+' Saudi Arabia site:jobs.smartrecruiters.com')
        queries.insert(4,'محلل نظم المعلومات الرياض حديثي التخرج التقديم')
        queries.insert(5,'مطور برمجيات مبتدئ السعودية التقديم')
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
    if postings.reject(item,req.days):return [],'filtered',None
    try:
        html=pilot.page(item['url'])
        r=pilot.evidence(item,html,req.mode,req.days)
        if r and not r.get('reason') and req.mode=='jobs' and not r.get('company'):
            r['reason']='Employer not confirmed.'
        if not r:return [],'filtered',None
        if r.get('reason'):
            return [],'unconfirmed',lead(item,r['reason']) if postings.direct(item['url']) and postings.ROLE.search(item['title']) and 'Multiple' not in r['reason'] else None
        rows=verify(item,req,prior,r)
        return rows,'matched' if rows else 'filtered',None
    except Exception:
        return [],'unreadable',None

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
    if req.mode=='jobs' and not postings.fit(role,r.get('requirements',r['excerpt'])):return []
    if req.mode=='jobs' and not re.search(r'\b(?:entry.level|fresh graduate|graduate|junior|trainee|intern|associate|0\s*[-–to ]+\s*[12]|[012]\s*\+?\s*years?)\b|حديث[ي ]|مبتدئ|لا تتطلب خبرة|بدون خبرة|خريج|تدريب|[٠0]\s*(?:إلى|الى|[-–])\s*(?:سنة|[١1])',role+' '+r['excerpt'],re.I):
        r['level']='Experience not stated. Confirm the level before applying.'
    evidence=r['excerpt']
    found=ranking.prioritize(role,writing.matches(req.profile,role+' '+evidence))
    missing=[k for k in writing.skills(evidence) if k not in writing.skills(req.profile)]
    loc=r['location']
    if req.mode=='companies' and not loc and host.endswith('.sa'):loc='Saudi Arabia'
    if req.mode=='companies' and not loc:return []

    size=employers.sizes.get(host,{})
    rank=employers.score(employers.area(loc))+(45 if size else 0)+len(found)
    rows=[]
    for addr in r['contacts'] if req.mode=='companies' else [next((a for a in r['contacts'] if a not in prior),'')]:
        if addr in prior:continue
        key=addr if req.mode=='companies' else '|'.join([company,role,loc]).casefold()
        rows.append(dict(context=r.get('level',''),scope=r.get('scope',''),key=key,company=company,role=role,location=loc,source=item['url'],posted=r['posted'],to=addr,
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
        result={**{k:v for k,v in job.items() if k!='stop'},'rows':rows,'busy':bool(active)}
        if job.get('query') and not job.get('revision') and not job.get('running'):
            result.update(rows=[],leads=[],note='Run Search again to check saved results under the new rules.',checked_sent=False,checked=0,excluded=0,filtered=0,unreadable=0,unconfirmed=0,providers=[],sources=[])
        return result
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
            # Local account identity is available even if a token refresh is failing.
            with gmail.lock:
                if not gmail.session or req.account!=gmail.session['session_id']:raise HTTPException(409,'Reconnect Gmail or refresh the dashboard.')
                cur={'email':gmail.session['email']}
            with contacts.db() as c:
                prior={r[0] for r in c.execute('SELECT address FROM recipients WHERE account=?',(contacts.owner(cur),))}
        if not req.account:
            # Local single-account history is safe for filtering; send still requires live Gmail checks.
            try:
                with contacts.db() as c:
                    owners=c.execute('SELECT DISTINCT account FROM recipients LIMIT 2').fetchall()
                    if len(owners)==1:prior={r[0] for r in c.execute('SELECT address FROM recipients WHERE account=?',(owners[0][0],))}
            except (OSError,contacts.sqlite3.Error):pass
        job=dict(rows=[],running=True,query=req.query,goal=req.goal,checked=0,stop=threading.Event(),note='Searching public pages…',
                 checked_sent=False,local_count=len(prior),sync_note='',excluded=0,leads=[],unreadable=0,unconfirmed=0,filtered=0,days=req.days,providers=[],queries=0)
        job['revision']=5
        if req.mode=='companies':
            _,job['leads']=employers.seeds(req.query,prior)
            job['leads'].sort(key=lambda x:-employers.lead_score(x))
            job['fallback']=not employers.subject(req.query)
            job['note']='Checking saved employer pages first.'
        job['automatic']=automatic
        job['previous']=[r['key'] for r in old['rows']] if automatic and req.mode=='jobs' else []
        if automatic:job['saved_rows']=old.get('rows',[]) if old.get('revision') else []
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
    search_pool=ThreadPoolExecutor(max_workers=2)
    planner_pool=ThreadPoolExecutor(max_workers=2)
    plan_future=planner_pool.submit(search_plan.plan,req.query,req.mode)
    directory_future=planner_pool.submit(partner_directory.discover,req.query) if req.mode=='companies' and employers.uses_directory(req.query) else None
    directory_added=False
    local_failed=threading.Event()
    prefetched={}; planned=False
    job['search_seconds']=0.0;job['query_errors']=0
    job_lookup_count=0
    job_lookup_lock=threading.Lock()
    def lookup(q):
        nonlocal job_lookup_count
        with job_lookup_lock:
            job_lookup_count+=1;n=job_lookup_count
        allow=not req.saver or (n<=20 and n%4==1)
        t=time.monotonic();fallback=''
        use_local=bool((req.google or req.local) and not local_failed.is_set())
        try:
            provider,items=research.search(q,12 if (req.goal or 20)<=20 else 20,req.mode=='jobs',google=req.google and use_local,local=req.local and use_local,days=req.days,prefer_tavily=allow,allow_tavily=allow,prefer_serper=n%4==2)
        except ValueError:
            if not use_local:raise
            local_failed.set()
            fallback='Local search unavailable; switched to web search.'
            provider,items=research.search(q,12 if (req.goal or 20)<=20 else 20,req.mode=='jobs',days=req.days,prefer_tavily=allow,allow_tavily=allow,prefer_serper=n%4==2)
        return provider,items,time.monotonic()-t,fallback
    def refill(remaining):
        for candidate in remaining:
            if len(prefetched)>=2:break
            if isinstance(candidate,str) and candidate not in prefetched:
                prefetched[candidate]=search_pool.submit(lookup,candidate)
    saved_rows=job.pop('saved_rows',[])
    lead_keys=set()
    seeds,snapshots=employers.seeds(req.query,prior) if req.mode=='companies' else ([],[])
    job['leads']=sorted(snapshots,key=lambda x:-employers.lead_score(x))
    job['excluded']=0
    job['sources']=[]
    note='Search finished. No more verified matches in the sources checked.'
    try:
        key=''
        if req.account:
            try:
                mailbox=gmail.account(req.account)
                key=contacts.owner(mailbox)
                stamp=contacts.recent_index(mailbox)
                with contacts.db() as c:
                    prior.update(r[0] for r in c.execute('SELECT address FROM recipients WHERE account=?',(key,)))
                job['checked_sent']=True
                job['local_count']=len(prior)
                job['sync_stamp']=stamp
                job['leads']=[x for x in job['leads'] if not employers.company_seen(x['host'],prior)]
            except HTTPException as exc:
                job['sync_note']='Using local history only. '+exc.detail
            except (OSError,ValueError,KeyError,contacts.sqlite3.Error):
                job['sync_note']='Recent Gmail history unavailable. Local matches only; live check required before sending.'
        if req.mode=='companies':
            note=bulk_search.run(req,job,prior,key,seeds,plan_future,directory_future,save,inspect,lock)
            return
        terms=queries(req.mode,req.query)
        if req.mode=='jobs':terms=[q+' after:'+postings.cutoff(req.days) for q in terms]
        if req.mode=='companies':
            # Put the best CV/HR searches first and limit low-yield repeats for small requests.
            terms=terms[:4]+learn.order(terms[4:],key)
            # Add broader discovery angles before exhausting narrow CV queries.
            term=employers.subject(req.query) or 'software development'
            city=employers.area(req.query) or 'Riyadh'
            extra=[f'{term} companies {city} official website careers',f'{term} vendors {city} Saudi Arabia',f'{term} startups {city} hiring',f'{city} ERP implementation software partners careers',f'شركات تقنية في {city} التوظيف']
            if employers.uses_directory(req.query):terms=terms[:3]+extra+terms[3:]
            terms=list(dict.fromkeys(terms))
            budget=min(len(terms),max(12,min(40,((req.goal or 20)+4)//5+9)))
            if len(terms)>budget:
                terms=terms[:budget]
                note='First search pass complete. No more matches in the pages checked.'
            seeds=[item for item in seeds if not employers.company_seen(employers.domain(item['url']),prior)]
            if not job.get('fallback'):job['sources'].append('Employer pages and web search.')
            if seeds:
                batch_size=max(8,min(12,req.goal or 12))
                # Don’t wait for DDGS to check the primary employer directory.
                batches=[seeds[i:i+batch_size] for i in range(0,len(seeds),batch_size)]
        if req.mode!='companies' or not seeds:batches=[]
        tasks_to_run=[]
        for ix,q in enumerate(terms):
            if ix<len(batches):tasks_to_run.append(batches[ix])
            tasks_to_run.append(q)
        if req.mode=='companies' and batches:
            tasks_to_run.extend(batches[len(terms):])
        refill(tasks_to_run)
        for ix,q in enumerate(tasks_to_run):
            if job['stop'].is_set():break
            if not planned and plan_future.done():
                planned=True
                proposed=plan_future.result()
                existing={x.casefold() for x in tasks_to_run if isinstance(x,str)}
                additions=[x+(' after:'+postings.cutoff(req.days) if req.mode=='jobs' else '') for x in proposed if x.casefold() not in existing]
                if additions:
                    tasks_to_run[ix+1:ix+1]=additions
                    job['sources'].append('Local AI expanded the search plan.')
            if directory_future and not directory_added and directory_future.done():
                directory_added=True
                websites=directory_future.result()
                if websites:
                    tasks_to_run[ix+1:ix+1]=[websites]
                    job['sources'].append('Odoo Saudi partner directory (company websites only).')
            if failures>=5 and not isinstance(q,list):continue
            try:
                if isinstance(q,list):
                    provider,items='Employer directory',q
                else:
                    future=prefetched.pop(q,None) or search_pool.submit(lookup,q)
                    refill(tasks_to_run[ix+1:])
                    provider,items,duration,fallback=future.result()
                    job['search_seconds']+=round(duration,2)
                    if fallback and fallback not in job['sources']:job['sources'].append(fallback)
                    job['queries']+=1
                if provider not in job['providers']:job['providers'].append(provider)
                if not isinstance(q,list):failures=0
            except ValueError as exc:
                if isinstance(exc,research.NoMatches):
                    job['queries']+=1
                    continue
                failures+=1;job['query_errors']+=1
                if failures>=3:
                    note='Web search stopped responding. Available employer pages will still be checked.'
                    failures=5
                continue
            before=len(job['rows'])
            tasks=[]
            task_hosts={}
            for item in items:
                if item['url'] in seen:continue
                if req.mode=='companies' and (employers.domain(item['url']) in keys or not employers.official(employers.domain(item['url']))):
                    job['filtered']+=1;seen.add(item['url']);continue
                if req.mode=='jobs' and postings.reject(item,req.days):
                    seen.add(item['url']);job['filtered']+=1
                    continue
                seen.add(item['url']);tasks.append(pool.submit(inspect,item,req,prior))
                task_hosts[tasks[-1]]=employers.domain(item['url'])
            for task in as_completed(tasks):
                if job['stop'].is_set():break
                try:rows,outcome,candidate=task.result()
                except Exception:
                    job['unreadable']+=1
                    continue
                if req.account and gmail.status()['account']!=req.account:
                    job['stop'].set();job['sync_note']='Account changed. Start a new search.';break
                rows=[r for r in rows if not r.get('to') or r['to'] not in prior]
                with lock:
                    if outcome!='matched':job[outcome]+=1
                    if outcome!='unreadable' and outcome!='excluded':job['checked']+=1
                    if outcome=='excluded' and req.mode=='companies':
                        host=task_hosts[task]
                        if host:job['leads']=[x for x in job['leads'] if x['host']!=host]
                    if candidate:
                        lead_key=candidate['host'] if req.mode=='companies' else candidate['source']
                        if lead_key not in lead_keys and lead_key not in keys:
                            lead_keys.add(lead_key)
                            if req.mode=='companies':
                                old=next((x for x in job['leads'] if x['host']==lead_key),None)
                                if old is None:job['leads'].append(candidate)
                                elif old.get('kind')!='snapshot':old.update(candidate)
                                elif outcome=='unreadable':old['reason']+=' · Live page unavailable. Use the source link to check.'
                                elif candidate.get('kind') in ('form','career','routing','review','location'):old.update(candidate)
                            elif len(job['leads'])<10:job['leads'].append(candidate)
                    if req.mode=='companies' and outcome=='filtered':
                        host=task_hosts[task]
                        for entry in job['leads']:
                            if entry.get('kind')=='snapshot' and entry['host']==host:
                                entry['reason']='Could not reconfirm the employer or office. Check the source first.'
                    for r in rows:
                        if r['key'] in keys:continue
                        keys.add(r['key']);job['rows'].append(r)
                        if req.mode=='companies':job['leads']=[x for x in job['leads'] if x['host']!=r['key']]
                    job['rows'].sort(key=lambda r:(-r['rank'],bool(r.get('manual')),r.get('company','')))
                    if req.mode=='companies':job['leads'].sort(key=lambda x:-employers.lead_score(x))
            if failures<5:refill(tasks_to_run[ix+1:])
            if req.mode=='companies':learn.record(key,q,len(tasks),len(job['rows'])-before)
            with lock:
                if not job.get('automatic'):save(req.mode,job)
            if req.goal and len(job['rows'])>=req.goal:
                job['rows']=job['rows'][:req.goal]
                note='Target reached.';break
        if job['stop'].is_set():note='Stopped. Verified results kept.'
        elif failures>=5 and req.mode=='jobs':note='Search provider stopped responding. Results already checked are shown.'
        elif not job['rows'] and job['leads']:
            if req.mode=='companies':
                note='No live matches. '+('The employer pages below still need confirmation.' if any(x.get('kind')=='snapshot' for x in job['leads']) else 'See other application routes below.')
            else:note='No verified jobs. Check the separate leads below.'
    except HTTPException as exc:note='Search paused: '+exc.detail
    except Exception:note='Search interrupted. Verified results already found were kept.'
    finally:
        pool.shutdown(wait=False,cancel_futures=True)
        search_pool.shutdown(wait=False,cancel_futures=True)
        planner_pool.shutdown(wait=False,cancel_futures=True)
        with lock:
            if job.get('automatic'):
                matches=len(job['rows'])
                job['rows'].extend(r for r in saved_rows if not r.get('posted') or pilot.recent(pilot.date(r['posted']),7))
                job['rows'].sort(key=lambda r:-r['rank'])
                note='Weekly search: '+str(matches)+' new results. '+note
            job.update(running=False,note=note);active=None
            try:save(req.mode,job)
            except OSError:job.update(note='Results are available but could not be saved locally.')

class Recheck(BaseModel):
    account:str=Field(max_length=80)
    host:str=Field(max_length=180)
    profile:str=Field(max_length=2200)
def recheck(req):
    with gmail.lock:
        if not gmail.session or gmail.session['session_id']!=req.account:raise HTTPException(409,'Refresh the Gmail connection first.')
        current={'email':gmail.session['email']}
    entry=next((s for s in employers.directory['examples'] if s['domain']==req.host),None)
    if not entry:raise HTTPException(404,'No published address for that employer.')
    with contacts.db() as c:
        prior={r[0] for r in c.execute('SELECT address FROM recipients WHERE account=?',(contacts.owner(current),))}
    if employers.company_seen(req.host,prior):
        raise HTTPException(409,'This company was already contacted. See Follow-ups for alternatives.')
    if entry['fit']!='general':raise HTTPException(409,'This is not a confirmed junior contact. Check the role and location first.')
    url=entry['source']
    try:
        p=pilot.Listing()
        p.feed(pilot.page(url));p.close()
        txt=' '.join(' '.join(p.text).split())
        addresses,_=employers.published(url,p,txt)
        if employers.channels.needs_review(txt,req.host):raise HTTPException(409,'Role or country needs manual review. Nothing was queued.')
        if employers.area(txt) not in (entry['city'],'Saudi Arabia'):
            raise HTTPException(409,'Could not verify the Saudi location. Nothing was queued.')
        if entry['to'] not in addresses or addresses[entry['to']][0]>=2:
            raise HTTPException(409,'The employer page no longer confirms this address. Not queued.')
    except HTTPException:raise
    except Exception:raise HTTPException(502,'Could not read the original employer page. Nothing was queued.')
    pending=''
    try:
        current=gmail.account(req.account)
        contacted=pilot.contacted(current,entry['to'])
    except HTTPException as exc:
        if exc.status_code==409:raise
        pending='Employer page verified. Gmail check pending: '+str(exc.detail)+' Sending requires a successful Sent check.'
        contacted=False
    if contacted:raise HTTPException(409,'Already in Sent. This address was not queued.')
    if gmail.status()['account']!=req.account:raise HTTPException(409,'Account changed.')
    evidence=research.clean(txt,1400)
    matched=[]
    return dict(key=req.host,company=entry['company'],role='General inquiry',location=entry['city'],to=entry['to'],
         source=url,posted='',days=7,evidence=evidence,matched=matched,missing=[],proof=addresses[entry['to']][1],
         context=entry['context'],sector=entry['sector'],fit=entry['fit'],manual=entry.get('manual',False),pending=pending,scope='Office location · not a vacancy')
