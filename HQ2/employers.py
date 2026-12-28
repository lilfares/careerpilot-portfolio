"""Public employer discovery. A directory or search snippet alone cannot authorize a CV."""
from pathlib import Path
import json,re,time,threading
from urllib.parse import urlsplit,urljoin,unquote
import pilot,research,channels
import mail_dns,ranking,writing

directory=json.loads(Path(__file__).with_name('directory.json').read_text(encoding='utf8'))
sizes={s['domain']:s for s in directory['sizes']}
sites={s['domain']:s for s in directory['sites']}
cache={}
cache_lock=threading.Lock()
CITIES=[('Riyadh',r'riyadh|الرياض'),('Jeddah',r'jeddah|jiddah|جدة'),('Dammam',r'dammam|الدمام'),('Khobar',r'khobar|الخبر'),('Dhahran',r'dhahran|الظهران'),('Makkah',r'makkah|mecca|مكة'),('Medina',r'medina|madinah|المدينة'),('Jubail',r'jubail|الجبيل'),('Taif',r'taif|الطائف'),('Abha',r'abha|أبها'),('Tabuk',r'tabuk|تبوك')]
def area(txt):
    for city,pat in CITIES:
        if re.search(r'(?<!\w)(?:'+pat+r')(?!\w)',txt,re.I):return city
    return 'Saudi Arabia' if re.search(r'Saudi Arabia|\bKSA\b|السعودية|المملكة العربية',txt,re.I) else ''
def score(city):
    return {'Riyadh':400,'Jeddah':300,'Dammam':300}.get(city,150)
def base(host):
    return host.lower().removeprefix('www.')
def domain(url):return base(urlsplit(url).hostname)
def owned(address,host):
    target=base(address.rsplit('@',1)[-1])
    if target in ('com.sa','org.sa','edu.sa','net.sa','gov.sa','co.uk','sa','com','org','net'):return False
    return host==target or host.endswith('.'+target) or target.endswith('.'+host)

RECRUIT=r'career|vacanc|join.?us|join.?our.?team|work.?with.?us|jobs?|recruit|hiring|employment|وظائ|توظيف|انضم|العمل معنا|فرص العمل'
CONTACT=r'contact|about.?us|تواصل|اتصل|من نحن'
TECH=r'software|technology|information systems|digital|web development|app development|ERP|IT solutions|\bIT (?:company|services|consulting|consultancy|firm|provider)\b|cloud|application development|systems integration|programming|تقنية|برمج|التكنولوجيا|التحول الرقمي|نظم المعلومات|تطوير التطبيقات'
EXCLUDED=('blogspot.com','blogger.com','wordpress.com','wikipedia.org','jooble.org','jobsora.com','expat.com','linkedin.com','indeed.com','bayt.com','facebook.com','x.com','instagram.com','youtube.com','t.me','glassdoor.com','google.com','bing.com','pinterest.com','clutch.co','goodfirms.co','tiktok.com','naukrigulf.com','gulftalent.com','jobs.sa','github.com')
def official(host):
    return not any(host==h or host.endswith('.'+h) for h in EXCLUDED)

def subject(query):
    term=re.sub(r'(?i)\b(?:in|at|near|and|or|the|of|for|companies|company|firms?|employers?|business(?:es)?|startups?|small|medium|sized|size|SMEs?|riyadh|jeddah|dammam|khobar|saudi arabia|saudi|ksa)\b|الرياض|جدة|الدمام|الخبر|السعودية|شركات|شركة|في|صغيرة|متوسطة|ناشئة|المملكة العربية',' ',query)
    return ' '.join(re.findall(r'\w+',term))

def uses_directory(query):
    return not subject(query) or bool(re.search(TECH+r'|software|developer|programmer|\bIT\b|tech|تطبيقات|ERP|odoo|oracle|systems',query,re.I))

