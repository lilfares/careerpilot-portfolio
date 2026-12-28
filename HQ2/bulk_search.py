"""Continuous target-driven company discovery. No mail send actions."""
import collections,re,time,threading
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
from urllib.parse import urlsplit
import employers,research,gmail_hq as gmail

SOCIAL=('linkedin.com','facebook.com','x.com','twitter.com','instagram.com','youtube.com','tiktok.com','pinterest.com')
FREE=('gmail.com','outlook.com','hotmail.com','yahoo.com','live.com','icloud.com','proton.me','protonmail.com','yandex.com')

def query_plan(query,goal,routing=False):
    subject=employers.subject(query)
    c=employers.area(query)
    cities=[c] if c and c!='Saudi Arabia' else ['Riyadh','Jeddah','Dammam','Khobar','Saudi Arabia']
    tech=not subject or employers.uses_directory(query)
    sectors=['software development','ERP implementation','IT consulting','business systems','digital transformation','data analytics','cloud software','fintech','automation','web development','ecommerce','technology startups'] if tech else [subject]
    if not subject:sectors+=['logistics','manufacturing','medical technology','healthcare','construction','engineering','education','retail','finance','hospitality','industrial services','business consulting']
    if subject and subject not in sectors:sectors.insert(0,subject)
    out=[]
    # Alternate sector and query pattern so one narrow source never uses the entire budget.
    for pattern in ('{sector} {city} Saudi Arabia careers contact recruitment','{sector} company {city} Saudi Arabia "send your CV"','{sector} {city} careers HR email','{sector} companies {city} "join our team"','{sector} {city} recruitment careers site:sa','{sector} {city} "إرسال السيرة الذاتية" التوظيف','{sector} {city} official website careers','{sector} {city} job vacancies email'):
        for city in cities:
            for sector in sectors:out.append(pattern.format(sector=sector,city=city))
    if routing:
        contact=[f'{sector} {city} Saudi Arabia official company contact email' for city in cities for sector in sectors]
        mixed=[]
        for i in range(max(len(contact),len(out))):
            if i<len(out):mixed.append(out[i])
            if i<len(contact):mixed.append(contact[i])
        out=mixed
    original=employers.queries(query)
    first=[]
    for i in range(min(10,max(len(original),len(out)))):
        if i<len(out):first.append(out[i])
        if i<len(original):first.append(original[i])
    return list(dict.fromkeys(first+out+original))

def extra_candidates(item):
    # A third-party public page is only a lead: derive domains from explicit recruitment aliases, never copy the email.
    host=employers.domain(item['url'])
    if any(host==x or host.endswith('.'+x) for x in SOCIAL):return []
    raw=item.get('raw_content','')
    if not raw:return []
    if not re.search(r'Riyadh|Saudi|KSA|Jeddah|Dammam|السعودية|الرياض|جدة|الدمام',raw,re.I):return []
    domains={}
    for m in re.finditer(r'(?<![\w.+-])(?:hrd?|careers?|jobs?|recruitment|recruiting|talentacquisition|cv|hiring)(?:[._-][\w.-]+|ksa|saudi|sa)?@([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})\b',raw,re.I):
        domain=m[1].lower().strip('.')
        if domain==host or not employers.official(domain) or any(domain==x or domain.endswith('.'+x) for x in FREE):continue
        u=research.public_link('https://'+domain+'/')
        if u:domains[u]={'url':u,'title':domain,'snippet':'Saudi Arabia recruitment lead; verify the employer site','discovery_source':item['url']}
        if len(domains)>=25:break
    return list(domains.values())

def priority(item):
    text=item.get('title','')+' '+item.get('snippet','')+' '+item.get('url','')
    v=8 if re.search(r'careers?|recruit|توظيف|وظائف|job|join.us|work.with.us',text,re.I) else 0
    if re.search(r'\b(?:hr|careers?|jobs?|recruitment|cv)@',item.get('raw_content',''),re.I):v+=10
    if re.search(r'Riyadh|الرياض',text,re.I):v+=5
    return v

