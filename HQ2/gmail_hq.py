"""Local Gmail client. Only the user's desktop OAuth application can authorize access.
No mailbox contents are written to disk. Tokens are saved with Windows DPAPI outside Git.
"""
import base64,copy
from upload_data import unpack
import ctypes
import hashlib
import json
import os
import re
import secrets
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate, make_msgid, parseaddr
from html.parser import HTMLParser
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlencode, urlsplit, parse_qs
import httpx
import ssl

# Use Windows trusted root certificates; certificate verification remains enabled.
GOOGLE_TLS = ssl.create_default_context()
from fastapi import HTTPException

SCOPE = 'https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send'
AUTH = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN = 'https://oauth2.googleapis.com/token'
API = 'https://gmail.googleapis.com/gmail/v1/users/me/'
LOCAL = Path(os.getenv('LOCALAPPDATA', str(Path.home()))) / 'PersonalAI' / 'gmail.dpapi'
lock = threading.RLock()
session = None
pending = None
warning = ''
requests = {}
ID = re.compile(r'[a-zA-Z0-9_-]{1,100}')


def error(message, status=400):
    return HTTPException(status, message)


def protected(data, decrypt=False):
    """Use current Windows account, never machine-wide protection or plaintext fallback."""
    if os.name != 'nt':
        raise error('Gmail storage requires Windows on this build.')
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('size',wintypes.DWORD), ('ptr',ctypes.c_void_p)]
    raw = ctypes.create_string_buffer(data)
    src = Blob(len(data),ctypes.addressof(raw))
    dst = Blob()
    dll = ctypes.WinDLL('crypt32',use_last_error=True)
    func = dll.CryptUnprotectData if decrypt else dll.CryptProtectData
    func.argtypes = [ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,
                     ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    func.restype = wintypes.BOOL
    if not func(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dst)):
        raise error('Windows could not unlock this Gmail connection. Reconnect on this Windows account.')
    try:
        return ctypes.string_at(dst.ptr,dst.size)
    finally:
        free = ctypes.WinDLL('kernel32').LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        free(dst.ptr)


def persist(data):
    encrypted = protected(json.dumps(data).encode())
    LOCAL.parent.mkdir(parents=True,exist_ok=True)
    tmp = LOCAL.with_suffix('.tmp')
    tmp.write_bytes(encrypted)
    tmp.replace(LOCAL)


def load():
    global session, warning
    with lock:
        session = None
        warning = ''
        requests.clear()
        if LOCAL.is_file():
            try:
                session = json.loads(protected(LOCAL.read_bytes(),True))
                session['session_id'] = secrets.token_urlsafe(18)
            except (OSError, HTTPException, ValueError, KeyError, TypeError):
                warning = 'Cannot open the saved Gmail connection. Reconnect from CareerPilot.'


def saved_client():
    return session.get('client') if session else None

def status():
    with lock:
        return {'can_reconnect':bool(saved_client()),'email':session['email'] if session else '', 'pending':pending is not None,
                'error':warning, 'account':session['session_id'] if session else ''}