def queries(query):
    term=subject(query) or 'software development'
    arabic=term if re.search('[أ-ي]',term) else 'البرمجيات وتقنية المعلومات'
    result=[]
    for index,city in enumerate(['Riyadh','Jeddah','Dammam','Saudi Arabia']):
        ar=['الرياض','جدة','الدمام','السعودية'][index]
        result.extend([f'{term} "{city}" careers "send your CV"',f'{term} {city} Saudi careers "hr@"',
                       f'{arabic} {ar} "السيرة الذاتية" التوظيف site:sa'])
        if index==0:
            result.extend([f'{term} {city} site:com.sa careers "jobs@"',f'{term} {city} "send your resume" careers',
                f'{term} {city} Saudi startup careers contact email',f'{term} {city} software company "careers@"',
                f'شركة {arabic} الرياض "أرسل سيرتك" وظائف',f'{term} {city} Saudi company "join us" careers',
                f'{term} "{city}" site:sa "recruitment@"',f'IT software solutions {city} recruitment "cv@"'])
    # Expand the company pool without weakening the CV-address evidence rules.
    for city,loc in [('Riyadh','الرياض'),('Jeddah','جدة'),('Dammam','الدمام'),('Khobar','الخبر'),('Medina','المدينة'),('Saudi Arabia','السعودية')]:
        result.extend([f'{city} software company "send your CV" careers',f'{city} IT solutions careers apply email "join us"',
                       f'{loc} "أرسل سيرتك" شركة تقنية وظائف',f'{city} digital agency website development careers "send your resume"',
                       f'{city} Saudi ERP solutions company "careers" recruitment email',f'{loc} تطوير التطبيقات "السيرة الذاتية" وظائف',
                       f'{city} IT consulting firms careers site:sa "jobs@"',f'{city} software startup "apply by email" careers'])
    # Start with CV instructions rather than broad company lists.
    return list(dict.fromkeys([result[0],result[2],result[6],result[1],result[3],result[7],result[11],result[14]]+result))

def source(url,reason,kind='lead',address='',city='',name='',size='',reference=''):
    return dict(title=name or domain(url),source=url,host=domain(url),reason=reason,kind=kind,
                address=address,location=city,size=size,size_source=reference)

def seeds(query,prior):
    if not uses_directory(query):return [],[]
    candidates=[]
    for site in sites.values():
        if company_seen(site['domain'],prior):continue
        candidates.append(dict(url=site['url'],title=site['company'],snippet=site['city']))
    for site in sizes.values():
        if company_seen(site['domain'],prior):continue
        candidates.append(dict(url='https://'+site['domain']+'/',title=site['company'],snippet=site['city']))
    examples=[]
    for entry in directory['examples']:
        if company_seen(entry['domain'],prior):continue
        row=source(entry['source'],entry['context'],'snapshot',entry['to'],entry['city'],entry['company'])
        row.update(proof=entry['proof'],checked=entry['checked'],sector=entry['sector'],fit=entry['fit'])
        examples.append(row)
    focus=area(query)
    prime={domain(x['source']) for x in examples if x['fit']=='general'}
    candidates.extend(dict(url=x['source'],title=x['title'],snippet=x['location']) for x in examples if x['fit']=='general')
    candidates=list({x['url']:x for x in candidates}.values())
    candidates.sort(key=lambda a:(domain(a['url']) not in prime,-int(area(a['snippet'])==focus),-score(area(a['snippet'])),domain(a['url']) not in sizes))
    return candidates,examples

def read(url):
    with cache_lock:
        item=cache.get(url)
        if item and time.monotonic()-item[0]<900:return item[1]
    p=pilot.Listing()
    p.feed(pilot.page(url));p.close()
    text=' '.join(' '.join(p.text).split())[:110000]
    with cache_lock:
        if len(cache)>=160:cache.pop(next(iter(cache)))
        cache[url]=(time.monotonic(),(p,text))
    return p,text