def run(req,job,prior,key,seeds,plan_future,directory_future,save,inspect,lock):
    goal=req.goal or 50
    max_queries=min(240,max(42,goal*4))
    # Preserve quota and bound outstanding work, not the number of completed contacts.
    plan=collections.deque(query_plan(req.query,goal,req.routing))
    candidates=collections.deque()
    queued=set();seen_hosts={};blocked_cache={};accepted=set();routing_domains=set();known_results=set();domain_followups=set()
    pending_q={};pending_p={};qcount=0;failures=0;plan_added=False;directory_added=False
    local_failed=threading.Event();job['query_budget']=max_queries
    tavily_budget=max(6,min(25,(goal+4)//5));job['tavily_budget']=tavily_budget if req.saver else None
    job['tavily_slots']=0;quota_lock=threading.Lock()
    job['discovered']=0;job['search_seconds']=0.0;job['query_errors']=0
    job['sources']=['Target-driven multi-sector search; verified results are streamed.']
    rows=job['rows'];lead_keys={x.get('host') for x in job.get('leads',[])}
    searchpool=ThreadPoolExecutor(max_workers=3);pagepool=ThreadPoolExecutor(max_workers=12)
    def excluded(host):
        if host not in blocked_cache:blocked_cache[host]=employers.company_seen(host,prior)
        return blocked_cache[host]
    def add(items):
        # Prioritize evidence-bearing URLs, but do not accept snippets as proof.
        for item in sorted(items,key=priority,reverse=True):
            if not isinstance(item,dict) or not item.get('url'):continue
            try:host=employers.domain(item['url'])
            except Exception:continue
            if not host or (host in accepted and host not in routing_domains):continue
            if item['url'] in queued:continue
            if not employers.official(host):
                job['filtered']+=1;queued.add(item['url']);continue
            if excluded(host):
                job['excluded']+=1;queued.add(item['url']);continue
            if seen_hosts.get(host,0)>=3:continue
            queued.add(item['url']);seen_hosts[host]=seen_hosts.get(host,0)+1
            candidates.append(item);job['discovered']+=1
    def lookup(q,n):
        t=time.monotonic()
        local=bool((req.google or req.local) and not local_failed.is_set())
        # Saver: reserve at most 6-25 Tavily attempts per run, approximately one in four queries.
        with quota_lock:
            prefer=(not req.saver and n%5!=0) or (req.saver and n%4==1 and job['tavily_slots']<tavily_budget)
            if prefer and req.saver:job['tavily_slots']+=1
        allow=prefer or not req.saver
        serper_first=req.saver and n%4==2
        try:provider,items=research.search(q,20,False,local=req.local and local,google=req.google and local,prefer_tavily=prefer,allow_tavily=allow,prefer_serper=serper_first)
        except ValueError:
            if not local:raise
            local_failed.set();provider,items=research.search(q,20,False,prefer_tavily=prefer,allow_tavily=allow,prefer_serper=serper_first)
        return provider,items,time.monotonic()-t
    def output(item,result):
        found,outcome,lead=result
        host=employers.domain(item['url'])
        if outcome!='matched':job[outcome]=job.get(outcome,0)+1
        if outcome not in ('unreadable','excluded'):job['checked']+=1
        if lead and lead.get('host') not in accepted and lead.get('host') not in lead_keys:
            lead_keys.add(lead.get('host'));job['leads'].append(lead)
        if outcome=='excluded':job['leads']=[x for x in job['leads'] if x.get('host')!=host]
        # Re-query newly discovered public domains for a direct HR channel, not guessed addresses.
        followup_needed=(lead and lead.get('kind') in ('career','routing','location','lead')) or any(r.get('fit')=='routing' for r in found)
        if followup_needed and host not in domain_followups and len(domain_followups)<max(6,min(25,goal//2)) and employers.official(host):
            domain_followups.add(host)
            plan.appendleft('site:'+host+' careers recruitment email "send your CV" Saudi Arabia')
        for r in found:
            domain=r.get('key')
            a=(r.get('to') or '').casefold()
            is_routing=r.get('fit')=='routing'
            upgrade=domain in routing_domains and not is_routing
            if not a or a in prior or excluded(domain) or (domain in accepted and not upgrade) or (a in known_results and not upgrade):continue
            if upgrade:
                old=next((x for x in rows if x.get('key')==domain),None)
                if old:rows.remove(old);known_results.discard(old.get('to','').casefold())
                routing_domains.discard(domain)
            if is_routing:routing_domains.add(domain)
            accepted.add(domain);known_results.add(a);rows.append(r)
            # For a general inbox, retain the official application form if the employer provides one.
            job['leads']=[x for x in job['leads'] if x.get('host')!=domain or (is_routing and x.get('kind') in ('form','career'))]
        rows.sort(key=lambda r:(-r['rank'],bool(r.get('manual')),r.get('company','')))
    last_save=time.monotonic()
    add(seeds)
    if seeds and "Employer directory" not in job["providers"]:job["providers"].append("Employer directory")
    try:
        while not job['stop'].is_set():
            if req.account and gmail.status().get('account')!=req.account:
                job['stop'].set();job['sync_note']='Account changed. Start a new search.';return 'Stopped because Gmail account changed.'
            if len(rows)>=goal:
                del rows[goal:];return 'Target reached.'
            if not plan_added and plan_future.done():
                plan_added=True
                try:additional=plan_future.result()
                except Exception:additional=[]
                existing=set(plan)
                for q in reversed(additional):
                    if q not in existing:plan.appendleft(q)
                if additional:job['sources'].append('Local AI expanded the query plan.')
            if directory_future and not directory_added and directory_future.done():
                directory_added=True
                try:sites=directory_future.result()
                except Exception:sites=[]
                if sites:
                    add(sites);job['sources'].append('Odoo Saudi partner directory.')
            # Keep at most 60 waiting candidate pages and 24 in-flight tasks.
            active_hosts={employers.domain(v['url']) for v in pending_p.values()}
            for _ in range(len(candidates)):
                if not candidates or len(pending_p)>=24:break
                item=candidates.popleft();host=employers.domain(item['url'])
                if host in accepted and host not in routing_domains:continue
                if host in active_hosts:
                    candidates.append(item);continue
                active_hosts.add(host);pending_p[pagepool.submit(inspect,item,req,prior)]=item
            while len(pending_q)<3 and len(candidates)<60 and qcount<max_queries and plan and failures<8:
                query=plan.popleft();qcount+=1
                pending_q[searchpool.submit(lookup,query,qcount)]=query
            job['queue']=len(candidates)+len(pending_p)
            job['note']='Searching until the requested target or query budget is reached.'
            if not pending_p and not pending_q and not candidates:
                if not plan_added or (directory_future and not directory_added):
                    time.sleep(.2);continue
                break
            done,_=wait(list(pending_q)+list(pending_p),timeout=.3,return_when=FIRST_COMPLETED)
            for f in done:
                if f in pending_q:
                    q=pending_q.pop(f);job['queries']+=1
                    try:provider,items,sec=f.result()
                    except Exception:
                        failures+=1;job['query_errors']+=1;continue
                    failures=0;job['search_seconds']+=round(sec,2)
                    if provider not in job['providers']:job['providers'].append(provider)
                    add(items)
                    # Extract only employer domains from dated or third-party leads; each is independently verified.
                    expanded=[]
                    for item in items:expanded+=extra_candidates(item)
                    add(expanded)
                elif f in pending_p:
                    item=pending_p.pop(f)
                    try:result=f.result()
                    except Exception:job['unreadable']+=1;continue
                    with lock:output(item,result)
                    if len(rows)>=goal:break
            if time.monotonic()-last_save>4:
                with lock:
                    if not job.get('automatic'):save(req.mode,job)
                last_save=time.monotonic()
        if job['stop'].is_set():return 'Stopped. Verified results kept.'
        if failures>=8:return 'Search providers unavailable. Verified results kept.'
        return 'Search budget completed: '+str(len(rows))+' verified of '+str(goal)+' requested. Other routes are listed separately.'
    finally:
        searchpool.shutdown(wait=False,cancel_futures=True)
        pagepool.shutdown(wait=False,cancel_futures=True)
