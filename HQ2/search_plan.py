"""Bounded local query planner; public search terms only, never contact data."""
import json,re,os,httpx
from pathlib import Path

def model():
    v=os.getenv('CAREERPILOT_OLLAMA_MODEL','').strip()
    if not v:
        try: v=(Path(__file__).resolve().parent.parent/'ollama-model.txt').read_text(encoding='utf-8-sig').strip()
        except OSError: pass
    return v or 'qwen3.5:4b'

def plan(query,mode):
    # A deterministic fallback always runs; AI is optional and must not block the first results.
    schema={'type':'object','properties':{'queries':{'type':'array','items':{'type':'string'},'maxItems':4}},'required':['queries']}
    try:
        result=httpx.post('http://127.0.0.1:11434/api/chat',trust_env=False,timeout=25,
          json={'model':model(),'think':False,'stream':False,'format':schema,'keep_alive':'5m',
                'options':{'temperature':0,'num_predict':160,'num_ctx':2048},
                'messages':[{'role':'system','content':'Generate four DIFFERENT short web search queries for finding real Saudi employers or jobs. Use English and Arabic, vary sector or source, keep the requested region and role. No invented employers, domains or email addresses. Prefer official careers, ERP vendors, startup companies, and employer job listings. Return JSON only.'},
                            {'role':'user','content':json.dumps({'search':query,'mode':mode},ensure_ascii=False)}]}).raise_for_status().json()
        obj=json.loads(result['message']['content'])
        out=[]
        for q in obj.get('queries',[])[:4]:
            if not isinstance(q,str):continue
            q=' '.join(q.split())
            if not 5<=len(q)<=160 or re.search(r'[@<>]|https?://|(?:password|token|secret|api.key)\s*[:=]',q,re.I):continue
            if not re.search(r'Saudi|KSA|Riyadh|Jeddah|Dammam|Khobar|السعودية|الرياض|جدة|الدمام|الخبر',q,re.I):continue
            if q.casefold() not in {s.casefold() for s in out}:out.append(q)
        return out
    except (httpx.HTTPError,ValueError,TypeError,KeyError,AttributeError):return []
