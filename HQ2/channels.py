"""Match each email to its own instruction, not to a nearby nav link or footer."""
import re
from urllib.parse import unquote,urlsplit
from postings import FOREIGN

SEND=r'(?:send|submit|share|email|forward|e-mail|drop|mail)\s+(?:(?:us|me|your|a|an|the|updated|latest|current|complete|copy of|detailed)\s+){0,5}'
CV=r'(?:c\.?v\.?|r[eé]sum[eé]|curriculum vitae|application(?:s)?|portfolio)'
VIA=r'\s*(?:(?:to|at|via|by|on|through|using|by email|via email|email|e-mail)\s*){0,3}[:：(\s-]*$'
DIRECT=re.compile(r'(?:\b'+SEND+CV+r'(?:\s*(?:and|&|with|along with|,)\s*(?:your|a|the)?\s*(?:portfolio|cover letter|resume|cv))?'+VIA+
    r'|\b(?:apply|applications?|submit your application)\s+(?:by email|by e-mail|via email|to|at|by emailing|via|through email|or email)'+VIA+
    r'|(?:سيرتك(?: الذاتية)?|سيرتكم(?: الذاتية)?|السيرة الذاتية|طلب التوظيف)\s*(?:على|إلى|الى|عبر)\s*(?:البريد(?: الإلكتروني)?)?\s*[:：(\s]*$)',re.I)
LABEL=re.compile(r'(?:\b(?:careers?|recruit(?:ing|ment|er)?|jobs?|hiring|employment|human resources|talent acquisition|hr|job applications?|talk to recruiting|work with us|join our team|apply now)|التوظيف|التقديم|الوظائف|الموارد البشرية|انضم إلينا)\s*(?:email|e-mail|inbox|address|mail|contact|team|department|at|to|for|enquiries|inquiries|round-color|إلى|على|[:：(\s|–—-])*$',
    re.I)
CHANNEL=re.compile(r'(?:hr|jobs?|careers?|recruit(?:ing|ment)?|hiring|talent|vacancies|employment|apply|humanresources|talentacquisition|cv|resumes?)(?:[._-][\w.-]+|\d+)?',re.I)
GENERAL={'info','contact','hello','office','enquiries','general','mail','team'}
BLOCK=re.compile(r'(?:sales|privacy|support|billing|abuse|complaints|security|legal|marketing|webmaster|admin|no.?reply)',re.I)
def explicit(left):
    return DIRECT.search(left)
def match(name,left,career,link=False):
    if BLOCK.search(name):return None
    dedicated=CHANNEL.fullmatch(name) or re.fullmatch(r'(?:hrd?|hrteam|recruitment|recruiting|careers?|jobs?|talentacquisition|talent|cv)(?:ksa|saudi|sa|team|dept|department)?',name,re.I)
    action=explicit(left)
    if dedicated and (action or LABEL.search(left) or career and link or career and re.search(r'\bapply (?:through|via) [^@]{1,40} or e-?mail\s*[:( ]*$',left,re.I)):return 0
    if action:return 1  # A work address explicitly published for CV submission is a valid channel.
    if name in GENERAL:return 2
    return None

def location(text,city,host,career,known):
    """An advertised market is not an office; a footer is not the work location."""
    if not city:return ''
    if re.search(r'\b(?:in|based in|located in|location|office|headquarters|hq|address|team|branch|workplace|work location|on-site|hiring|office in)\s*[:\-]?\s*(?:al\s+)?'+re.escape(city)+r'\b',text,re.I):
        if re.search(r'\b(?:services|development|solutions|clients|customers|companies|agency|businesses|projects|delivery|software)\s+in\s+'+re.escape(city),text,re.I) and not re.search(r'office|based in|headquarters|hq|location|located in|address|branch|team in',text,re.I):return ''
    if known and career:return city
    if re.search(r'\b(?:riyadh|jeddah|dammam|khobar|dhahran|taif|makkah|saudi arabia|ksa)\s*[,·|–-]\s*(?:saudi arabia|ksa|kingdom of saudi arabia|saudi|riyadh|jeddah|dammam|khobar)\b|(?:مقر|فرع|مكتب|العنوان|الموقع|العمل|توظيف|مدينة|في)\s*[:\-]?\s*(?:الرياض|جدة|الدمام|الخبر)|\+966\s*\d',text,re.I):return city
    if re.search(r'\b(?:based|located|headquartered|team|office|branch|headquarters|hq|location|address|hiring|work location|on-site)\b.{0,45}\b'+re.escape(city)+r'\b|\b'+re.escape(city)+r'\s+(?:office|branch|headquarters|hq|team)\b',text,re.I):return city
    if host.endswith('.sa') and re.search(r'\b(?:IT company|software company|technology company)\s+'+re.escape(city)+r'\b',text,re.I):return city
    return ''

def needs_review(text,host):
    if re.search(r'(?:\b(?:engineering|office|role|roles|careers|jobs)\s*(?:[·,|:-]|in|at)\s*(?:Amman|Pune|Mumbai|India|Cairo|Dubai|Noida)|(?:Pune|Amman|Mumbai)\s*(?:\([^)]{0,50}\))?\s*[·,]\s*(?:full.time|work from office))',text,re.I):return 'The listed work location is outside Saudi Arabia.'
    if re.search(r'\b(?:work from office|open roles?|engineering|full.time|work location|location|position|jobs?|hiring|vacanc(?:y|ies)|based in)\b.{0,45}(?:'+FOREIGN.pattern+')',text,re.I):
        return 'The listing mentions a non-Saudi work location. Check the office before applying.'
    if re.search(r'\b(?:senior|principal|mid.to.senior|[4-9]\+?\s+years)\b',text,re.I) and re.search(r'role|vacanc|position|openings|job|career',text,re.I):
        return 'The page describes experienced roles. Confirm a junior route first.'
    return ''