def child_links(url,page):
    host=domain(url)
    found={}
    for raw,label in page.links[:450]:
        if not raw or raw.startswith(('#','mailto:','tel:')):continue
        try:
            target=research.public_link(urljoin(url,raw))
            if not target or not target.startswith('https://') or domain(target)!=host or target==url:continue
            u=urlsplit(target)
            if u.query or re.search(r'\.(?:pdf|docx?|jpg|png|zip)$',u.path,re.I):continue
            description=label+' '+unquote(u.path)
            rank=0 if re.search(RECRUIT,description,re.I) else 1 if re.search(CONTACT,description,re.I) else 3
            if rank<2:found[target]=rank
        except ValueError:continue
    return sorted(found,key=lambda s:(found[s],len(s)))[:3]

EMAIL=r'(?<![\w.+-])[A-Za-z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,63}\b'
def company_seen(host,prior):
    return any(owned(a,host) for a in prior)

def published(url,p,txt):
    host=domain(url)
    headline=unquote(urlsplit(url).path)+' '+p.meta.get('og:title','')
    career=bool(re.search(RECRUIT,headline,re.I))
    roles=career or bool(re.search(RECRUIT,txt[:1200],re.I))
    emails={}
    def add(addr,left,link=False):
        a=addr.lower()
        name=a.split('@')[0]
        if len(a)>254 or not owned(a,host):return
        rank=channels.match(name,left,career,link)
        if rank is None or (a in emails and rank>=emails[a][0]):return
        cue=channels.explicit(left) or channels.LABEL.search(left)
        proof=(cue.group().strip() if cue else 'Careers page · email link' if rank==0 else '')
        emails[a]=(rank,(proof+' '+a).strip() if rank<2 else '')
    for m in re.finditer(EMAIL,txt):
        add(m[0],txt[max(0,m.start()-125):m.start()])
    for href,label in p.links:
        if not href.lower().startswith('mailto:'):continue
        address=unquote(href[7:].split('?')[0])
        if re.fullmatch(EMAIL,address):add(address,label.strip(),True)
    return emails,roles

def extracted(item):
    # Only source text supplied by Tavily, never its answer or search snippet.
    raw=item.get('raw_content')
    if not isinstance(raw,str) or len(raw.strip())<100:return None
    p=pilot.Listing()
    p.meta['og:title']=item.get('title','')
    p.links=[(url,label) for label,url in re.findall(r'\[([^\]\n]{1,250})\]\(((?:https?://|mailto:)[^\s)]+)\)',raw)]
    p.form=False
    clean=' '.join(raw.split())[:90000]
    return p,clean

