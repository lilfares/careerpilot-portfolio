"""Small local search ranker. Track observed yields, not pages or personal information."""
import re,sqlite3,threading
from collections import Counter
import contacts
lock=threading.Lock()
def family(q):
    if not isinstance(q,str):return 'directory'
    if re.search(r'[أ-ي]',q):return 'arabic'
    if re.search(r'site:|@',q):return 'domain'
    if 'send your' in q:return 'application'
    if re.search(r'startup|join us',q):return 'companies'
    return 'general'
def db(c):
    c.execute('''CREATE TABLE IF NOT EXISTS search_feedback(
        account TEXT, category TEXT, pages INTEGER, hits INTEGER,
        PRIMARY KEY(account,category))''')
def order(terms,key):
    if not key:return terms
    with contacts.db() as c:
        db(c)
        stats={t:(n,h) for t,n,h in c.execute('SELECT category,pages,hits FROM search_feedback WHERE account=?',(key,))}
    def merit(q):
        n,h=stats.get(family(q),(0,0))
        return (h+2)/(n+12)
    result=[]
    # Keep a mix of languages and cities and never replace the first search.
    for i in range(0,len(terms),6):
        part=terms[i:i+6]
        result.extend(sorted(part,key=lambda q:-merit(q)))
    return result
def record(key,q,checked,hits):
    if not key or not checked or not isinstance(q,str):return
    with contacts.db() as c:
        db(c)
        c.execute('''INSERT INTO search_feedback VALUES(?,?,?,?)
               ON CONFLICT(account,category) DO UPDATE SET
               pages=pages+excluded.pages,hits=hits+excluded.hits''',(key,family(q),checked,hits))
