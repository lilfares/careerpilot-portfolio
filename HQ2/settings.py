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
