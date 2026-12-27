"""Build small, local job-mail summaries. Never call an external AI or open email links."""
import re
from email.utils import parseaddr

def context(row,item):
    from followup import clean
    body=row.get('body','')
    body=re.split(r'(?im)^\s*(?:On .{1,200}wrote:|[- ]*Original Message[- ]*|From: .+@|من: .+@|>)',body,1)[0]
    text=clean(body[:14000])
    name,address=parseaddr(row.get('sender',''))
    name=clean(name)[:90]
    domain=address.partition('@')[2]
    who=name or domain
    role=''
    match=re.search(r'(?:applied for|applying for|interest in|application for|interview for|for the)\s+(?:the\s+)?([^.!?،\n]{2,85}?)\s+(?:role|position|job|vacancy)\b(?:\s+(?:at|with)\s+([^,;.!?\n]{2,65}))?',text,re.I)
    if match:
        role=match[1].strip()
        if match[2]:who=match[2].strip()
    if not role:
        match=re.search(r'(?:الوظيفة|وظيفة|المسمى الوظيفي|منصب)\s*[:\-]?\s*([^،.!\n]{2,60})',text)
        if match:role=match[1].strip()
    subject=clean(row.get('subject',''))
    if not role:
        match=re.search(r'(?:for|position|role)\s*[:-]?\s*([^,;]{3,80})',subject,re.I)
        if match and not re.search(r'your application|consideration|applying',match[1],re.I):role=match[1].strip()
    kind=item['kind']
    title={'interview':'Interview invitation','assessment':'Assessment requested','reply':'Possible employer reply',
           'request':'Recruiter request','bounce':'Delivery problem','update':'Application update'}[kind]
    excerpt=''
    if kind=='bounce':
        who=(item.get('failed') or '').partition('@')[2]
        code=re.search(r'\b[45]\.\d\.\d{1,3}\b',text)
        excerpt='Delivery notice for '+item.get('failed','')+(' · SMTP '+code[0] if code else '')
        if re.search(r'address not found|unknown user|user unknown|does not exist|invalid recipient|5\.1\.1|not found',text,re.I):excerpt+=' · Address may not exist.'
        elif re.search(r'blocked|rejected|spam|5\.7\.',text,re.I):excerpt+=' · Message was rejected or blocked.'
        elif re.search(r'quota|full|5\.2\.2',text,re.I):excerpt+=' · Mailbox may be full.'
        title='Delivery problem'
    else:
        hints={'interview':r'interview|screening|schedule|مقابلة|موعد','assessment':r'assessment|test|psychometric|اختبار|تقييم',
          'request':r'please|could you|kindly|send|salary|availability|نرجو|يرجى|ارسال|أرسل|تعبئة|تزويد|الرجاء',
          'reply':r'reply|opportunit|position|vacanc|address|forward|hiring|تواصل|طلب|وظيف|تقديم',
          'update':r'application|review|regret|received|selection|تقديم|ترشيح|تم استلام'}
        sentences=re.split(r'(?<=[.!?؟])\s+|\s*[؛]\s*',text)
        chosen=[x for x in sentences if re.search(hints[kind],x,re.I)]
        if not chosen:chosen=sentences[:1]
        parts=[x for x in chosen if not re.search(r'^(?:hi|dear|hello|greetings)\b',x,re.I)] or chosen
        excerpt=' '.join(parts[:2])
        excerpt=re.sub(r'\b(?:otp|password|security code|verification code|pin)\b.{0,40}','[hidden]',excerpt,flags=re.I)
        excerpt=re.sub(r'\b\d{6,}\b','[hidden]',excerpt)
        excerpt=re.sub(r'[\w.+-]+@[\w.-]+\.[a-z]{2,}','[email omitted]',excerpt,flags=re.I)
        excerpt=excerpt[:235]+('…' if len(excerpt)>235 else '')
        if kind=='interview' and re.search(r'AI agent|AI interview|artificial intelligence|الذكاء الاصطناعي',text,re.I):
            title='AI screening interview'
            if re.search(r'Arabic',text,re.I) and re.search('English',text,re.I):title+=' · Arabic or English'
        if kind=='request':
            needs=[label for rx,label in [(r'salary|راتب','salary expectations'),(r'notice period|مدة الإشعار','notice period'),(r'availability|available|متاح','availability'),(r'portfolio|ملف الأعمال','portfolio'),(r'cv|résumé|resume|السيرة','CV'),(r'form|نموذج|استمارة','a form'),(r'documents|مستندات','documents')] if re.search(rx,text,re.I)]
            if needs:title='Requested: '+', '.join(needs)
        if kind=='assessment' and re.search(r'psychometric|cognitive',text,re.I):title='Psychometric assessment'
    return dict(who=who,role=role[:85],summary=title,excerpt=excerpt,answered=False)
