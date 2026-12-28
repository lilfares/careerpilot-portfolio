"""Local cache of public search candidates, never credentials or mailbox data."""
import hashlib,json,sqlite3,time
from contextlib import closing
from pathlib import Path
import os

def path():
    import gmail_hq
    return gmail_hq.LOCAL.parent/'search-candidates.sqlite3'
def key_for(query,limit,jobs,local,google,days,prefer_tavily,allow_tavily,prefer_serper):
    return hashlib.sha256(json.dumps([query.casefold().strip(),limit,jobs,local,google,days,prefer_tavily,allow_tavily,prefer_serper]).encode()).hexdigest()
def db():
    p=path();p.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(p,timeout=3)
    c.execute('CREATE TABLE IF NOT EXISTS results (key TEXT PRIMARY KEY, stamp INTEGER, provider TEXT, rows TEXT)')
    return c
def get(key,jobs):
    try:
        with closing(db()) as c,c:
            item=c.execute('SELECT stamp,provider,rows FROM results WHERE key=?',(key,)).fetchone()
        if not item or time.time()-item[0]>(3600 if jobs else 86400):return None
        rows=json.loads(item[2])
        if not isinstance(rows,list) or not rows:return None
        return 'Cached '+item[1],rows
    except (sqlite3.Error,OSError,ValueError,TypeError):return None
def put(key,provider,rows):
    # Store URLs and short snippets only. Every recruitment address is still checked against source evidence.
    cleaned=[{k:r.get(k,'') for k in ('url','title','snippet')} for r in rows[:20] if isinstance(r,dict) and r.get('url')]
    if not cleaned:return
    try:
        with closing(db()) as c,c:
            c.execute('INSERT OR REPLACE INTO results VALUES(?,?,?,?)',(key,int(time.time()),provider,json.dumps(cleaned,ensure_ascii=False)))
            c.execute('DELETE FROM results WHERE stamp<?',(int(time.time())-7*86400,))
            c.execute('DELETE FROM results WHERE key IN (SELECT key FROM results ORDER BY stamp DESC LIMIT -1 OFFSET 2000)')
    except (sqlite3.Error,OSError):pass
