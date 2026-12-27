"""Automated, bounded alternative search for delivery failures. Public pages only."""
import re,threading,time,json
from urllib.parse import urlsplit
from pathlib import Path
import employers,contacts,gmail_hq as gmail,research
from fastapi import HTTPException
from pydantic import BaseModel,Field

gate=threading.Lock()
running=set()
BUSY=threading.Lock()
skip={'gmail.com','outlook.com','yahoo.com','hotmail.com','icloud.com','proton.me','live.com','outlook.sa','mail.com','protonmail.com','aol.com','googlemail.com','yandex.com','gmx.com','icloud.com','example.com','example.org','localhost'}
def init(c):
    c.execute('''CREATE TABLE IF NOT EXISTS recovery(account TEXT,mid TEXT,stamp INTEGER,result BLOB,
        PRIMARY KEY(account,mid))''')

def visible(current):
    key=contacts.owner(current)
    with contacts.db() as c:
        init(c)
        rows=c.execute('SELECT mid,stamp,result FROM recovery WHERE account=?',(key,)).fetchall()
    with BUSY:active={mid for k,mid in running if k==key}
    result={mid:{'at':stamp,**json.loads(gmail.protected(data,True))} for mid,stamp,data in rows}
    for m in active:result[m]={'type':'running','message':'Checking the employer’s site for another channel…'}
    return result

def search(addr,prior,discover=True):
    host=employers.base(addr.rsplit('@',1)[-1])
    if host in skip or not employers.official(host) or not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,63}',host):
        return dict(type='none',message='No verified company website for this address. No replacement guessed.')
    root='https://'+host+'/'
    known=employers.sites.get(host,{}).get('url','')
    pending=list(dict.fromkeys(u for u in (known,root,root+'careers',root+'contact-us') if u))
    checked=set();found={};portal='';route='';worked=0
    if discover:
        try:
            provider,items=research.search('site:'+host+' careers recruitment send your CV وظائف',8,False)
            for it in items:
                u=it['url']
                if u.startswith('https://') and employers.domain(u)==host and re.search(employers.RECRUIT,u+' '+it['title'],re.I):
                    pending.insert(0,u)
        except (OSError,ValueError,KeyError):pass
    while pending and len(checked)<5:
        url=pending.pop(0)
        if url in checked or not url.startswith('https://') or employers.domain(url)!=host:continue
        checked.add(url)
        try:page,body=employers.read(url)
        except Exception:continue
        worked+=1
        addresses,careers=employers.published(url,page,body)
        for a,(rank,proof) in addresses.items():
            if a==addr or a in prior or not employers.owned(a,host):continue
            if rank<2:found[a]=dict(type='recruitment',address=a,source=url,proof=proof,
                        message='Different published recruitment address. Not in local Sent history. Review before using.')
            elif not route:route=(a,url)
        if found:return next(iter(found.values()))
        if careers and (page.form or re.search(r'apply online|apply now|submit your (?:cv|application)|تقديم الطلب',body,re.I)):portal=url
        for u in reversed(employers.child_links(url,page)):
            if u not in checked:pending.insert(0,u)
    if portal:return dict(type='form',source=portal,message='No new recruitment email found. The employer has an application page.')
    if route:return dict(type='routing',address=route[0],source=route[1],message='General inbox only. Ask for HR details without attaching a CV.')
    return dict(type='none',message='No other published recruitment address found.' if worked else 'The employer site could not be read. Retry later.')

def run(current,mid,force):
    key=contacts.owner(current)
    with BUSY:
        if (key,mid) in running:return
        running.add((key,mid))
    try:
        with gate:
            if gmail.status()['account']!=current['session_id']:return
            with contacts.db() as c:
                init(c)
                detail=c.execute("SELECT detail FROM followup WHERE account=? AND mid=? AND kind='bounce' AND dismissed=0",(key,mid)).fetchone()
                old=c.execute('SELECT stamp FROM recovery WHERE account=? AND mid=?',(key,mid)).fetchone()
                prior={a[0] for a in c.execute('SELECT address FROM recipients WHERE account=?',(key,))}
            if not detail or (not force and old and old[0]>time.time()-7*86400):return
            addr=json.loads(gmail.protected(detail[0],True)).get('failed','')
            if addr not in prior:return
            result=search(addr,prior,discover=force)
            if result.get('type')=='recruitment':
                import pilot
                try:
                    if pilot.contacted(gmail.account(current['session_id']),result['address']):
                        result=dict(type='none',message='The alternative was already contacted. No new address found.')
                    else:result['message']='Published alternative. No matching Sent message found. Review before using.'
                except (HTTPException,OSError,KeyError,ValueError):
                    result['message']='Published alternative. Gmail check unavailable; verify before sending.'
            if gmail.status()['account']!=current['session_id']:return
            with contacts.db() as c:
                c.execute('INSERT OR REPLACE INTO recovery VALUES(?,?,?,?)',(key,mid,int(time.time()),gmail.protected(json.dumps(result,ensure_ascii=False).encode())))
    finally:
        with BUSY:running.discard((key,mid))

def pending(current):
    key=contacts.owner(current)
    with contacts.db() as c:
        init(c)
        ids=[x[0] for x in c.execute('''SELECT f.mid FROM followup f LEFT JOIN recovery r ON r.account=f.account AND r.mid=f.mid
          WHERE f.account=? AND f.kind='bounce' AND f.dismissed=0 AND (r.stamp IS NULL OR r.stamp<?)
          ORDER BY f.stamp DESC LIMIT 3''',(key,int(time.time())-7*86400))]
    for m in ids:
        if gmail.status()['account']!=current['session_id']:break
        try:run(current,m,False)
        except (HTTPException,OSError,ValueError,KeyError,contacts.sqlite3.Error):continue