def inspect(item,req,prior):
    url=item['url']
    host=domain(url)
    if not official(host):return [],'filtered',None
    # Advice and multi-company lists are discovery sources, not employer recruitment evidence.
    if re.search(r'job application email.*(?:tips|guide|example)|(?:top|list of)\s+(?:\d+\s+)?(?:companies|recruitment companies)|(?:دليل شركات|نموذج رسالة|طريقة إرسال السيرة)|career.hub|sample resume',item.get('title','')+' '+url,re.I):
        return [],'filtered',None
    if company_seen(host,prior):return [],'excluded',None
    detail=sizes.get(host,{})
    site=sites.get(host,{})
    size=detail.get('size','')
    ref=detail.get('source','')
    label=detail.get('company') or site.get('company') or host
    city=''
    known=detail.get('city') or site.get('city') or ''
    issue=''
    office=''
    if not known and not host.endswith('.sa') and not area(item.get('snippet','')+' '+item['title']+' '+item.get('raw_content','')[:12000]):return [],'filtered',None
    if not uses_directory(req.query) and not detail and not re.search(TECH,item['title']+' '+item.get('snippet',''),re.I):return [],'filtered',None
    known_contact=next((e for e in directory['examples'] if e['source']==url and e['fit']=='general'),None)
    broad=not subject(req.query)
    queue=[url];visited=set();addresses={};best='';mode='lead';readable=False;relevant=bool(detail or known_contact or broad)
    extracted_urls=set()
    exclusive_application=False
    while queue and len(visited)<(5 if req.routing else 4):
        u=queue.pop(0)
        if u in visited:continue
        visited.add(u)
        try:
            remote=extracted(item) if u==url else None
            if remote:
                page,txt=remote;extracted_urls.add(u)
            else:page,txt=read(u)
        except Exception:
            if u==url and not queue:
                queue.extend([v for v in ("https://"+host+"/careers","https://"+host+"/contact","https://"+host+"/") if v not in visited])
            continue
        readable=True
        exclusive_application=exclusive_application or bool(re.search(r'apply (?:only|exclusively) (?:through|via)|applications? (?:will not|are not) (?:be )?accepted by email|التقديم (?:فقط|حصرا) (?:عبر|من خلال)',txt,re.I))
        observed=area(txt)
        career_page=bool(re.search(RECRUIT,unquote(urlsplit(u).path)+' '+page.meta.get('og:title',''),re.I))
        location=channels.location(txt,observed,host,career_page,known and observed==known)
        if location and (not city or city=='Saudi Arabia'):
            city=location
            office=u
        issue=issue or channels.needs_review(txt,host)
        relevant=relevant or bool(re.search(TECH,txt+' '+page.meta.get('og:title',''),re.I))
        if label==host:
            brand=page.meta.get('og:site_name','')
            if brand and len(brand)<80:label=brand
        emails,careers=published(u,page,txt)
        for addr,(rank,proof) in emails.items():
            if addr not in addresses or rank<addresses[addr][0]:addresses[addr]=(rank,proof,u,txt)
        if careers and (not best or page.form):
            best=u
            mode='form' if page.form else 'career'
        if any(v[0]<2 and a not in prior for a,v in addresses.items()) and city and relevant:break
        if u in extracted_urls and not any(v[0]<2 for v in addresses.values()):
            try:
                real,real_text=read(u)
                actual,career_found=published(u,real,real_text)
                for addr,(rank,proof) in actual.items():
                    if addr not in addresses or rank<addresses[addr][0]:addresses[addr]=(rank,proof,u,real_text)
                if actual:
                    page,txt=real,real_text;extracted_urls.discard(u)
                    observed=area(txt);loc=channels.location(txt,observed,host,career_page,known and observed==known)
                    if loc and (not city or city=='Saudi Arabia'):city=loc;office=u
                    relevant=relevant or bool(re.search(TECH,txt,re.I))
            except Exception:pass
        for child in child_links(u,page):
            if child not in queue and child not in visited:queue.append(child)
        if u==url and not any(v[0]<2 for v in addresses.values()):
            root='https://'+urlsplit(url).hostname
            paths=['/contact','/contact-us','/contactus','/'] if req.routing else ['/careers','/contact']
            if not queue or req.routing:
                for path in paths:
                    candidate=root+path
                    if candidate not in visited and candidate not in queue:queue.append(candidate)
    if not readable:return [],'unreadable',source(url,'The site did not return a readable public page. No address verified.','lead','',city,label,size,ref)
    if not relevant:return [],'filtered',None
    if issue and not city:return [],'filtered',None
    if not city:
        if not any(v[0]<2 for v in addresses.values()):return [],'filtered',None
        return [],'unconfirmed',source(url,'No Saudi office confirmed. Not counted.','location','','',label,size,ref)
    if re.search(r'\b(?:[5-9]\d\d|[1-9]\d{3,})\+?\s+employees\b',txt,re.I):return [],'filtered',None
    new=[(a,v) for a,v in addresses.items() if a not in prior and v[0]<2]
    if new:
        addr,(rank,proof,link,txt)=sorted(new,key=lambda e:e[1][0])[0]
        entry=next((e for e in directory['examples'] if e['domain']==host and e['to']==addr),None)
        if entry and entry['fit']=='general' and entry.get('requirements') and not re.search(entry['requirements'],txt,re.I):
            return [],'unconfirmed',source(link,'Application instructions changed. Check this page before applying.','review',addr,city,label,size,ref)
        if issue or (entry and entry['fit']!='general'):
            reason=entry['context'] if entry and entry['fit']!='general' else issue
            return [],'unconfirmed',source(link,reason,'review',addr,city,label,size,ref)
        evidence=research.clean(txt,1400)
        dns_status=mail_dns.status(addr.rsplit('@',1)[-1])
        if dns_status=='invalid':
            return [],'unconfirmed',source(link,'Published address has no usable DNS mail route. Do not send.','review',addr,city,label,size,ref)
        matched=ranking.prioritize('General inquiry',writing.matches(req.profile,txt[:14000]))
        row=dict(key=host,company=label,role='General inquiry',location=city,source=link,posted='',to=addr,
                 proof=proof,days=req.days,evidence=evidence,matched=matched,missing=[],rank=score(city)+(45 if size else 0)+len(matched)*5+(25 if re.search(TECH,txt,re.I) else 0),
                 size=size,size_source=ref,checked=int(time.time()),prior_company=False,office=office,scope='Office location · not a job location',mail_dns=dns_status,source_verified_by='Tavily public-page extract' if link in extracted_urls else 'Employer page')
        if entry:
            row.update(context=entry['context'],sector=entry['sector'],fit=entry['fit'],manual=entry.get('manual',False))
            if entry['fit']!='general':row['rank']-=200
        else:
            row['context']='CV submissions invited. Ask about junior roles.' if rank==1 else 'Recruitment inbox. Ask about junior openings before assuming a vacancy.'
            row['sector']=''
            if re.search(r'portfolio|معرض الأعمال',proof,re.I):row['context']='Include a portfolio with your CV. Confirm the office and role.'
            row['fit']='general'
        row['channel']='CV instructions' if rank==1 or channels.explicit(proof.rsplit(addr,1)[0]) else 'Careers inbox'
        return [row],'matched',None
    already=any(a in prior for a,v in addresses.items() if v[0]<2)
    if already:return [],'excluded',None
    route=next(((a,v) for a,v in addresses.items() if v[0]==2 and a not in prior),None)
    # A published general corporate inbox is not HR. Keep it review-only and never bulk-select it.
    if route and req.routing:
        a,v=route
        txt=v[3];dns_status=mail_dns.status(a.rsplit('@',1)[-1])
        only_form=bool(re.search(r'apply (?:only|exclusively) (?:through|via)|applications? (?:will not|are not) (?:be )?accepted by email|التقديم (?:فقط|حصرا) (?:عبر|من خلال)',txt,re.I))
        if dns_status!='invalid' and not only_form and not exclusive_application and not channels.needs_review(txt,host):
            row=dict(key=host,company=label,role='General inquiry',location=city,source=v[2],posted='',to=a,
                proof='Public company inbox; not a recruitment address',days=req.days,evidence=research.clean(txt,1400),matched=[],missing=[],
                rank=score(city)-180,size=size,size_source=ref,checked=int(time.time()),prior_company=False,office=office,
                scope='Office location · not a vacancy',mail_dns=dns_status,source_verified_by='Tavily public-page extract' if v[2] in extracted_urls else 'Employer page',
                context='General company inbox, not HR. Review manually and ask for the appropriate recruitment channel before sharing your CV.',
                sector='',fit='routing',manual=True,channel='General inbox · review only')
            lead=source(best,'Official application form/careers page. Prefer its instructions.','form' if mode=='form' else 'career','',city,label,size,ref) if best else None
            return [row],'matched',lead
    if mode=='form':return [],'unconfirmed',source(best,'Career page with a form. Check the application instructions.','form','',city,label,size,ref)
    if route:
        a,v=route
        return [],'unconfirmed',source(v[2],'General inbox only. Ask for the HR contact before sharing your CV.','routing',a,city,label,size,ref)
    if best:return [],'unconfirmed',source(best,'Careers page found. It did not publish an application address.','career','',city,label,size,ref)
    return [],'unconfirmed',source(url,'No public recruitment address found.','lead','',city,label,size,ref)

def lead_score(item):
    if item.get('kind')=='snapshot':return 1000+score(item.get('location',''))+(0 if item.get('fit')=='general' else -200)
    return (score(item.get('location',''))+int(bool(item.get('size')))*45+
             {'snapshot':25,'form':20,'career':15,'routing':10}.get(item.get('kind'),0))
