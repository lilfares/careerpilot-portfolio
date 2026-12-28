"""User-controlled, encrypted external AI settings. No key crosses into the browser again."""
import re,json,threading
from urllib.parse import urlsplit
from fastapi import HTTPException,APIRouter
from pydantic import BaseModel,Field
import httpx
import gmail_hq as gmail

router=APIRouter(prefix='/api/settings')
lock=threading.RLock()
class Config(BaseModel):
    endpoint:str=Field(max_length=320)
    model:str=Field(max_length=160)
    key:str=Field(default='',max_length=2048)

def path():return gmail.LOCAL.with_name('career-ai.dpapi')
def load():
    with lock:
        if not path().is_file():return {}
        try:return json.loads(gmail.protected(path().read_bytes(),True))
        except (OSError,ValueError,HTTPException):raise HTTPException(409,'Could not unlock the saved provider. Remove it and configure it again.') from None

@router.get('')
def status():
    cfg=load()
    return {'endpoint':cfg.get('endpoint',''),'model':cfg.get('model',''),'configured':bool(cfg.get('key'))}

@router.post('')
def save(req:Config):
    endpoint=req.endpoint.strip().rstrip('/')
    try:
        u=urlsplit(endpoint);host=u.hostname or ''
        valid=(u.scheme=='https' and u.port in (None,443) and not u.username and not u.password
               and re.fullmatch(r'[a-z0-9][a-z0-9.-]*\.[a-z]{2,63}',host)
               and not host.endswith(('.local','.internal','.localhost','.home','.lan'))
               and not u.query and not u.fragment and re.fullmatch(r'/[a-zA-Z0-9._/-]*chat/completions',u.path)
               and '..' not in u.path and '\\' not in endpoint and not re.search(r'\s',endpoint))
    except ValueError:valid=False
    if not valid:raise HTTPException(400,'Enter a public HTTPS chat/completions endpoint without credentials or query parameters.')
    model=req.model.strip()
    if not re.fullmatch(r'[a-zA-Z0-9._:/-]{1,160}',model):raise HTTPException(400,'Enter a model ID from your provider.')
    with lock:
        key=req.key.strip()
        if not key:
            old=load()
            if old.get('endpoint')==endpoint:key=old.get('key','')
        if not key or not re.fullmatch(r'[!-~]{1,2048}',key):raise HTTPException(400,'Enter an API key for this endpoint.')
        data=gmail.protected(json.dumps(dict(endpoint=endpoint,key=key,model=model)).encode())
        path().parent.mkdir(parents=True,exist_ok=True)
        tmp=path().with_suffix('.tmp')
        tmp.write_bytes(data);tmp.replace(path())
        return status()

@router.post('/remove')
def remove():
    with lock:path().unlink(missing_ok=True)
    return status()

def complete(messages):
    cfg=load()
    if not cfg:raise HTTPException(409,'Configure a provider in Settings first.')
    try:
        reply=httpx.post(cfg['endpoint'],headers={'Authorization':'Bearer '+cfg['key']},
                         json={'model':cfg['model'],'messages':messages,'stream':False},
                         timeout=20,trust_env=False,follow_redirects=False)
        if reply.status_code in (401,403):raise HTTPException(401,'Provider rejected the key or model access.')
        if reply.status_code==429:raise HTTPException(429,'Provider rate limit or quota reached.')
        reply.raise_for_status()
        msg=reply.json()['choices'][0]['message']['content']
        if not isinstance(msg,str) or not msg.strip():raise ValueError()
        return msg.strip()
    except (httpx.HTTPError,KeyError,IndexError,TypeError,ValueError):
        raise HTTPException(502,'AI request failed. Check the endpoint, model ID and provider availability.') from None

@router.post('/test')
def test():
    complete([{'role':'user','content':'Reply with OK.'}])
    return {'ok':True}

# Separate optional search credential; never conflate it with the writing model API.
class SearchKey(BaseModel):
    key:str=Field(max_length=2048)
