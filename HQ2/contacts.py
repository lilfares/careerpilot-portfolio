"""Contact history, outside the project. Only recipient headers and outbound confirmations."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,contextmanager
from email.utils import getaddresses
from email.header import decode_header,make_header
import re,sqlite3,threading,time
from fastapi import HTTPException
import gmail_hq as gmail

sync_lock=threading.Lock()
@contextmanager
def db():
    path=gmail.LOCAL.parent/'contacts.sqlite3'
    path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path,timeout=10)) as conn,conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS recipients (
                account TEXT NOT NULL,address TEXT NOT NULL, origin TEXT NOT NULL,
                logged_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(account,address))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS imports (
                account TEXT PRIMARY KEY, cursor TEXT, checked INTEGER, done INTEGER)''')
        conn.execute('''CREATE TABLE IF NOT EXISTS applications (
                account TEXT NOT NULL, address TEXT NOT NULL,mid TEXT,thread TEXT,
                status TEXT DEFAULT 'Gmail accepted', PRIMARY KEY(account,address))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS preferences (
                account TEXT NOT NULL, role TEXT NOT NULL, skill TEXT NOT NULL, votes INTEGER NOT NULL,
                PRIMARY KEY(account,role,skill))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS sent_scan(
                account TEXT PRIMARY KEY, checkpoint INTEGER NOT NULL DEFAULT 0,
                started INTEGER NOT NULL DEFAULT 0, cursor TEXT, scanned INTEGER DEFAULT 0,
                added INTEGER DEFAULT 0, cutoff INTEGER DEFAULT 0, completed INTEGER DEFAULT 0)''')
        conn.execute('''CREATE TABLE IF NOT EXISTS contact_companies(
                account TEXT NOT NULL,address TEXT NOT NULL,company TEXT NOT NULL,
                PRIMARY KEY(account,address))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS csv_leads(
                account TEXT NOT NULL,address TEXT NOT NULL,company TEXT NOT NULL,
                role TEXT NOT NULL,evidence TEXT NOT NULL,source TEXT NOT NULL,
                location TEXT NOT NULL, imported_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(account,address))''')
        yield conn
def owner(current):return current['email'].strip().casefold()
def status(current):
    with db() as c:
        key=owner(current)
        row=c.execute('SELECT cursor,checked,done FROM imports WHERE account=?',(key,)).fetchone()
        count=c.execute('SELECT COUNT(*) FROM recipients WHERE account=?',(key,)).fetchone()[0]
        return {'count':count,'checked':row[1] if row else 0,'done':bool(row and row[2])}
def scan_status(current):
    with db() as c:
        row=c.execute('SELECT checkpoint,started,scanned,added,cutoff,completed FROM sent_scan WHERE account=?',(owner(current),)).fetchone()
    checkpoint,started,scanned,added,cutoff,completed=row or (0,0,0,0,0,0)
    return {'last_scan':completed,'checkpoint':checkpoint,'running':bool(started),'scanned':scanned,'added':added,'full':not cutoff}

def scan_page(current,full=False):
    """A page and its cursor commit together. Never advance the watermark on failure."""
    if not sync_lock.acquire(False):raise HTTPException(409,'A Sent scan is already running.')
    try:
        key=owner(current)
        with db() as c:
            c.execute('INSERT OR IGNORE INTO sent_scan(account) VALUES(?)',(key,))
            cp,started,cursor,cutoff=c.execute('SELECT checkpoint,started,cursor,cutoff FROM sent_scan WHERE account=?',(key,)).fetchone()
            if not started or full:
                started=int(time.time())
                cutoff=0 if full or not cp or cp>started else max(0,cp-86400)
                cursor=''
                c.execute('UPDATE sent_scan SET started=?,cursor=?,scanned=0,added=0,cutoff=? WHERE account=?',(started,cursor,cutoff,key))
        params={'labelIds':['SENT'],'maxResults':40,'fields':'messages(id),nextPageToken'}
        if cutoff:params['q']='after:'+str(cutoff)
        if cursor:params['pageToken']=cursor
        try:result=gmail.call(current['access'],'messages',params=params)
        except HTTPException as exc:
            if cursor and exc.status_code==400:
                with db() as c:c.execute('UPDATE sent_scan SET started=0,cursor="" WHERE account=?',(key,))
                raise HTTPException(409,'The Gmail page token expired. Start the scan again. Saved addresses are safe.')
            raise
        mids=[m['id'] for m in result.get('messages',[])]
        nxt=result.get('nextPageToken','')
        if nxt and nxt==cursor:raise HTTPException(502,'Gmail returned the same page twice. Try again later.')
        def read(mid):
            try:return named_headers(current['access'],mid)
            except HTTPException as exc:
                if exc.status_code==404:return {}
                raise
        with ThreadPoolExecutor(max_workers=4) as pool:
            addresses=combine_names(pool.map(read,mids))
        with db() as c:
            added=save_recipients(c,key,addresses,'gmail-sent')
            c.execute('UPDATE sent_scan SET scanned=scanned+?,added=added+?,cursor=? WHERE account=?',(len(mids),added,nxt,key))
            if not nxt:
                c.execute('UPDATE sent_scan SET checkpoint=?,started=0,completed=? WHERE account=?',(started,int(time.time()),key))
                total=c.execute('SELECT scanned FROM sent_scan WHERE account=?',(key,)).fetchone()[0]
                c.execute('INSERT OR REPLACE INTO imports VALUES(?,?,?,1)',(key,'',total))
        return {**status(current),**scan_status(current)}
    finally:sync_lock.release()

def has(current,addr):
    with db() as c:
        return bool(c.execute('SELECT 1 FROM recipients WHERE account=? AND address=?',(owner(current),addr.strip().casefold())).fetchone())
def save_recipients(c,key,addresses,origin):
    before=c.total_changes
    c.executemany('INSERT OR IGNORE INTO recipients(account,address,origin) VALUES(?,?,?)',
                   [(key,a.strip().casefold(),origin) for a in addresses])
    added=c.total_changes-before
    if isinstance(addresses,dict):
        c.executemany('INSERT OR IGNORE INTO contact_companies VALUES(?,?,?)',
                      [(key,a,name) for a,name in addresses.items() if name])
    return added

def record(current,addresses,origin):
    with db() as c:
        save_recipients(c,owner(current),addresses,origin)

def combine_names(mappings):
    result={}
    for mapping in mappings:
        for address,name in mapping.items():
            if not result.get(address):result[address]=name
    return result

def employer_label(name,address):
    """Only preserve organization-like recipient labels, not presumed personal names."""
    try:name=str(make_header(decode_header(name)))
    except (ValueError,LookupError):pass
    name=re.sub(r'[\x00-\x1f\x7f]+',' ',name).strip()[:150]
    company_words=r'\b(?:company|group|corporation|corp|limited|ltd|llc|inc|establishment|solutions|technologies|systems|university|hospital|foundation)\b|شركة|مؤسسة|مجموعة|جامعة|مستشفى'
    if name and re.search(company_words,name,re.I):return name
    # A display label that includes the domain's distinctive stem is useful;
    # generic labels ("HR", "Recruitment") and personal/free-mail domains are not.
    domain=address.rsplit('@',1)[-1].split('.')[0]
    stem=re.sub(r'[^a-z0-9]','',domain.casefold())
    simple=re.sub(r'[^a-z0-9]','',name.casefold())
    if len(stem)>=4 and stem not in {'gmail','googlemail','outlook','hotmail','yahoo','icloud','proton','protonmail','aol','mail','live'} and stem in simple:
        return name
    return ''

def named_headers(access,ident):
    if not gmail.ID.fullmatch(ident):raise HTTPException(502,'Invalid Gmail message ID.')
    data=gmail.call(access,'messages/'+ident,params={'format':'metadata','metadataHeaders':['To','Cc','Bcc'],'fields':'payload(headers)'})
    values=[h['value'] for h in data.get('payload',{}).get('headers',[]) if h.get('name','').lower() in ('to','cc','bcc')]
    result={}
    for name,raw in getaddresses(values):
        try:
            address=gmail.address(raw).casefold()
            if not result.get(address):result[address]=employer_label(name,address)
        except HTTPException:pass
    return result

def headers(access,ident):
    return set(named_headers(access,ident))

def import_page(current):
    if not sync_lock.acquire(False):raise HTTPException(409,'The Sent import is already running.')
    try:
        key=owner(current)
        with db() as c:
            row=c.execute('SELECT cursor,checked,done FROM imports WHERE account=?',(key,)).fetchone()
        if row and row[2]:return status(current)
        params={'labelIds':'SENT','maxResults':20,'fields':'messages(id),nextPageToken'}
        if row and row[0]:params['pageToken']=row[0]
        result=gmail.call(current['access'],'messages',params=params)
        mids=[x['id'] for x in result.get('messages',[])]
        cursor=result.get('nextPageToken','')
        if cursor and row and cursor==row[0]:raise HTTPException(502,'Gmail returned the same page twice. Try again later.')
        with ThreadPoolExecutor(max_workers=3) as pool:
            addresses=combine_names(pool.map(lambda ident:named_headers(current['access'],ident),mids))
        with db() as c:
            save_recipients(c,key,addresses,'gmail-sent')
            c.execute('INSERT OR REPLACE INTO imports VALUES(?,?,?,?)',(key,cursor,(row[1] if row else 0)+len(mids),int(not cursor)))
        return status(current)
    finally:sync_lock.release()

def accepted(current,addr,result,company=''):
    with db() as c:
        c.execute('INSERT OR IGNORE INTO recipients(account,address,origin) VALUES(?,?,?)',(owner(current),addr.casefold(),'hq-send'))
        c.execute('INSERT OR IGNORE INTO applications(account,address,mid,thread) VALUES(?,?,?,?)',
                  (owner(current),addr.casefold(),result['id'],result.get('threadId','')))
        if company.strip():
            c.execute('INSERT OR IGNORE INTO contact_companies(account,address,company) VALUES(?,?,?)',
                      (owner(current),addr.casefold(),company.strip()))
def applications(current):
    with db() as c:
        return [dict(zip(('to','when','status','mid','thread'),x)) for x in c.execute(
            """SELECT r.address,r.logged_at,COALESCE(a.status,'Sent history'),a.mid,a.thread FROM recipients r
               LEFT JOIN applications a ON a.account=r.account AND a.address=r.address
               WHERE r.account=? AND r.origin='hq-send' ORDER BY r.logged_at DESC""",(owner(current),))]
def check_responses(current):
    import re
    from email.utils import parseaddr
    rows=applications(current)
    if not rows:return []
    access=current['access']
    def check(row):
        if not row['thread'] or not gmail.ID.fullmatch(row['thread']):return
        data=gmail.call(access,'threads/'+row['thread'],params={'format':'metadata','metadataHeaders':['From'],'fields':'messages(id,labelIds,payload(headers))'})
        for msg in data.get('messages',[]):
            if msg['id']==row['mid'] or 'SENT' in msg.get('labelIds',[]):continue
            sender=next((parseaddr(h['value'])[1].casefold() for h in msg.get('payload',{}).get('headers',[]) if h['name'].lower()=='from'),'')
            if sender==row['to']:return 'Reply received'
    updates={}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for row,reply in zip(rows,pool.map(check,rows)):
            if reply:updates[row['to']]=reply
    cursor=''
    for _ in range(5):
        params={'q':'{from:mailer-daemon from:postmaster} newer_than:30d','maxResults':50,'fields':'messages(id),nextPageToken'}
        if cursor:params['pageToken']=cursor
        data=gmail.call(access,'messages',params=params)
        for m in data.get('messages',[]):
            info=gmail.message(access,m['id'],True)
            if not re.search(r'^(mailer-daemon|postmaster)@',parseaddr(info['sender'])[1],re.I):continue
            for row in rows:
                if re.search(r'(?<![\w.+-])'+re.escape(row['to'])+r'(?![\w.-])',info['body'],re.I):
                    updates[row['to']]='Possible bounce'
        cursor=data.get('nextPageToken','')
        if not cursor:break
    with db() as c:
        for addr,st in updates.items():
            c.execute('UPDATE applications SET status=? WHERE account=? AND address=?',(st,owner(current),addr))
    return applications(current)

def preferences(current,role):
    with db() as c:
        return dict(c.execute('SELECT skill,votes FROM preferences WHERE account=? AND role=?',(owner(current),role.casefold())))
def learn(current,role,original,final):
    with db() as c:
        for k in set(original)^set(final):
            c.execute("""INSERT INTO preferences(account,role,skill,votes) VALUES(?,?,?,?)
                      ON CONFLICT(account,role,skill) DO UPDATE SET votes=max(-4,min(4,votes+excluded.votes))""",
                      (owner(current),role.casefold(),k,1 if k in final else -1))

def recent_index(current):
    """Bring the local index up to date without running a Gmail search for every candidate.
    A failed page never advances a watermark. A full Sent scan stays separate.
    """
    key=owner(current)
    now=int(time.time())
    with db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS discovery_sync(account TEXT PRIMARY KEY, stamp INTEGER NOT NULL)')
        cached=c.execute('SELECT stamp FROM discovery_sync WHERE account=?',(key,)).fetchone()
        cp=c.execute('SELECT checkpoint FROM sent_scan WHERE account=?',(key,)).fetchone()
    since=max(cached[0] if cached else 0,cp[0] if cp else 0)
    if not since or since>now:raise HTTPException(409,'Run Scan all Sent once to establish a history checkpoint.')
    if now-since<120:return since
    if not sync_lock.acquire(False):raise HTTPException(409,'Another Sent scan is running.')
    try:
        cursor='';pages=0
        while True:
            params={'labelIds':['SENT'],'q':'after:'+str(max(0,since-600)),'maxResults':100,
                    'fields':'messages(id),nextPageToken'}
            if cursor:params['pageToken']=cursor
            reply=gmail.call(current['access'],'messages',params=params)
            mids=[m['id'] for m in reply.get('messages',[])]
            with ThreadPoolExecutor(max_workers=4) as pool:
                addresses=combine_names(pool.map(lambda mid:named_headers(current['access'],mid),mids))
            if gmail.status()['account']!=current['session_id']:raise HTTPException(409,'Gmail account changed.')
            record(current,addresses,'gmail-sent')
            nxt=reply.get('nextPageToken','')
            if not nxt:break
            pages+=1
            if nxt==cursor or pages>=5:raise HTTPException(409,'Use Scan new Sent to finish updating your contacts.')
            cursor=nxt
        with db() as c:c.execute('INSERT OR REPLACE INTO discovery_sync VALUES(?,?)',(key,now))
        return now
    finally:sync_lock.release()
