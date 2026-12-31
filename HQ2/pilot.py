"""Local CareerPilot. Only public queries and bounded HTTPS page reads leave this machine.
Gmail operations use the connected account and a one-use preview. No code in a listing runs.
"""
from datetime import datetime, timedelta, timezone
import http.client,ipaddress,json,re,socket,ssl,time,threading
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from urllib.parse import urlsplit,quote,unquote,parse_qsl,urlencode
from fastapi import APIRouter,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel,Field
import research,gmail_hq as gmail
import contacts as history
import csv_contacts
from upload_data import Upload,unpack

router=APIRouter(prefix='/api/pilot')
riyadh=timezone(timedelta(hours=3))
MAX_BYTES=1200000
def now():
    return datetime.now(riyadh)
def safe_ip(ip):
    addr=ipaddress.ip_address(ip)
    return addr.is_global and not addr.is_multicast and not addr.is_reserved and not addr.is_loopback and not addr.is_link_local and not addr.is_unspecified and not getattr(addr,'ipv4_mapped',None) and not getattr(addr,'is_site_local',False)

def page(url, hops=0):
    """No redirects, proxies, cookies, JS or arbitrary ports. Check and pin the resolved IP."""
    u=urlsplit(url)
    if research.public_link(url)!=url or u.scheme!='https' or not u.hostname or len(u.hostname)>250:
        raise ValueError()
    host=u.hostname
    params=parse_qsl(u.query,max_num_fields=16)
    fields={'id','jobid','job_id','jk','gh_jid','job','jobid','postingid','jobreqid','requisitionid','jobkey','job_id','vacancyid'}
    usable=[(k,v) for k,v in params if k.lower() in fields and re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',v)]
    if u.query and not usable and not u.path.strip('/'):raise ValueError()
    path=quote(u.path,safe="/%:@-._~")+('?' + urlencode(usable) if usable else '')
    if not all(re.fullmatch('[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',v) for v in host.split('.')):
        raise ValueError()
    answers=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
    if not answers or not all(safe_ip(a[4][0]) for a in answers):raise ValueError()
    ip=next((x[4][0] for x in answers if x[0]==socket.AF_INET),answers[0][4][0])
    context=ssl.create_default_context()
    conn=http.client.HTTPSConnection(host,timeout=5,context=context)
    conn._create_connection=lambda address,timeout,source: socket.create_connection((ip,443),timeout,source)
    try:
        conn.request('GET',path,headers={'User-Agent':'CareerPilot/1.0 (personal job search)','Accept':'text/html','Accept-Encoding':'identity'})
        r=conn.getresponse()
        if r.status in (301,302,303,307,308) and hops<2:
            from urllib.parse import urljoin
            dest=research.public_link(urljoin(url,r.getheader('Location','')))
            if not dest or not dest.startswith('https://') or urlsplit(dest).hostname.removeprefix('www.')!=host.removeprefix('www.') or dest==url:
                raise ValueError()
            return page(dest,hops+1)
        if r.status!=200 or r.headers.get_content_type() not in ('text/html','application/xhtml+xml') or r.getheader('Content-Encoding','identity')!='identity':
            raise ValueError()
        data=bytearray()
        end=time.monotonic()+8
        while len(data)<=MAX_BYTES:
            if time.monotonic()>end:raise TimeoutError()
            part=r.read1(65536)
            if not part:break
            data.extend(part)
        if len(data)>MAX_BYTES:raise ValueError()
        return data.decode('utf-8-sig','replace')
    finally:conn.close()

class Listing(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text=[]
        self.contacts=[]
        self.links=[]
        self.anchor=None
        self.form=False
        self.json=[]
        self.script=None
        self.hidden=False
        self.dates=[]
        self.meta={}
        self.in_title=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ('style','script','template','noscript'):
            self.hidden=True
            if tag=='script' and a.get('type','')=='application/ld+json':self.script=[]
        if tag=='a' and not self.hidden and (a.get('href') or '').lower().startswith('mailto:'):
            self.contacts.append(unquote(a['href'][7:].split('?')[0]))
        if tag=='form' and not self.hidden:self.form=True
        if tag=='a' and not self.hidden:self.anchor=[a.get('href') or '',a.get('title') or '',a.get('aria-label') or '']
        if tag=='title':self.in_title=True
        if tag=='meta':
            prop=(a.get('property') or a.get('name') or a.get('itemprop') or '').lower()
            if prop in ('og:title','og:site_name','job:company','hiringorganization','job:location','dateposted','job:dateposted','job:posted_time'):
                self.meta[prop]=a.get('content','')
            if prop in ('dateposted','job:dateposted','job:posted_time'):self.dates.append(a.get('content',''))
        if tag=='time' and a.get('itemprop')=='datePosted':self.dates.append(a.get('datetime',''))
    def handle_endtag(self,tag):
        if tag=='a' and self.anchor is not None:
            self.links.append((self.anchor[0],' '.join(self.anchor[1:])))
            self.anchor=None
        if tag=='title':self.in_title=False
        if tag in ('style','script','template','noscript'):
            self.hidden=False
            if self.script is not None:
                try:self.json.append(json.loads(''.join(self.script)))
                except (ValueError,RecursionError):pass
            self.script=None
    def handle_data(self,data):
        if self.anchor is not None:self.anchor.append(data)
        if self.in_title and data.strip():self.meta.setdefault('og:title',data.strip())
        if self.script is not None:self.script.append(data)
        elif not self.hidden:self.text.append(data)
def jobs(obj,depth=0):
    if depth>8:return
    if isinstance(obj,list):
        for e in obj:yield from jobs(e,depth+1)
    elif isinstance(obj,dict):
        if 'JobPosting' in str(obj.get('@type','')):yield obj
        if '@graph' in obj:yield from jobs(obj['@graph'],depth+1)
def date(value):
    if not isinstance(value,str):return None
    try:
        t=datetime.fromisoformat(value.strip().replace('Z','+00:00'))
        return t.astimezone(riyadh) if t.tzinfo else t.replace(tzinfo=riyadh)
    except ValueError:return None
def recent(d,days=7):
    return bool(d and 0<=(now().date()-d.date()).days<days and d<=now())
def visible_date(text):
    norm=text.translate(str.maketrans('٠١٢٣٤٥٦٧٨٩','0123456789'))
    prefix=r'(?:date posted|posted on|posted|posted date|published on|تاريخ النشر|نشر في|نُشر|تم النشر)\s*[:：-]?\s*'
    dates=set()
    for match in re.finditer(prefix+r'(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2} [A-Za-z]+ \d{4}|[A-Za-z]+ \d{1,2},? \d{4})',norm,re.I):
        value=match[1].replace(',','').replace('/','-')
        for fmt in ('%Y-%m-%d','%d %b %Y','%b %d %Y','%d %B %Y','%B %d %Y'):
            try:dates.add(datetime.strptime(value,fmt).date().isoformat());break
            except ValueError:pass
    for match in re.finditer(r'(?<!\d)(\d{1,3})\s*(minutes?|hours?|days?|weeks?)\s+ago\b|منذ\s+(\d{1,3})\s*(ساعات?|أيام|يوم|دقائق|دقيقة|أسابيع)',norm,re.I):
        amount=int(match[1] or match[3]);unit=(match[2] or match[4]).lower()
        hours=amount*(168 if unit.startswith(('week','أساب')) else 24 if unit.startswith(('day','يوم','أيام')) else 1 if unit.startswith(('hour','ساع')) else 1/60)
        dates.add((now()-timedelta(hours=hours)).date().isoformat())
    if re.search(prefix+r'(?:today|اليوم)\b',norm,re.I):dates.add(now().date().isoformat())
    if re.search(prefix+r'(?:yesterday|أمس)\b',norm,re.I):dates.add((now()-timedelta(days=1)).date().isoformat())
    return dates.pop() if len(dates)==1 else ''

def evidence(item,html,mode,days=7):
    p=Listing();p.feed(html);p.close()
    txt=' '.join(' '.join(p.text).split())
    import postings
    hits=list(jobs(p.json))
    if len(hits)>1 and mode=='jobs':return None
    job=hits[0] if len(hits)==1 else {}
    org=job.get('hiringOrganization') or {}
    if not isinstance(org,dict):org={}
    name=research.clean(org.get('name') or p.meta.get('job:company') or p.meta.get('hiringorganization'),150)
    title=research.clean(p.meta.get('og:title') or item['title'],250)
    if mode=='jobs' and not name and p.meta.get('og:title'):
        m=re.search(r'(.+?)\s+at\s+(.+?)(?:\s*[|–—]\s*|$)',title,re.I)
        if m and not re.search(r'linkedin|indeed|bayt|glassdoor|jobs|careers',m[2],re.I):name=research.clean(m[2],150);title=m[1]
        elif re.search(r'\bhiring\b',title,re.I):
            company,title=re.split(r'\s+hiring\s+',title,maxsplit=1,flags=re.I)
            name=research.clean(company,150)
            title=re.split(r'\s+in\s+|\s+[|–—]\s+',title,flags=re.I)[0]
    role=research.clean(job.get('title') or title,190)
    if re.search(r'help\s*desk|it support|technical support|service desk|الدعم الفني|دعم فني|دعم تقني|desktop support|IT help|IT operations support|support (?:engineer|technician|analyst|specialist)',role,re.I):return None
    date_str=job.get('datePosted') or (p.dates[0] if len(p.dates)==1 else '')
    if mode=='jobs':
        if postings.EXPIRED.search(txt) or postings.LIST.search(role):return None
        if not job and not postings.direct(item['url']):return None
        stated=postings.posting_dates(txt)
        parsed=date(date_str)
        if parsed:stated.add(parsed.date().isoformat())
        if len(stated)>1:return {**item,'reason':'Sources on the page disagree on the posting date.'}
        if not date_str and len(stated)==1:date_str=next(iter(stated))
    if not date_str and not job:date_str=visible_date(txt)
    posted=date(date_str)
    until=date(job.get('validThrough'))
    if until and (until.date()<now().date() or (len(str(job.get('validThrough')))>10 and until<now())):return None
    if re.search(r'\b(?:this job has expired|position has been filled|no longer accepting applications|job is closed)\b|انتهى التقديم',txt,re.I):return None
    if mode=='jobs' and posted and not recent(posted,days):return None
    if job.get('validThrough') and not until:return {**item,'reason':'Closing date unclear.'}

    host=urlsplit(item['url']).hostname.removeprefix('www.')
    contacts=[]
    for match in re.finditer(r'[A-Za-z0-9._+%-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,63}\b',txt+' '+' '.join(p.contacts)):
        addr=match.group().lower()
        local,domain=addr.split('@')
        if not re.search(r'(?:^|[._-])(?:hr|careers?|jobs?|recruit(?:ing|ment)?|hiring|talent|vacancies|employment|apply|humanresources|talentacquisition|recruiter|cv|resumes?)(?:[._-]|$)',local):continue
        if domain in ('com.sa','org.sa','net.sa','co.uk','com.au','co.in') or not (domain==host or host.endswith('.'+domain) or domain.endswith('.'+host)):continue
        if addr not in contacts and len(addr)<=254:contacts.append(addr)
    if mode=='companies' and not contacts:return {**item,'reason':'No matching recruitment address found.'}
    loc=job.get('jobLocation',{})
    if isinstance(loc,list):loc=loc[0] if loc else {}
    addr=loc.get('address',{}) if isinstance(loc,dict) else {}
    city=research.clean(addr.get('addressLocality'),60) if isinstance(addr,dict) else ''
    country=research.clean(addr.get('addressCountry'),60) if isinstance(addr,dict) else ''
    if mode=='jobs' and country and country.casefold() not in ('sa','sau','ksa','saudi arabia','kingdom of saudi arabia','السعودية','المملكة العربية السعودية'):return None
    if mode=='jobs' and (postings.FOREIGN.search(city) or postings.FOREIGN.search(p.meta.get('job:location',''))):return None
    if mode=='jobs' and not city and not country:
        city=postings.job_location(txt,p.meta.get('job:location',''),title)
    if not city and mode!='jobs':
        m=re.search(r'\b(Riyadh|Jeddah|Dammam|Khobar|Jubail|Makkah|Medina|Tabuk|Abha|Dhahran|Taif|Saudi Arabia|KSA)\b|الرياض|جدة|الدمام|الخبر|السعودية',p.meta.get('job:location','')+' '+txt,re.I)
        city=m.group() if m else ''
    if mode=='jobs' and not posted:return {**item,'reason':'Posting date not verified.'}
    if mode=='jobs' and not job and not p.meta.get('og:title'):return {**item,'reason':'Job title not verified.'}
    if mode=='jobs' and not city and not country:return {**item,'reason':'Location not verified.'}
    if mode=='jobs' and city and not country and not re.search(r'Riyadh|Jeddah|Dammam|Khobar|Jubail|Makkah|Medina|Tabuk|Abha|Dhahran|Taif|Saudi Arabia|KSA|الرياض|جدة|الدمام|الخبر|السعودية',city,re.I):return {**item,'reason':'Saudi location not verified.'}
    if job.get('description'):
        desc=Listing();desc.feed(str(job['description'])[:35000]);txt=' '.join(desc.text)+' '+txt
    if mode=='jobs':
        if postings.EXPIRED.search(txt):return None
        if not job and not re.search(r'apply now|apply for|apply on|apply to|submit (?:your )?application|how to apply|job description|requirements|responsibilities|تقديم الطلب|التقديم|متطلبات الوظيفة|المسؤوليات|وصف الوظيفة',txt,re.I):return {**item,'reason':'No application instructions found.'}
        if not re.search(r'apply now|apply for|apply on|apply to|submit (?:your )?application|how to apply|تقديم الطلب|التقديم|تقدم الآن',txt,re.I) and not job.get('directApply') and not job.get('url') and not until:return {**item,'reason':'Application route not verified.'}
        if not job and not p.dates and not stated and not re.search(r'posted|published|نشر|منذ|قبل',txt,re.I):return {**item,'reason':'Posting date not verified.'}
    return {**item,'scope':'Date on this listing · original posting may be older' if mode=='jobs' else '','location':city or country,'role':role,'company':name,'posted':posted.date().isoformat() if posted and mode=='jobs' else '',
            'requirements':txt[:35000] if mode=='jobs' else '','contacts':contacts,'excerpt':research.clean(txt,1400),'reason':''}

def public_query(text):
    return (isinstance(text,str) and 2<=len(text.strip())<=250 and not re.search(r'[@<>\r\n]|https?://|(?:password|token|secret|api.key|bearer)\s*[:=]',text,re.I)
            and sum(c.isdigit() for c in text)<9)
class Opportunity(BaseModel):
    company:str=Field(min_length=1,max_length=150)
    role:str=Field(min_length=1,max_length=190)
    to:str=Field(max_length=254)
    evidence:str=Field(default='',max_length=1400)
    source:str=Field(default='',max_length=2048)
    posted:str=Field(default='',max_length=10)
    detail:str=Field(default='',max_length=350)
    days:int=Field(default=7,ge=1,le=30)

class Draft(Opportunity):
    matched:list[str]=Field(default_factory=list,max_length=2)
    subject:str=Field(min_length=1,max_length=300)
    body:str=Field(min_length=1,max_length=6000)

class Drafts(BaseModel):
    account:str=Field(default="",max_length=80)
    profile:str=Field(min_length=1,max_length=2200)
    model:str=Field(default='',max_length=200)
    items:list[Opportunity]=Field(min_length=1,max_length=50)

def validate(items):
    seen=set()
    for row in items:
        addr=gmail.address(row.to)
        if not re.fullmatch(r"[A-Za-z0-9_+%-]+(?:\.[A-Za-z0-9_+%-]+)*@(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}",addr):
            raise HTTPException(400,'Check the address: '+addr)
        if addr.casefold() in seen:raise HTTPException(400,'Remove the duplicate recipient: '+addr)
        seen.add(addr.casefold())
        if not row.company.strip() or not row.role.strip() or re.search(r'[\r\n\x00]',row.company+row.role):
            raise HTTPException(400,'Each entry needs a company and role.')
        if row.posted and not recent(date(row.posted),row.days):raise HTTPException(400,'The posting date is outside the selected time window.')
        if row.source and not research.public_link(row.source):raise HTTPException(400,'Check the source URL.')
        if re.search(r'\b(?:help\s*desk|IT support|technical support|service desk)\b|الدعم الفني',row.role,re.I):
            raise HTTPException(400,'IT support and helpdesk are excluded.')

@router.post('/drafts')
def drafts(req:Drafts):
    validate(req.items)
    if req.model not in ('','qwen3.5:4b','external'):raise HTTPException(400,'Invalid model choice.')
    if not req.profile.strip():raise HTTPException(400,'Enter your experience first.')
    import writing
    current=gmail.account(req.account) if req.account else None
    return {'drafts':[writing.draft(item,req.profile,req.model,history.preferences(current,item.role) if current else None) for item in req.items]}

class Review(BaseModel):
    account:str=Field(max_length=80)
    drafts:list[Draft]=Field(min_length=1,max_length=50)
    files:list[Upload]=Field(default_factory=list,max_length=5)

def contacted(current,addr):
    if history.has(current,addr):return True
    response=gmail.call(current['access'],'messages',params={'q':'in:sent {to:'+addr+' cc:'+addr+' bcc:'+addr+'}','maxResults':1,'fields':'messages(id),nextPageToken,resultSizeEstimate'})
    if not isinstance(response,dict) or (not response.get('messages') and not response.get('nextPageToken') and response.get('resultSizeEstimate')!=0 and response.get('messages')!=[]):
        raise HTTPException(502,'Gmail did not return a complete Sent check. Retry before sending.')
    found=bool(response.get('messages') or response.get('nextPageToken'))
    if found:history.record(current,[addr],'sent-check')
    return found

@router.post('/preview')
def preview(req:Review):
    current=gmail.account(req.account)
    validate(req.drafts)
    if not history.status(current)['done']:raise HTTPException(409,'Import Gmail Sent once before preparing a batch.')
    if len(req.files)!=1:raise HTTPException(400,'Attach exactly one CV before sending.')
    blobs=[unpack(x) for x in req.files]
    if any(n.rsplit('.',1)[-1].lower() not in ('pdf','docx','txt') for n,_,_ in blobs):raise HTTPException(400,'Choose a PDF, DOCX or TXT CV.')
    if sum(len(raw) for _,raw,_ in blobs)>5000000:raise HTTPException(400,'Attachments must total 5 MB or less.')
    previous=[];ready=[];details=[];feedback={};companies={}
    import writing
    for row in req.drafts:
        addr=gmail.address(row.to)
        if contacted(current,addr):
            previous.append(addr)
            continue
        ready.append((addr,gmail.compose(current,addr,row.subject,row.body,'')))
        companies[addr]=row.company
        if row.matched:
            feedback[addr]=(row.role,row.matched,writing.skills(row.body))
        details.append({**row.model_dump(),'to':addr,'subject':row.subject.strip()})
    result={'email':current['email'],'drafts':details,'previous':previous,'files':[{'name':n,'size':len(b)} for n,b,_ in blobs]}
    if ready:return gmail.issue(current,'applications',(ready,blobs,feedback,companies),result)
    return result

class Approval(BaseModel):
    account:str=Field(max_length=80)
    ticket:str=Field(max_length=100)
batch_lock=threading.Lock()
@router.post('/send')
def send(req:Approval):
    if not batch_lock.acquire(False):raise HTTPException(409,'A batch is already running.')
    try:return gmail.execute(gmail.account(req.account),req.ticket,kind_required='applications',check=contacted)
    finally:batch_lock.release()


class ContactAccount(BaseModel):
    account:str=Field(max_length=80)
@router.post('/contacts')
def contact_status(req:ContactAccount):
    return history.status(gmail.account(req.account))
@router.post('/import')
def import_sent(req:ContactAccount):
    return history.import_page(gmail.account(req.account))

class CsvImport(ContactAccount):
    text:str=Field(min_length=1,max_length=2000000)

@router.post('/csv/import')
def import_csv(req:CsvImport):
    return csv_contacts.import_file(gmail.account(req.account),req.text)

@router.post('/csv/leads')
def csv_leads(req:ContactAccount):
    return csv_contacts.leads(gmail.account(req.account))

@router.post('/csv/export')
def csv_export(req:ContactAccount):
    current=gmail.account(req.account)
    if not history.status(current)['done'] or history.scan_status(current)['running']:
        raise HTTPException(409,'Finish the Gmail Sent scan before exporting.')
    content=csv_contacts.export_sent(current)
    return Response(content,media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition':'attachment; filename="CareerPilot_Sent_Contacts.csv"'})

@router.post('/history')
def applications(req:ContactAccount):
    return history.applications(gmail.account(req.account))

@router.post('/responses')
def responses(req:ContactAccount):
    return history.check_responses(gmail.account(req.account))

class Scan(ContactAccount):
    full:bool=False
@router.post('/scan')
def scan(req:Scan):
    return history.scan_page(gmail.account(req.account),req.full)

class TestMail(ContactAccount):
    cv:Upload
@router.post('/self-test')
def self_test(req:TestMail):
    current=gmail.account(req.account)
    addr=current['email']
    cv=unpack(req.cv)
    if cv[0].split('.')[-1].lower() not in ('pdf','docx','txt'):raise HTTPException(400,'Choose your CV.')
    message=gmail.compose(current,addr,'CareerPilot • CV test','This is a test to check your CV attachment. No employer was contacted.','')
    ticket=gmail.issue(current,'send',([(addr,message)],[cv]),{})['ticket']
    return gmail.execute(current,ticket,kind_required='send')