def search_path():return gmail.LOCAL.with_name('career-search.dpapi')
def search_key():
    with lock:
        if not search_path().is_file():return ''
        try:return json.loads(gmail.protected(search_path().read_bytes(),True)).get('key','')
        except (OSError,ValueError,HTTPException):return ''
def search_usage():
    from datetime import datetime,timezone
    p=search_path().with_name('career-search-usage.json')
    month=datetime.now(timezone.utc).strftime('%Y-%m')
    try:
        info=json.loads(p.read_text(encoding='utf8'))
        count=int(info.get('used',0)) if info.get('month')==month else 0
    except (OSError,ValueError,TypeError):count=0
    return p,month,max(0,count)
def reserve_search():
    # Cap this app at 900 basic requests per UTC month. Use a free-only Tavily account.
    with lock:
        p,month,count=search_usage()
        if count>=900:return False
        try:
            p.parent.mkdir(parents=True,exist_ok=True)
            tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps({'month':month,'used':count+1}),encoding='utf8');tmp.replace(p)
            return True
        except OSError:return False
@router.get('/search')
def search_status():
    with lock:
        return {'configured':bool(search_key()),'used':search_usage()[2],'limit':900}
@router.post('/search')
def save_search(req:SearchKey):
    key=req.key.strip()
    if not re.fullmatch(r'tvly-[A-Za-z0-9_-]{8,2040}',key):raise HTTPException(400,'Enter a Tavily API key.')
    with lock:
        p=search_path();p.parent.mkdir(parents=True,exist_ok=True)
        tmp=p.with_suffix('.tmp');tmp.write_bytes(gmail.protected(json.dumps({'key':key}).encode()));tmp.replace(p)
        import research
        research._tavily_blocked_until=0.0
        return search_status()
@router.post('/search/remove')
def remove_search():
    with lock:search_path().unlink(missing_ok=True)
    return search_status()
@router.post('/search/test')
def test_search():
    import research
    if not search_key():raise HTTPException(409,'Save a Tavily key first.')
    rows=research.tavily('Saudi Arabia information technology companies',3,False)
    if not rows:raise HTTPException(502,'Tavily did not return results. Check the key or quota. Other search sources still work.')
    return {'ok':True,**search_status()}

# Optional second search provider: Serper's initial free credit balance is not a monthly allowance.
def serper_path():return gmail.LOCAL.with_name('career-serper.dpapi')
def serper_key():
    with lock:
        if not serper_path().is_file():return ''
        try:return json.loads(gmail.protected(serper_path().read_bytes(),True)).get('key','')
        except (OSError,ValueError,HTTPException):return ''
def serper_usage():
    p=serper_path().with_name('career-serper-usage.json')
    try:used=int(json.loads(p.read_text(encoding='utf8')).get('used',0))
    except (OSError,ValueError,TypeError):used=0
    return p,max(0,used)
def reserve_serper():
    with lock:
        p,used=serper_usage()
        if used>=2400:return False
        try:
            p.parent.mkdir(parents=True,exist_ok=True)
            tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps({'used':used+1}),encoding='utf8');tmp.replace(p)
            return True
        except OSError:return False
@router.get('/serper')
def serper_status():
    return {'configured':bool(serper_key()),'used':serper_usage()[1],'limit':2400}
@router.post('/serper')
def save_serper(req:SearchKey):
    key=req.key.strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{12,2048}',key):raise HTTPException(400,'Enter a valid Serper API key.')
    with lock:
        p=serper_path();p.parent.mkdir(parents=True,exist_ok=True)
        tmp=p.with_suffix('.tmp');tmp.write_bytes(gmail.protected(json.dumps({'key':key}).encode()));tmp.replace(p)
        import research
        research._serper_blocked_until=0.0
        return serper_status()
@router.post('/serper/remove')
def remove_serper():
    with lock:serper_path().unlink(missing_ok=True)
    return serper_status()
@router.post('/serper/test')
def test_serper():
    import research
    if not serper_key():raise HTTPException(409,'Save a Serper key first.')
    if not research.serper('Saudi Arabia information technology companies',3,False):raise HTTPException(502,'Serper did not return results. Check your key and balance.')
    return {'ok':True,**serper_status()}
