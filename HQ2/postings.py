"""Job search: reject result lists before fetch, classify postings on their own evidence."""
import re
from urllib.parse import urlsplit,unquote
from datetime import timedelta
import pilot

ROLE=re.compile(r'\b(?:software|developer|programmer|systems?|(?:business|data|IT|technical|applications?|process) analyst|ERP|Oracle|integration|IT|information technology|database|applications?|digital|technology|computer|web|full[ -]?stack|front[ -]?end|back[ -]?end|PMO|product analyst|QA|DevOps|Odoo|SAP)\b|برمج|تقنية|نظم|محلل (?:الأعمال|اعمال|أعمال|البيانات|بيانات)|تطوير التطبيقات|هندسة الحاسب',re.I)
SENIOR=re.compile(r'\b(?:senior|sr\.?|director|manager|principal|head of|lead|chief|help\s*desk|IT support|technical support|service desk|support engineer|investment analyst|financial analyst|credit analyst)\b|الدعم الفني|دعم فني|مدير|كبير|(?:مهندس|مطور|محلل)\s+أول',re.I)
LIST=re.compile(r'\b(?:jobs?|vacancies|careers|openings)\s+(?:in|near|at|for|across)\b|\b\d[\d,]*\+?\s+(?:jobs|vacancies|openings)\b|\b(?:jobs|vacancies)\s*[-|:]\s*(?:[A-Za-z]+ \d{4}|\d{4})|وظائف\s+(?:في|بمدينة|بمنطقة)|وظائف\s+.+?\s+في\s+(?:الرياض|جدة|الدمام|السعودية)',re.I)
EXPIRED=re.compile(r'\b(?:no longer (?:accepting|available)|job (?:has )?expired|position (?:has been )?filled|(?:job|position|vacancy|posting) (?:is )?closed|applications? (?:are )?closed)\b|انتهى (?:التقديم|الإعلان|الاعلان)|تم إغلاق (?:التقديم|الوظيفة)|لم يعد هذا الإعلان',re.I)
FOREIGN=re.compile(r'\b(?:Pune|Hinjewadi|Hinjawadi|Mumbai|Bengaluru|Bangalore|Delhi|Noida|Hyderabad|Chennai|Amman|Cairo|Dubai|Abu Dhabi|Lahore|Karachi|Jordan|India|Pakistan|Egypt|UAE|United Arab Emirates)\b|عمان، الأردن|القاهرة|دبي|الهند|باكستان|الأردن',re.I)

def direct(url):
    u=urlsplit(url)
    host=u.hostname or ''
    p=unquote(u.path).lower().rstrip('/')
    if host.endswith('linkedin.com'):return bool(re.search(r'/jobs/view/[^/]*\d{5,}$',p))
    if host.endswith('indeed.com'):return p.endswith('/viewjob') and 'jk=' in u.query
    if host.endswith('bayt.com'):return bool(re.search(r'/jobs/[^/]+-\d+/?$',p))
    if host.endswith('jooble.org'):return bool(re.search(r'/jdp/[^/]+$',p))
    if re.search(r'/(?:search|search-jobs|job-search|jobs-in-[^/]+|jobs-for-[^/]+|jobs-by-[^/]+|job-list|category|tag|blog)(?:/|$)',p) and not re.search(r'/jobs/\d+\.html$',p):return False
    if re.search(r'/(?:jobs?|vacancies|careers?|openings|positions|opportunities|job-details|job-description|apply|vacancy|viewjob)/[^/]{3,}$',p):
        return not bool(re.search(r'/(?:all|search|index|list|riyadh|saudi-arabia|jeddah|dammam|openings|jobs|vacancies|careers|en|ar|page-\d+)$',p))
    return bool(re.search(r'(?:[/_-]\d{4,}|/[a-f0-9]{8}-[a-f0-9-]{27,}|/j/[\w-]+|/job/[^/]+)/?$',p) or re.search(r'(?:^|&)(?:jobid|job_id|gh_jid|postingid|vacancyid)=',u.query,re.I))

