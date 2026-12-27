"""Read-only job mail monitor. Never visits email links or sends mail."""
import re, time, threading, os, subprocess
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from concurrent.futures import ThreadPoolExecutor
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
import gmail_hq as gmail
import contacts,brief,recovery

router = APIRouter(prefix='/api/followups')
SA = timezone(timedelta(hours=3))
DAY = 86400
PERIOD = 300
lock = threading.Lock()
wake = threading.Event()
stop = threading.Event()
state = {}

def clean(text):
    text = re.sub(r'https?://\S+|www\.\S+', ' ', text, flags=re.I)
    text = re.sub(r'[\u064b-\u065f\u0640\u200b-\u200f\u202a-\u202e\u2066-\u2069]', '', text)
    return ' '.join(text.translate(str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹','01234567890123456789')).split())

def deadline(text, timestamp):
    """Use the original receipt timestamp, never the scan time, for a relative deadline."""
    m = re.search(r'(?:within|expires? (?:in|after)|valid for|next|خلال|لمدة|بعد)\s+(?:the\s+)?(?:next\s+)?(\d{1,3})\s*(hours?|hrs?|days?|minutes?|ساعة|ساعات|أيام|ايام|يوم|دقيقة|دقائق)',text,re.I)
    if m:
        hours = m[2].lower()
        unit = DAY if hours.startswith(('day','يوم','أيام','ايام')) else 60 if hours.startswith(('min','دق')) else 3600
        if 0<int(m[1])*unit<=90*DAY:
            return timestamp + int(m[1])*unit, ''
    m=re.search(r'(?:deadline|due (?:by|on)|no later than|before|by|expires? on|آخر موعد|اخر موعد|قبل|بحلول|الموعد النهائي)\s*(?:is|:|on)?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}\s+[a-z]{3,9}\s+\d{4}|[a-z]{3,9}\s+\d{1,2},?\s+\d{4})',text,re.I)
    if m:
        for fmt in ('%Y-%m-%d','%d %b %Y','%d %B %Y','%b %d %Y','%B %d %Y'):
            try:
                day=datetime.strptime(m[1].replace(',',''),fmt).date()
                return 0,day.isoformat()
            except ValueError:continue
    return 0,''

def classify(row, known=False):
    """High priority for requests, not merely an interview word in a rejection or job ad."""
    sender=parseaddr(row['sender'])[1].lower()
    body=row.get('body',row.get('snippet',''))
    body=re.split(r'(?im)^\s*(?:On .{1,200}wrote:|[- ]*Original Message[- ]*|From: .+@|من: .+@|>)',body,1)[0]
    title=clean(row['subject'])
    text=clean(title+' '+body[:18000])
    ts=int(row['date'])//1000
    if not ts or 'SENT' in row['labels'] or not sender:return
    def hit(rx):return re.search(rx,text,re.I)
    def result(kind,action):
        due,day=deadline(text,ts) if kind in ('interview','assessment','request') else (0,'')
        return dict(id=row['id'],thread=row['thread'] or row['id'],ts=ts,kind=kind,action=action,due=due,day=day)
    if re.match(r'^(?:mailer-daemon|postmaster)@',sender):
        return result('bounce','Check the failed address and find another recruitment channel.')
    if hit(r'\b(?:unsubscribe|job alert|recommended jobs|jobs you may like|new jobs for you|jobs matching your|job recommendations|job matches|newsletter)\b|وظائف مقترحة|تنبيهات الوظائف|إلغاء الاشتراك') and not hit(r'\b(?:we (?:would like to |are pleased to )?invite you|you have been invited|schedule your interview|complete your assessment|interview invitation)\b|ندعوك|دعوتك'):return
    job=known or bool(hit(r'\b(?:recruit(?:er|ment|ing)?|applicants?|candidates?|hiring|careers?|talent acquisition|your application|applied for|job application|position|vacancy|role|selection process|résumé|resume|cv|shortlist(?:ed)?|job offer)\b|توظيف|السيرة الذاتية|الوظيفة|الوظيفي|ترشيح|المتقدم|طلبك الوظيفي|طلب التقديم|المرشح')) or bool(re.search(r'^(?:recruit\w*|careers?|jobs?|hr|talent|hiring)[.\w-]*@',sender))
    if hit(r'not been shortlisted|not shortlisted|not selected|not moving forward|not be progressing|unsuccessful application|position has been filled|not proceed|unable to proceed|no (?:suitable|compatible|open) (?:roles?|vacanc|positions?)|لم يتم اختيارك|لم يتم ترشيحك|نعتذر عن عدم|عدم قبول|لم تجتز'):
        return result('update','Application outcome. No response requested.') if job else None
    if hit(r'\b(?:interview|screening call|screening interview)\b|مقابلة|المقابلة') and (job or hit(r'invitation|invite|schedule|confirm|دعوة|موعد|تحديد|تأكيد')) and hit(r'invit|schedule|select a time|book a|confirm|interview (?:link|with|for|on|request|details|date|tomorrow)|availability|initial screening|interview reminder|دعوة|دعوتك|ندعوك|تحديد|موعد|تأكيد|تاريخ|رابط|لإجراء'):
        return result('interview','Review the interview invitation and confirm or schedule it.')
    if hit(r'\b(?:assessment|psychometric|coding (?:test|challenge)|technical (?:test|task)|take.home|online test)\b|اختبار|تقييم') and (job or hit(r'assessment invitation|assessment reminder|اختبار توظيف')) and hit(r'invit|remind|complete|take the|access|submit|link|deadline|دعوة|رابط|إكمال|اجتياز|إجراء|استكمال'):
        return result('assessment','Check whether you still need to complete the assessment.')
    if job and hit(r'\b(?:please|kindly|could you|can you|we need|would you|you are required to|action required|reply with|send us|request for|what is your|provide your|submit your|your availability|salary expectations?|notice period|job offer|offer letter|please respond)\b|يرجى|نرجو|نأمل|الرجاء|تزويدنا|إرسال|استكمال|تعبئة|تأكيد|العرض الوظيفي') and hit(r'\b(?:salary|availability|notice period|documents?|cv|résumé|resume|reply|respond|confirm|provide|send|submit|form|attach|complete|upload|apply|offer|details|information|portfolio|contact us|update|fill|action required)\b|تزويدنا|إرسال|استكمال|تعبئة|الرد|تأكيد|العرض الوظيفي'):
        return result('request','Review the recruiter’s request and respond if needed.')
    if job and hit(r'(?:received your (?:application|cv|resume)|application (?:has been |was |is )?(?:received|submitted|under review)|thank you for applying|keep your (?:cv|resume)|تلقينا طلبك|تم استلام|شكرا لتقديمك)'):
        return result('update','Application acknowledged. No response requested.')
    if known or (job and hit(r'\b(?:recruiter|hiring team|talent acquisition|application status|your application|job application|shortlisted|next steps)\b|ترشيح|التوظيف|طلب التقديم')):
        return result('reply','Review the message for a possible next step.')
    return None

def init(c):
    c.execute('''CREATE TABLE IF NOT EXISTS followup_scan(
      account TEXT PRIMARY KEY, watermark INTEGER DEFAULT 0, notifications INTEGER DEFAULT 0)''')
    c.execute('''CREATE TABLE IF NOT EXISTS followup(
      account TEXT, mid TEXT, thread TEXT, stamp INTEGER, kind TEXT, due INTEGER, day TEXT,
      detail BLOB, dismissed INTEGER DEFAULT 0, notified INTEGER DEFAULT 0,
      PRIMARY KEY(account,mid))''')
    c.execute('''CREATE INDEX IF NOT EXISTS followup_order ON followup(account,thread,stamp)''')
    c.execute('''CREATE TABLE IF NOT EXISTS followup_seen(
      account TEXT, mid TEXT, stamp INTEGER, PRIMARY KEY(account,mid))''')

def identify_failure(info, prior):
    body=info.get('body','')
    found=set()
    for a in re.findall(r'[\w.%+\-]+@[a-zA-Z0-9.-]+\.[a-z]{2,63}',body,re.I):
        if a.lower() in prior:found.add(a.lower())
    if len(found)!=1:return ''
    return found.pop()

def inspect(access, mid, prior, sent_threads):
    row=gmail.message(access,mid)
    labels=set(row['labels'])
    if labels & {'SENT','TRASH','DRAFT','SPAM'}:return None
    addr=parseaddr(row['sender'])[1].casefold()
    known=addr in prior or row['thread'] in sent_threads
    # Inspect full messages only for relevant mail or a previously contacted sender.
    if not known and not re.search(r'interview|application|recruit|hiring|careers?|resume|résumé|candidate|selection|assessment|screening|vacanc|shortlist|talent|position|psychometric|job offer|jobs?|mailer-daemon|postmaster|cv\b|مقابلة|ترشيح|توظيف|الوظيف|طلبك|اختبار|السيرة|تقديم|المرشح|التقييم|التدريب',row['subject']+' '+row['snippet']+' '+addr,re.I):
        return None
    info=gmail.message(access,mid,True)
    item=classify(info,known)
    if not item:return None
    item['sender']=addr
    item['subject']=clean(info['subject'])[:220]
    item['failed']=identify_failure(info,prior) if item['kind']=='bounce' else ''
    if item['kind']=='bounce' and not item['failed']:return None
    item['action']=item['action'] if not item['failed'] else 'Possible delivery failure. Verify the address in Gmail before retrying.'
    item.update(brief.context(info,item))
    if item['kind'] in ('interview','assessment','request','reply') and gmail.ID.fullmatch(info['thread']):
        try:
            result=gmail.call(access,'threads/'+info['thread'],params={'format':'metadata','fields':'messages(id,internalDate,labelIds)'})
            item['answered']=any('SENT' in m.get('labelIds',[]) and int(m.get('internalDate',0))>info['date'] for m in result.get('messages',[]))
        except (HTTPException,ValueError,KeyError,OSError):item['answered']=False
    return item

def scan(current, full=False):
    key=contacts.owner(current)
    start=int(time.time())
    with contacts.db() as c:
        init(c)
        c.execute('INSERT OR IGNORE INTO followup_scan(account) VALUES(?)',(key,))
        last=c.execute('SELECT watermark FROM followup_scan WHERE account=?',(key,)).fetchone()[0]
        since=start-30*DAY if full or not last or last>start else max(start-30*DAY,last-DAY)
        seen={r[0] for r in c.execute('SELECT mid FROM followup_seen WHERE account=? AND stamp>=?',(key,since))}
        if full:seen.clear()
        prior={r[0] for r in c.execute('SELECT address FROM recipients WHERE account=?',(key,))}
        sent_threads={r[0] for r in c.execute('SELECT thread FROM applications WHERE account=?',(key,)) if r[0]}
    access=current['access']
    query='after:'+str(since)+' -in:sent -in:drafts -in:trash -in:spam -category:promotions -category:social'
    # Also include messages identified as direct job mail even if Gmail put them in Promotions.
    targeted='after:'+str(since)+' -in:sent -in:drafts -in:trash -in:spam {interview assessment recruitment "your application" "next steps" "action required" "مقابلة" "ترشيح" "التوظيف" "السيرة الذاتية" from:mailer-daemon from:postmaster}'
    ids=set()
    for q in (query,targeted):
        cursor=''
        while True:
            if stop.is_set():return
            params={'q':q,'maxResults':200,'fields':'messages(id),nextPageToken'}
            if cursor:params['pageToken']=cursor
            page=gmail.call(access,'messages',params=params)
            ids.update(m['id'] for m in page.get('messages',[]) if m['id'] not in seen)
            nxt=page.get('nextPageToken','')
            if not nxt:break
            if nxt==cursor:raise HTTPException(502,'Gmail returned a repeated page. Try again.')
            cursor=nxt
    def read(mid):
        try:return mid,inspect(access,mid,prior,sent_threads)
        except HTTPException as e:
            if e.status_code==404:return mid,None
            raise
    with ThreadPoolExecutor(max_workers=4) as pool:
        ordered=sorted(ids)
        for i in range(0,len(ordered),40):
            if stop.is_set():return
            data=list(pool.map(read,ordered[i:i+40]))
            if gmail.status()['account']!=current['session_id']:return
            with contacts.db() as c:
                for mid,it in data:
                    if it:
                        blob=gmail.protected(__import__('json').dumps({k:it[k] for k in ('sender','subject','action','failed','who','role','summary','excerpt','answered')},ensure_ascii=False).encode())
                        c.execute('''INSERT INTO followup(account,mid,thread,stamp,kind,due,day,detail)
                              VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(account,mid) DO UPDATE SET
                              detail=excluded.detail,kind=excluded.kind,due=excluded.due,day=excluded.day''',(key,mid,it['thread'],it['ts'],it['kind'],it['due'],it['day'],blob))
                        if it['failed']:
                            c.execute('UPDATE applications SET status=? WHERE account=? AND address=?',('Possible bounce',key,it['failed']))
                    c.execute('INSERT OR IGNORE INTO followup_seen VALUES(?,?,?)',(key,mid,start))
    if gmail.status()['account']!=current['session_id']:return
    with contacts.db() as c:
        c.execute('UPDATE followup_scan SET watermark=? WHERE account=?',(start,key))
        c.execute('DELETE FROM followup_seen WHERE account=? AND stamp<?',(key,start-32*DAY))
        c.execute('DELETE FROM followup WHERE account=? AND stamp<?',(key,start-90*DAY))
    notify(current)

def items(current, history=False):
    import json
    key=contacts.owner(current)
    now=int(time.time())
    with contacts.db() as c:
        init(c)
        cp,enabled=c.execute('SELECT watermark,notifications FROM followup_scan WHERE account=?',(key,)).fetchone() or (0,0)
        rows=c.execute('''SELECT mid,thread,stamp,kind,due,day,detail,dismissed,notified
                 FROM followup WHERE account=? ORDER BY stamp DESC,mid DESC''',(key,)).fetchall()
    alternatives=recovery.visible(current)
    heads=set()
    result=[]
    for mid,thread,stamp,kind,due,day,detail,dismissed,notified in rows:
        latest=thread not in heads
        heads.add(thread)
        if not history and (dismissed or not latest or kind=='update'):continue
        info=json.loads(gmail.protected(detail,True))
        if kind=='bounce':info['alternative']=alternatives.get(mid,{'type':'waiting','message':'Queued for automatic search.'})
        if info.get('answered') and not history:continue
        expired=bool(due and due<=now or day and day<datetime.now(SA).date().isoformat())
        if expired:priority=3
        elif kind in ('interview','assessment','request'):priority=0
        elif kind=='reply':priority=1
        else:priority=2
        result.append(dict(id=mid,ts=stamp,kind=kind,due=due,day=day,dismissed=bool(dismissed),
                           latest=latest,expired=expired,notified=notified,priority=priority,**info))
    result.sort(key=lambda x:(x['priority'],x['due'] or 10**12,-x['ts']))
    return dict(rows=result,last=cp,enabled=bool(enabled),**state.get(key,{}))

def notify(current):
    """Opt-in, generic Windows alert, no private content, URLs or user data in the command."""
    data=items(current)
    if not data['enabled'] or os.name!='nt':return
    targets=[]
    now=int(time.time())
    for row in data['rows']:
        if row['priority']!=0:continue
        level=2 if row['due'] and 0<row['due']-now<=6*3600 else 1
        if level>row['notified']:targets.append((level,contacts.owner(current),row['id']))
    if not targets:return
    script="""$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$icon = New-Object System.Windows.Forms.NotifyIcon
try {
 $icon.Icon=[System.Drawing.SystemIcons]::Information
 $icon.Visible=$true
 $icon.ShowBalloonTip(10000,'CareerPilot','An application needs attention. Check Follow-ups.','Info')
 Start-Sleep -Seconds 12
} finally { $icon.Dispose() }"""
    try:
        subprocess.run([os.path.join(os.environ['SystemRoot'],'System32','WindowsPowerShell','v1.0','powershell.exe'),
                      '-NoLogo','-NoProfile','-NonInteractive','-WindowStyle','Hidden','-Command',script],
                       timeout=25,check=True,creationflags=subprocess.CREATE_NO_WINDOW,capture_output=True)
    except (OSError,subprocess.SubprocessError,KeyError):
        state[contacts.owner(current)]['notice']='Windows alert unavailable. Check Follow-ups here.'
        return
    with contacts.db() as c:
        c.executemany('UPDATE followup SET notified=? WHERE account=? AND mid=?',targets)

def run(current,full=False):
    if not lock.acquire(False):return
    key=contacts.owner(current)
    state[key]={'busy':True,'error':''}
    try:
        scan(gmail.account(current['session_id']),full)
    except HTTPException as e:state[key]['error']=e.detail
    except Exception:state[key]['error']='Inbox check interrupted. Check Gmail, connectivity or local storage, then retry.'
    finally:
        state[key]['busy']=False
        lock.release()

def pump():
    while not stop.is_set():
        try:
            token=gmail.status()['account']
            if token:
                with gmail.lock:
                    cur=gmail.session.copy() if gmail.session else None
                if cur:
                    run(cur)
                    recovery.pending(cur)
        except Exception:pass
        wake.wait(PERIOD)
        wake.clear()

def start():
    stop.clear()
    wake.clear()
    threading.Thread(target=pump,daemon=True,name='job-followups').start()

def shutdown():
    stop.set()
    wake.set()

class Request(BaseModel):
    account:str=Field(max_length=80)
    history:bool=False
    full:bool=False
    enabled:bool=False
    mid:str=Field(default='',max_length=100)
    dismissed:bool=True

@router.post('/list')
def listing(req:Request):
    return items(gmail.account(req.account),req.history)

@router.post('/scan')
def refresh(req:Request):
    current=gmail.account(req.account)
    if not lock.locked():
        threading.Thread(target=run,args=(current,req.full),daemon=True).start()
    return {'busy':True}

@router.post('/settings')
def settings(req:Request):
    current=gmail.account(req.account)
    with contacts.db() as c:
        init(c)
        c.execute('INSERT OR IGNORE INTO followup_scan(account) VALUES(?)',(contacts.owner(current),))
        c.execute('UPDATE followup_scan SET notifications=? WHERE account=?',(int(req.enabled),contacts.owner(current)))
    if req.enabled:wake.set()
    return items(current,req.history)

@router.post('/mark')
def mark(req:Request):
    current=gmail.account(req.account)
    with contacts.db() as c:
        init(c)
        c.execute('UPDATE followup SET dismissed=? WHERE account=? AND mid=?',(int(req.dismissed),contacts.owner(current),req.mid))
    return items(current,req.history)

@router.post('/alternative')
def alternative(req:Request):
    current=gmail.account(req.account)
    with contacts.db() as c:
        init(c)
        if not c.execute("SELECT 1 FROM followup WHERE account=? AND mid=? AND kind='bounce' AND dismissed=0",(contacts.owner(current),req.mid)).fetchone():
            raise HTTPException(404,'Choose an active delivery failure.')
    threading.Thread(target=recovery.run,args=(current,req.mid,True),daemon=True).start()
    return {'busy':True}
