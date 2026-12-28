"""Official Odoo Saudi partner list; collect company websites, not email addresses."""
import re, threading, time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit,urljoin,unquote
import pilot,research

BASE='https://www.odoo.com/partners/country/saudi-arabia-185'
_lock=threading.Lock()
_cursor=0
_cache={}
def _listing(url):
    p=pilot.Listing();p.feed(pilot.page(url));p.close();return p

def _website(path):
    with _lock:
        saved=_cache.get(path)
        if saved and time.monotonic()-saved[0]<86400:return saved[1]
    try:
        p=_listing('https://www.odoo.com'+path)
        name=p.meta.get('og:title','').split('|')[0].strip() or unquote(path.rsplit('/',1)[-1]).rsplit('-',1)[0].replace('-',' ')
        candidates={}
        exclude=('odoo.com','odoo.sh','odoo.fm','linkedin.com','facebook.com','instagram.com','github.com','twitter.com','x.com','youtube.com','tiktok.com','wa.me','whatsapp.com','google.com','apps.apple.com','play.google.com')
        for link,label in p.links:
            u=research.public_link(link)
            if not u or not u.startswith('https://'):continue
            host=urlsplit(u).hostname
            if any(host==x or host.endswith('.'+x) for x in exclude):continue
            # On a vendor profile, prefer an explicit Website link; otherwise a hostname corroborated by repeated links.
            label=' '.join(label.split()).casefold()
            score=5 if label in ('website','site web','الموقع الإلكتروني') else 2 if 'contact' in label or unquote(urlsplit(u).path).lower().endswith('contactus') else 1
            root='https://'+host+'/'
            candidates[root]=candidates.get(root,0)+score
        result=None
        if candidates:
            url,score=max(candidates.items(),key=lambda v:v[1])
            if score>=2:result={'url':url,'title':name[:150],'snippet':'Saudi Arabia ERP software partner','directory_source':'https://www.odoo.com'+path}
        with _lock:_cache[path]=(time.monotonic(),result)
        return result
    except (OSError,ValueError,AttributeError,TypeError):return None

def discover(query):
    # Small bounded read-only batches; never fetch a contact from Odoo itself.
    global _cursor
    with _lock:
        offset=_cursor;_cursor+=1
    page=offset%10+1
    url=BASE if page==1 else BASE+'/page/'+str(page)
    try:
        p=_listing(url)
        paths=list(dict.fromkeys(urlsplit(x).path for x,_ in p.links if re.fullmatch(r'/partners/[^/]+-\d+',urlsplit(x).path) and '/country/' not in x))
        if not paths:return []
        start=((offset//10)*8)%len(paths)
        chosen=(paths+paths)[start:start+8]
        with ThreadPoolExecutor(max_workers=3) as ex:results=list(ex.map(_website,chosen))
        return list({r['url']:r for r in results if r}.values())
    except Exception:return []