def credentials(raw):
    data = raw.get('installed') if isinstance(raw,dict) else None
    if not isinstance(data,dict):
        raise error('Choose the JSON for a Desktop app OAuth client, not a Web application or API key.')
    key, secret = data.get('client_id'),data.get('client_secret')
    if not isinstance(key,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{5,150}\.apps\.googleusercontent\.com', key) or not isinstance(secret,str) or not 5<=len(secret)<=300:
        raise error('Invalid Google Desktop OAuth client file.')
    return {'client_id':key, 'client_secret':secret}


def grant(fields):
    try:
        response = httpx.post(TOKEN,data=fields,timeout=18,trust_env=False,follow_redirects=False,verify=GOOGLE_TLS)
        if response.status_code in (400,401,403):
            raise error('Google authorization expired or was refused. Connect Gmail again.',401)
        response.raise_for_status()
        result = response.json()
        if 'scope' in result and not set(SCOPE.split()).issubset(result['scope'].split()) and 'https://www.googleapis.com/auth/gmail.modify' not in result['scope'].split():
            raise error('Gmail permission was not granted. Connect again and review access.')
        return {'access':result['access_token'],'expiry':time.time()+int(result['expires_in'])-60,
                **({'refresh':result['refresh_token']} if result.get('refresh_token') else {})}
    except (httpx.HTTPError,ValueError,KeyError,TypeError):
        raise error('Google sign-in could not finish. Check your connection and retry.',502)


def call(access, path, method='GET', params=None, payload=None):
    try:
        resp = httpx.request(method,API+path,headers={'Authorization':'Bearer '+access},
                             params=params,json=payload,timeout=20,trust_env=False,follow_redirects=False,verify=GOOGLE_TLS)
        if resp.status_code==401:
            raise error('Gmail authorization expired. Reconnect in CareerPilot.',401)
        if resp.status_code==403:
            raise error('Gmail refused access. Check that the Gmail API is enabled and this account has permission.',403)
        if resp.status_code==429:
            raise error('Gmail rate limit reached. Wait and refresh.',429)
        if resp.status_code==404:
            raise error('Message no longer available. Refresh CareerPilot.',404)
        if resp.status_code==400:
            raise error('Gmail rejected the request. Check your search, address or message.',400)
        if method=='GET' and resp.status_code>=500:
            raise error('Gmail is temporarily unavailable (HTTP '+str(resp.status_code)+'). Retry the read later.',502)
        resp.raise_for_status()
        result=resp.json()
        if not isinstance(result,dict):raise ValueError()
        return result
    except (httpx.HTTPError,ValueError):
        if method=='GET':
            raise error('Gmail read failed. Check the connection or retry the Sent check. Nothing was sent.',502)
        raise error('Gmail did not confirm the request. Check Gmail before retrying a change.',502)


def account(expected):
    global warning
    with lock:
        if not session or expected!=session['session_id']:
            raise error('Connect Gmail or refresh Mail to use the current account.',409)
        if session['expiry']<=time.time():
            try:session.update(grant({**session['client'],'grant_type':'refresh_token','refresh_token':session['refresh']}))
            except HTTPException as exc:
                if exc.status_code==401:
                    warning='Google authorization expired. Use Reconnect Gmail.'
                raise
            persist(session)
        return session.copy()


def exchange(client,code,verifier,redirect):
    token = grant({**client,'code':code,'code_verifier':verifier,'redirect_uri':redirect,'grant_type':'authorization_code'})
    if not token.get('refresh'):
        raise error('Google did not issue offline access. Try connecting again.')
    email = call(token['access'],'profile')['emailAddress']
    return {**token,'client':client,'email':email,'session_id':secrets.token_urlsafe(18)}


def connect(raw):
    global pending, warning
    client = saved_client() if not raw else credentials(raw)
    if not client:raise error('Choose your Google Desktop OAuth client file once to connect.')
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    class Callback(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_GET(self):
            global session, pending, warning
            u = urlsplit(self.path)
            args = parse_qs(u.query)
            if self.headers.get('Host') != addr or u.path != '/' or not secrets.compare_digest(args.get('state',[''])[0].encode(),state.encode()):
                self.send_error(400,'Invalid sign-in response.')
                return
            result = 'Sign-in not completed. Return to CareerPilot.'
            try:
                if not args.get('code'): raise error('Google sign-in was cancelled.')
                data = exchange(client,args['code'][0],verifier,redirect)
                with lock:
                    if pending!=state: raise error('Sign-in cancelled.')
                    persist(data)
                    session,warning = data,''
                    requests.clear()
                result = 'Gmail connected. Close this tab and return to CareerPilot.'
            except Exception as exc:
                with lock:
                    if pending==state:
                        warning = exc.detail if isinstance(exc,HTTPException) else 'Could not save Gmail authorization.'
            finally:
                finished.set()
            self.send_response(200)
            self.send_header('Cache-Control','no-store')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Type','text/plain; charset=utf-8')
            self.end_headers()
            self.wfile.write(result.encode())
    with lock:
        if pending: raise error('A Google sign-in is already in progress.',409)
        if os.name != 'nt': raise error('Connect Gmail on the Windows laptop.')
        listener = HTTPServer(('127.0.0.1',0),Callback)
        listener.timeout = 0.5
        addr = '127.0.0.1:'+str(listener.server_port)
        redirect = 'http://'+addr+'/'
        finished = threading.Event()
        pending, warning = state,''
    url = AUTH+'?'+urlencode({'client_id':client['client_id'],'response_type':'code','scope':SCOPE,
              'redirect_uri':redirect, 'state':state, 'code_challenge':challenge,'code_challenge_method':'S256',
              'access_type':'offline','prompt':'consent select_account'})
    def listen():
        global pending, warning
        try:
            deadline=time.monotonic()+240
            while not finished.is_set() and time.monotonic()<deadline and pending==state:
                listener.handle_request()
        finally:
            listener.server_close()
            with lock:
                if pending==state:
                    pending=None
                    if not finished.is_set():warning='Sign-in timed out. Try again.'
    threading.Thread(target=listen,daemon=True).start()
    if not webbrowser.open(url):
        with lock: pending=None
        raise error('Could not open your default browser. Check Windows browser settings.')
    return {'pending':True}


def disconnect():
    global session, pending, warning
    with lock:
        LOCAL.unlink(missing_ok=True)
        pending, session, warning = None,None,''
        requests.clear()
    return {'removed':True}


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [],0
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','head','template'): self.hidden+=1
        if tag in ('div','p','br','li','tr','blockquote'): self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style','head','template'): self.hidden=max(0,self.hidden-1)
    def handle_data(self,data):
        if not self.hidden: self.parts.append(data)


def body_text(payload):
    texts = {}
    files = []
    def visit(part,depth=0):
        if depth>14:return
        if part.get('filename'):
            files.append(part['filename'][:220])
            return
        for child in part.get('parts',[]):visit(child,depth+1)
        mime = part.get('mimeType','').lower()
        data = part.get('body',{}).get('data')
        if not data or mime not in ('text/plain','text/html'):return
        try:
            raw=base64.urlsafe_b64decode(data+'===')
        except ValueError:return
        text=raw.decode('utf-8','replace')
        if mime=='text/html':
            parser=TextExtractor()
            parser.feed(text)
            text=''.join(parser.parts)
        texts.setdefault(mime,[]).append(text)
    visit(payload)
    text='\n'.join(texts.get('text/plain') or texts.get('text/html') or [])
    return re.sub(r'\n\s*\n\s*\n','\n\n',text).strip(),files


def message(access, ident, details=False):
    if not ID.fullmatch(ident):raise error('Invalid message ID.')
    fields='id,threadId,labelIds,snippet,internalDate,payload(headers)'
    raw=call(access,'messages/'+ident,params={'format':'full'} if details else {'format':'metadata',
         'metadataHeaders':['From','Subject','Date'],'fields':fields})
    payload=raw.get('payload',{})
    headers={h['name'].lower():h['value'] for h in payload.get('headers',[])}
    row={'id':raw['id'],'thread':raw.get('threadId',''),'subject':headers.get('subject',''),
         'sender':headers.get('from',''),'date':int(raw.get('internalDate',0)),
         'labels':raw.get('labelIds',[]),'snippet':raw.get('snippet','')}
    if details:
        body,files=body_text(payload)
        row.update(body=body[:100000],truncated=len(body)>100000,files=files,
                   reply_to=parseaddr(headers.get('reply-to') or row['sender'])[1],
                   message_id=headers.get('message-id',''),references=headers.get('references',''))
    return row


def address(addr):
    addr=addr.strip()
    if len(addr)>254 or not re.fullmatch(r"[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,63}",addr):
        raise error('Enter a single email address, such as name@example.com.')
    return addr


def compose(current,recipient,subject,body,reply):
    if not body.strip() or not subject.strip() or '\n' in subject or '\r' in subject:
        raise error('Provide a subject and message body.')
    msg=EmailMessage(policy=SMTP)
    msg['From']=current['email']
    msg['To']=address(recipient)
    msg['Subject']=subject.strip()
    msg['Date']=formatdate(localtime=True)
    msg['Message-ID']=make_msgid(domain=current['email'].split('@')[-1])
    msg.set_content(body)
    payload={}
    if reply:
        source=message(current['access'],reply,True)
        mid=source['message_id']
        if not re.fullmatch(r'<[^<>\s]+@[^<>\s]+>',mid) or not source['thread']:
            raise error('This message cannot be threaded. Use Compose for a new email.')
        if source['reply_to'].casefold()!=recipient.strip().casefold():
            raise error('The recipient changed. Use Compose to send to a different address.')
        msg['In-Reply-To']=mid
        refs=re.findall(r'<[^<>\s]+@[^<>\s]+>',source['references'])[-12:]
        msg['References']=' '.join(refs+[mid])
        payload['threadId']=source['thread']
    return msg,payload


def issue(current,kind,payload,detail):
    with lock:
        if not session or current['session_id']!=session['session_id']:raise error('Account changed.',409)
        now=time.monotonic()
        for key in list(requests):
            if requests[key][0]<now:requests.pop(key)
        if len(requests)>=5:requests.pop(next(iter(requests)))
        ticket=secrets.token_urlsafe(24)
        requests[ticket]=(now+300,current['session_id'],kind,payload)
    return {'kind':kind,'ticket':ticket,'email':current['email'],**detail}


def execute(current,ticket,kind_required=None,check=None):
    with lock:
        pending_action=requests.pop(ticket,None)
        if not pending_action or pending_action[0]<time.monotonic() or pending_action[1]!=current['session_id']:
            raise error('Preview expired or already used. Review the action again.',409)
        _,_,kind,payload=pending_action
        if (kind_required and kind!=kind_required) or (kind=='applications' and not check):
            raise error('Use the correct review screen.',409)
        if not session or current['session_id']!=session['session_id']:raise error('Account changed.',409)
    if kind in ('send','applications'):
        sent=[]
        recipients,blobs=payload[:2]
        feedback=payload[2] if kind=='applications' else {}
        companies=payload[3] if kind=='applications' and len(payload)>3 else {}
        for addr,(draft,meta) in recipients:
            try:
                current=account(current['session_id'])
                if check and check(current,addr):
                    raise error('A previous message appeared in Sent. Check your mailbox before continuing.',409)
                msg=copy.deepcopy(draft)
                for name,raw,typ in blobs:
                    main,sub=typ.split('/')
                    msg.add_attachment(raw,maintype=main,subtype=sub,filename=name)
                mime={**meta,'raw':base64.urlsafe_b64encode(msg.as_bytes()).decode('ascii')}
                result=call(current['access'],'messages/send','POST',payload=mime)
                if not result.get('id'):raise error('Gmail did not confirm sending. Check Sent before retrying.',502)
            except HTTPException as exc:
                return {'kind':kind,'count':len(sent),'sent':sent,'failed':addr,'error':exc.detail}
            sent.append(addr)
            try:
                import contacts
                if kind=='applications':
                    contacts.accepted(current,addr,result,companies.get(addr,''))
                    if addr in feedback:contacts.learn(current,*feedback[addr])
            except (OSError,contacts.sqlite3.Error):
                return {'kind':kind,'count':len(sent),'sent':sent,'failed':addr,'error':'Gmail accepted this message but the local contact log failed. Check Sent before retrying.'}
        return {'kind':'send','count':len(sent),'sent':sent}
    raise error('Unsupported operation.')
