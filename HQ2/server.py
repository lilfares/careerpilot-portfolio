"""CareerPilot: single user, loopback only."""
from pathlib import Path
from contextlib import asynccontextmanager
import threading,webbrowser,sys,os,uvicorn
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
import gmail_hq as gmail, pilot, discovery, settings, followup, weekly, profile_cv

HOME=Path(__file__).resolve().parent/'ui'
URL='http://127.0.0.1:8765'
@asynccontextmanager
async def lifecycle(app):
    gmail.load()
    followup.start()
    weekly.start()
    try:yield
    finally:
        followup.shutdown()
        weekly.shutdown()
        discovery.stop()
app=FastAPI(lifespan=lifecycle,docs_url=None,redoc_url=None,openapi_url=None)
@app.exception_handler(RequestValidationError)
async def invalid(request,exc):
    return JSONResponse({'detail':'Check the fields and the size of your CV.'},422)

@app.middleware('http')
async def guard(request:Request,call_next):
    h=request.headers
    host=h.get('host')
    if host not in ('127.0.0.1:8765','localhost:8765'):return JSONResponse({},403)
    if request.url.path.startswith('/api/'):
        if h.get('x-hq')!='1' or h.get('sec-fetch-site','same-origin')!='same-origin' or (request.method!='GET' and h.get('origin')!='http://'+host):
            return JSONResponse({'detail':'Open CareerPilot on this computer.'},403)
        if int(h.get('content-length','0'))>8500000:return JSONResponse({'detail':'File too large.'},413)
    response=await call_next(request)
    response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Content-Security-Policy']="default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"
    return response
@app.get('/')
def index():return FileResponse(HOME/'index.html')
app.mount('/assets',StaticFiles(directory=HOME/'assets'))
app.include_router(pilot.router)
app.include_router(settings.router)
app.include_router(followup.router)
app.include_router(weekly.router)
@app.post('/api/cv')
def cv(req:profile_cv.Upload):return profile_cv.analyze(req)
@app.get('/api/account')
def account():
    a=gmail.status()
    if a['account']:
        user={'email':a['email']}
        a.update(pilot.history.status(user))
        a.update(pilot.history.scan_status(user))
    return a
@app.post('/api/connect')
def connect(raw:dict):
    result=gmail.connect(raw)
    followup.wake.set()
    return result
@app.post('/api/disconnect')
def disconnect():return gmail.disconnect()
@app.post('/api/start')
def start(req:discovery.Search):return discovery.start(req)
@app.get('/api/state')
def state(mode:str):return discovery.state(mode)
@app.post('/api/recheck')
def recheck(req:discovery.Recheck):return discovery.recheck(req)
@app.post('/api/stop')
def stop():return discovery.stop()

if __name__=='__main__':
    import socket
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1',8765))==0:
            import httpx
            try:
                if 'CareerPilot' in httpx.get(URL,trust_env=False,timeout=2).text:webbrowser.open(URL);sys.exit(0)
            except httpx.HTTPError:pass
            sys.exit('Port 8765 is in use. Close the old dashboard first.')
    threading.Timer(1.0,lambda:webbrowser.open(URL)).start()
    uvicorn.run(app,host='127.0.0.1',port=8765,access_log=False)
