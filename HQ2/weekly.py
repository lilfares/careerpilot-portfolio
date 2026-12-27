"""Opt-in local scheduling. Only public search terms are sent to search providers."""
import json,threading,time,os
from datetime import datetime,timezone,timedelta
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field
import discovery,gmail_hq as gmail,contacts
router=APIRouter(prefix='/api/weekly')
stop=threading.Event()
wake=threading.Event()
SA=timezone(timedelta(hours=3))
lock=threading.RLock()
status={}
def window(now):
    local=datetime.fromtimestamp(now,SA)
    sunday=(local-timedelta(days=(local.weekday()+1)%7)).replace(hour=8,minute=0,second=0,microsecond=0)
    if local<sunday:sunday-=timedelta(days=7)
    return int(sunday.timestamp())

class Plan(BaseModel):
    account:str=Field(max_length=80)
    profile:str=Field(max_length=2200,default='')
    enabled:bool=False
    local:bool=False
    goal:int=Field(default=25,ge=1,le=100)

def read(current):
    k=contacts.owner(current)
    with contacts.db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS weekly(account TEXT PRIMARY KEY, data BLOB, ran INTEGER DEFAULT 0)')
        row=c.execute('SELECT data,ran FROM weekly WHERE account=?',(k,)).fetchone()
    if not row:return {},0
    return json.loads(gmail.protected(row[0],True)),row[1]
def show(current):
    with lock:
        cfg,last=read(current)
        return dict(enabled=bool(cfg.get('enabled')),next=window(time.time())+7*86400,last=last,
                    **status.get(contacts.owner(current),{}))
@router.post('/state')
def state(req:Plan):return show(gmail.account(req.account))
@router.post('/set')
def configure(req:Plan):
    current=gmail.account(req.account)
    if req.enabled and not req.profile.strip():raise HTTPException(400,'Add your profile first.')
    with lock:
        cfg,last=read(current)
        value=req.model_dump(exclude={'account'})
        if not req.enabled:value={'enabled':False}
        if not cfg.get('enabled') and req.enabled:last=window(time.time())
        blob=gmail.protected(json.dumps(value).encode())
        with contacts.db() as c:
            c.execute('INSERT OR REPLACE INTO weekly(account,data,ran) VALUES(?,?,?)',(contacts.owner(current),blob,last))
        status.pop(contacts.owner(current),None)
    wake.set()
    return show(current)

def tick(now):
    token=gmail.status()['account']
    if not token:return
    with gmail.lock:
        if not gmail.session:return
        current=gmail.session.copy()
    key=contacts.owner(current)
    with lock:
        cfg,last=read(current)
        if not cfg.get('enabled') or last>=window(now) or discovery.active:return
        # Never interrupt or replace a manual search. Archive earlier verified results.
        q='Information Systems analyst OR junior software developer OR ERP consultant OR integration developer OR IT project coordinator OR business analyst'
        req=discovery.Search(mode='jobs',query=q,days=7,profile=cfg['profile'],local=cfg['local'],goal=cfg['goal'],account=token)
        discovery.start(req,automatic=True)
        with contacts.db() as c:
            c.execute('UPDATE weekly SET ran=? WHERE account=?',(int(now),key))
        status[key]={'note':'Weekly search started. View Jobs for results.'}

def loop():
    while not stop.is_set():
        try:tick(time.time())
        except Exception:
            with gmail.lock:
                if gmail.session:status[contacts.owner(gmail.session)]={'note':'Weekly search could not start. Check Gmail and local storage.'}
        wake.wait(60)
        wake.clear()
def start():
    stop.clear();wake.clear()
    threading.Thread(target=loop,daemon=True,name='weekly-search').start()
def shutdown():
    stop.set();wake.set()