def reject(item,days):
    title=item['title'].translate(str.maketrans('٠١٢٣٤٥٦٧٨٩','0123456789'))
    if SENIOR.search(title) or EXPIRED.search(title) or LIST.search(title):return True
    url=item['url']
    if not direct(url) and re.search(r'/(?:search|jobs?-in-|jobs?-for-|job-search|search-jobs|blog|q-|category|tag)|/(?:jobs|careers|vacancies)/?$',urlsplit(url).path,re.I):return True
    snippet=item.get('snippet','')
    if EXPIRED.search(snippet) or re.search(r'\b\d+\s+(?:months?|years?) ago\b|قبل\s+\d+\s*(?:شهر|سنة)',snippet,re.I):return True
    if any(int(y)<(pilot.now()-timedelta(days=days-1)).year for y in re.findall(r'\b(20\d{2})\b',title)):return True
    if re.search(r'\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+20\d\d\b',title,re.I) and not direct(url):return True
    return False

def fit(role,excerpt):
    if not ROLE.search(role) or SENIOR.search(role) or LIST.search(role):return False
    text=excerpt.translate(str.maketrans('٠١٢٣٤٥٦٧٨٩','0123456789'))
    if re.search(r'\b(?:[4-9]|[1-9]\d)\+?\s*(?:years?\s+(?:of\s+|in\s+|as\s+|working\s+|professional\s+|relevant\s+|experience\b)|yrs?\b)|(?:خبرة|لا تقل عن)\s*(?:من\s*)?(?:[4-9]|[1-9]\d)\s*(?:سنوات|أعوام|سنة)',text,re.I):return False
    return not bool(re.search(r'\b(?:[4-9]|[1-9]\d)\+?\s+years?\b',role,re.I))

def cutoff(days):
    # Search engines may ignore date operators. The final check always uses Saudi time.
    return (pilot.now().date()-timedelta(days=days)).isoformat()

def posting_dates(text):
    """Only explicitly labelled posting dates. Never use a crawl date or footer."""
    from datetime import datetime
    text=text.translate(str.maketrans('٠١٢٣٤٥٦٧٨٩','0123456789'))
    months='يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر'.split()
    for i,month in enumerate(months,1):
        text=text.replace(month,' '+datetime(2000,i,1).strftime('%B')+' ')
    prefix=r'(?:date posted|posted on|posted date|posted|published on|تاريخ النشر|نشر في|نشر|نُشرت? (?:في)?|تم النشر|تاريخ الإعلان)\s*[:：-]?\s*'
    dates=set()
    for m in re.finditer(prefix+r'(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2},?\s+\d{4})',text,re.I):
        value=' '.join(m[1].replace(',','').replace('/','-').split())
        for fmt in ('%Y-%m-%d','%d %b %Y','%b %d %Y','%d %B %Y','%B %d %Y'):
            try:dates.add(datetime.strptime(value,fmt).date().isoformat());break
            except ValueError:pass
    return dates

def job_place(value):
    import employers
    if FOREIGN.search(value):return ''
    return employers.area(value)

def job_location(text,meta,title):
    if meta:return job_place(meta)
    candidates=[]
    for field in (title,text[:2800]):
        for m in re.finditer(r'(?:\b(?:location|job location|based in|work location|workplace|onsite|on-site|hiring in|position in|role in|jobs? in)\b|(?:موقع العمل|الموقع|مقر العمل|مدينة العمل|في مدينة|بمدينة|مكان العمل))\s*[:：\-]?\s*([^|;·\n]{2,65})',field,re.I):
            city=job_place(m[1].split('.')[0])
            if city:candidates.append(city)
            elif FOREIGN.search(m[1]):return ''
    if not candidates:
        region=re.search(r'\b(?:Riyadh|Dammam|Jeddah|Khobar|Dhahran)\s*,\s*(?:Saudi Arabia|KSA)\b|(?:الرياض|الدمام|جدة)\s*[,،]\s*السعودية',title+' '+text[:480],re.I)
        if region:return job_place(region[0])
    cities=set(candidates)-{'Saudi Arabia'}
    if len(cities)==1:return next(iter(cities))
    if not cities and candidates:return 'Saudi Arabia'
    return ''
