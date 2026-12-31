'use strict';
const $=id=>document.getElementById(id), show=(id,yes)=>$(id).hidden=!yes;
const el=(tag,text='',cls='')=>{const n=document.createElement(tag);n.textContent=text;n.className=cls;return n};
const button=(label,fn)=>{const b=el('button',label,'link');b.onclick=fn;return b};
const press=(id,on)=>$(id).setAttribute('aria-pressed',String(on));
const open=id=>$(id).showModal();
let mode='jobs',account={},view='find',state={},queue=new Map(),cv=null,review=null,timer,locked=false;
const providers={openai:'https://api.openai.com/v1/chat/completions',gemini:'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',groq:'https://api.groq.com/openai/v1/chat/completions',openrouter:'https://openrouter.ai/api/v1/chat/completions'};
$('engine').value=localStorage.getItem('careerSearch')||'web';
$('engine').onchange=()=>{localStorage.setItem('careerSearch',$('engine').value);show('localHelp',$('engine').value!=='web')};
$('provider').onchange=()=>{$('endpoint').value=providers[$('provider').value]||'';$('key').value='';$('model').value='';$('providerStatus').textContent='Save to use this provider.'};
function displayProvider(cfg){
 $('provider').value=Object.keys(providers).find(k=>providers[k]===cfg.endpoint)||(cfg.endpoint?'custom':'openai');
 $('endpoint').value=cfg.endpoint||providers.openai;$('model').value=cfg.model||'';$('key').value='';
 $('key').placeholder=cfg.configured?'Stored · leave blank to keep for this endpoint':'Enter your provider key';
 $('providerStatus').textContent=cfg.configured?'Saved: '+cfg.model:'No external provider connected.';
 $('testProvider').disabled=!cfg.configured;show('removeProvider',cfg.configured)
}
function showSearchKey(cfg){$('searchKey').value='';$('searchKeyStatus').textContent=(cfg.configured?'Tavily enabled':'No Tavily key')+' · '+cfg.used+'/'+cfg.limit+' local searches this month';$('testSearchKey').disabled=!cfg.configured;$('removeSearchKey').disabled=!cfg.configured}
$('saveSearchKey').onclick=action(async()=>{showSearchKey(await api('settings/search',{key:$('searchKey').value}))});
$('testSearchKey').onclick=action(async()=>{showSearchKey(await api('settings/search/test',{}));$('searchKeyStatus').textContent+=' · Connection confirmed'});
$('removeSearchKey').onclick=action(async()=>{showSearchKey(await api('settings/search/remove',{}))});
function showSerper(cfg){$('serperKey').value='';$('serperStatus').textContent=(cfg.configured?'Serper enabled':'No Serper key')+' · '+cfg.used+'/'+cfg.limit+' local searches (initial balance)';$('testSerper').disabled=!cfg.configured;$('removeSerper').disabled=!cfg.configured}
$('saveSerper').onclick=action(async()=>{showSerper(await api('settings/serper',{key:$('serperKey').value}))});
$('testSerper').onclick=action(async()=>{showSerper(await api('settings/serper/test',{}));$('serperStatus').textContent+=' · Connection confirmed'});
$('removeSerper').onclick=action(async()=>{showSerper(await api('settings/serper/remove',{}))});
$('settings').onclick=action(async()=>{open('settingsBox');show('localHelp',$('engine').value!=='web');showSearchKey(await api('settings/search'));showSerper(await api('settings/serper'));displayProvider(await api('settings'))});
$('settingsBox').onclose=()=>{$('key').value='';$('searchKey').value='';$('serperKey').value=''};
$('settingsForm').onsubmit=action(async()=>{
 const data={endpoint:$('endpoint').value,model:$('model').value,key:$('key').value};
 displayProvider(await api('settings',data));
});
$('testProvider').onclick=action(async()=>{$('providerStatus').textContent='Testing saved provider…';await api('settings/test',{});$('providerStatus').textContent='Connection successful.'});
$('removeProvider').onclick=action(async()=>{displayProvider(await api('settings/remove',{}));$('ai').value=''});
const defaults={jobs:'Information Systems analyst OR software developer OR ERP consultant OR integration OR IT project coordinator',companies:'software development companies in Riyadh'};
const example='I’m Alex Candidate. Example profile only: Information Systems graduate with SQL, Python, JavaScript and REST API skills. I developed a sample application and analyzed business requirements.';
let profile=localStorage.getItem('careerProfile')||example;
function alertMsg(msg){
 const box=document.querySelector('dialog[open]');
 if(box){let p=box.querySelector('[role=alert]');if(!p){p=el('p');p.setAttribute('role','alert');box.prepend(p)}p.textContent=msg;return}
 $('alert').textContent=msg;show('alert',!!msg);
}
async function api(path,data){
 const opt={headers:{'X-HQ':'1'},cache:'no-store'};
 if(data!==undefined){opt.method='POST';opt.headers['Content-Type']='application/json';opt.body=JSON.stringify(data)}
 const res=await fetch('/api/'+path,opt);const out=await res.json();
 if(!res.ok)throw Error(out.detail||'Request failed. Check the local server.');
 return out;
}
const mail=(path,data={})=>api('pilot/'+path,{account:account.account,...data});
function action(fn){return async e=>{
 e?.preventDefault();if(locked)return;
 locked=true;alertMsg('');
 const target=e?.currentTarget;if(target)target.disabled=true;
 try{await fn(e)}catch(err){alertMsg(err.message)}finally{locked=false;if(target)target.disabled=false}
}}
function reset(){
 show('review',false);show('composer',true);review=null;
 $('n').textContent=queue.size||'';
 $('queue').replaceChildren(...[...queue.values()].map(row=>{
  const d=el('div');d.append(el('strong',row.company),el('p',row.to+' · '+row.role+(row.pending?' · Gmail check pending':'')),button('Remove',()=>{queue.delete(row.to);reset();render()}));return d;
 }));
 $('batchNote').textContent=queue.size?queue.size+' selected · Up to 50 separate emails per batch.':'Select recruitment addresses in Find opportunities or import a contacts CSV.';
 $('draft').disabled=!queue.size;
}
function tab(name){
 if(locked)return;view=name;press('find',name==='find');press('send',name==='send');press('inboxTab',name==='inbox');show('searchPane',name==='find');show('sendPane',name==='send');show('inboxPane',name==='inbox');alertMsg('');
 window.scrollTo(0,0);
}
$('find').onclick=()=>tab('find');$('send').onclick=()=>tab('send');
function choose(row,selected){
 if(selected&&queue.size>=50){alertMsg('This batch is full. Review the 50 selected addresses first.');return}
 if(selected&&(row.manual||row.fit&&row.fit!=='general')&&!confirm(row.context+' Add for review?'))return;
 if(selected)queue.set(row.to,row);else queue.delete(row.to);
 reset();render();
}
function directLinks(){
 const term=$('query').value.trim()||defaults[mode];
 const q=encodeURIComponent((mode==='jobs'?'('+term+')':term)+' Saudi Arabia '+(mode==='companies'?'careers recruitment email':'junior jobs'));
 $('linkedin').textContent=mode==='jobs'?'LinkedIn ↗':'LinkedIn via Google ↗';
 $('linkedin').href=mode==='jobs'?'https://www.linkedin.com/jobs/search/?keywords='+encodeURIComponent(term)+'&location=Saudi%20Arabia&f_TPR=r'+(Number($('days').value||7)*86400):'https://www.google.com/search?q='+q+'+site%3Alinkedin.com%2Fcompany';
 $('google').href='https://www.google.com/search?q='+q+(mode==='jobs'?'&tbs=qdr:d'+($('days').value||7):'');
 $('bayt').textContent='Bayt via Google ↗';
 $('bayt').href='https://www.google.com/search?q='+q+'+site%3Abayt.com';
 show('bayt',mode==='jobs');show('english',mode==='companies');show('arabic',mode==='companies');
 const search='https://www.google.com/search?q=';
 $('english').href=search+encodeURIComponent(term+' "send your CV" careers site:sa');
 $('arabic').href=search+encodeURIComponent('الرياض شركات البرمجيات "السيرة الذاتية" التوظيف site:sa');
}
$('query').oninput=$('days').onchange=directLinks;
function render(){
 const rows=state.rows||[];
 const savedCount=mode==='companies'?(state.leads||[]).filter(x=>x.kind==='snapshot'&&x.fit==='general').length:0;
 const routeCount=rows.filter(r=>r.fit==='routing').length;
 $('count').textContent=state.query?(mode==='jobs'?rows.length+' jobs':(rows.length-routeCount)+' recruitment contacts'+(routeCount?' + '+routeCount+' general inboxes (review only)':''))+(state.goal?' / '+state.goal+' requested':'')+(savedCount?' · '+savedCount+' published contacts to check':''):'';
 const stored=state.leads||[];
 const published=stored.filter(r=>r.kind==='snapshot'&&r.fit==='general');
 const leads=stored.filter(r=>r.kind!=='snapshot'||r.fit!=='general');
 show('published',!!published.length);
 $('publishedCount').textContent=published.length+' published contacts · Not rechecked live';
 const recent=JSON.stringify([published,Array.from(queue.keys())]);
 if($('publishedRows').dataset.contents!==recent){
   $('publishedRows').dataset.contents=recent;
   $('publishedRows').replaceChildren(...published.map(r=>{
    const section=el('article','','notice');
    const a=el('a','Employer page ↗');a.href=r.source;a.target='_blank';a.rel='noopener noreferrer';
    section.append(el('h3',r.title),el('p',[r.location,r.sector,'Source checked '+(r.checked||'previously')].filter(Boolean).join(' · ')),
      el('strong',r.address),el('p',r.reason));
    if(r.proof) section.append(el('p','Source: “'+r.proof+'”','proof'));
    const actions=el('div','','actions');actions.append(a);
    const status=el('p');status.setAttribute('role','status');
    if(r.fit!=='general'){section.append(actions);return section}
    const b=button(queue.has(r.address)?'In batch':'Check and add',action(async()=>{
      if(!requireAccount())return;
      status.textContent='Checking the employer page and Gmail…';
      try{const confirmed=await api('recheck',{host:r.host,account:account.account,profile});
          choose(confirmed,true);status.textContent=queue.has(confirmed.to)?confirmed.pending||'Added.':'Not added.';
      }catch(e){status.textContent=e.message}
    }));b.disabled=queue.has(r.address);status.textContent=queue.get(r.address)?.pending||'';actions.append(b);section.append(actions,status);return section;
   }))
 }
 const stats=[state.fallback?'Using software and IT companies for your broad search':'',state.checked?state.checked+' pages checked':'',state.excluded?state.excluded+' previous contacts skipped':'',state.providers?.join(' / '),state.queries?state.queries+'/'+(state.query_budget||'?')+' queries completed':'',state.discovered?state.discovered+' new candidate pages':'',state.queue?state.queue+' pages queued':'',state.query_errors?state.query_errors+' query errors':'',state.tavily_budget?'Tavily slots '+(state.tavily_slots||0)+'/'+state.tavily_budget:'',state.unreadable?state.unreadable+' unreadable':'',state.filtered?state.filtered+' filtered':'',state.checked_sent&&state.sync_stamp?'Sent index as of '+new Date(state.sync_stamp*1000).toLocaleString('en-GB',{timeZone:'Asia/Riyadh'}):state.local_count?'Local history: '+state.local_count+' addresses':'',state.sync_note,state.sources?.join(' ')].filter(Boolean);
 $('progress').textContent=state.query?(state.running?(mode==='companies'&&state.queries===0?'Checking employer sites…':'Searching…'):state.note)+' '+stats.join(' · '):'';
 show('leads',!!leads.length);$('leadCount').textContent=leads.length+(mode==='jobs'?' individual listings to verify':' other routes · Not in batch');
 $('leadInfo').textContent=mode==='companies'?'These are not counted. Use a company form, or check the location and role before contacting the employer.':'Posting details could not be verified. Check these sources directly.';
 const leadHash=JSON.stringify(leads);
 if($('leadList').dataset.hash!==leadHash){
  $('leadList').dataset.hash=leadHash;
  $('leadList').dataset.query=state.query;
  $('leadList').replaceChildren(...leads.map(r=>{const d=el('article'),a=el('a',r.title+' ↗');a.href=r.source;a.target='_blank';a.rel='noopener noreferrer';d.append(a,el('p',[r.location,r.size?r.size+' employees':'',r.address,r.reason].filter(Boolean).join(' · ')));if(r.size_source){const link=el('a','Size source ↗');link.href=r.size_source;link.target='_blank';link.rel='noopener noreferrer';d.append(link)}return d}))
 }
 if(mode==='companies'&&!state.running&&!rows.length&&!published.length&&leads.length&&!$('leads').dataset.seen){$('leads').open=true;$('leads').dataset.seen='1'}
 if(state.running)delete $('leads').dataset.seen;
 if(state.running&&!leads.length)$('leads').open=false;
 $('start').disabled=!!state.busy;show('stop',state.running);show('selectAll',rows.some(r=>r.to&&!r.manual&&!queue.has(r.to)&&(!r.fit||r.fit==='general')));
 const list=$('rows');const old=new Map([...list.children].map(d=>[d.dataset.key,d]));
 const next=rows.map(row=>{
  const d=old.get(row.key)||el('article','','row');d.dataset.key=row.key;
  const checked=queue.has(row.to);
  if(d.dataset.content===JSON.stringify(row)&&d.querySelector('input')?.checked===checked)return d;
  d.dataset.content=JSON.stringify(row);d.replaceChildren();
  if(row.to){
   const c=el('input');c.type='checkbox';c.checked=checked;c.setAttribute('aria-label','Select '+row.to);
   c.onchange=()=>{choose(row,c.checked);c.checked=queue.has(row.to)};d.append(c)
  }
  const info=el('div');info.append(el('h3',mode==='jobs'?row.role:row.company),
    el('p',[mode==='jobs'?row.company:'',row.location,row.posted].filter(Boolean).join(' · ')));
  if(row.to)info.append(el('strong',row.to));
  if(row.sector)info.append(el('p',row.sector));
  if(row.context)info.append(el('p',row.context));
  if(row.fit&&row.fit!=='general')info.append(el('p','Check role or location before applying.','proof'));
  if(row.size){const s=el('a',row.size+' employees · Source ↗');s.href=row.size_source;s.target='_blank';s.rel='noopener noreferrer';const line=el('p');line.append(s);info.append(line)}
  if(row.prior_company)info.append(el('p','New address at a previously contacted domain.'));
  if(row.proof)info.append(el('p',row.proof,'proof'));
  if(row.source_verified_by)info.append(el('p','Evidence: '+row.source_verified_by,'proof'));
  if(row.mail_dns)info.append(el('p',row.mail_dns==='mx'?'Domain has MX records · mailbox delivery not confirmed':row.mail_dns==='address'?'No MX record; domain has address record · delivery not confirmed':'DNS mail route not confirmed. Verify before sending.','proof'));
  if(mode==='jobs'&&!row.to)info.append(el('p','Use the listing to apply. No new recruitment address found.'));
  if(row.matched?.length)info.append(el('p','Matches: '+row.matched.join(', ')));
  if(row.missing?.length&&mode==='jobs')info.append(el('p','Not in profile: '+row.missing.join(', ')));
  const detail=el('details');detail.append(el('summary','Source excerpt'),el('p',row.evidence));info.append(detail);d.append(info);
  const a=el('a',mode==='jobs'?'View listing ↗':'Source ↗');a.href=row.source;a.target='_blank';a.rel='noopener noreferrer';d.append(a);return d;
 });
 if(next.length!==list.children.length||next.some((d,i)=>d!==list.children[i]))list.replaceChildren(...next);
}
$('selectAll').onclick=()=>{for(const r of state.rows)if(r.to&&!r.manual&&!queue.has(r.to)&&queue.size<50&&(!r.fit||r.fit==='general'))queue.set(r.to,r);reset();render()};
async function poll(initial=false){
 clearTimeout(timer);const requested=mode;
 try{const s=await api('state?mode='+mode);if(mode!==requested)return;
 state=s;if(initial){$('query').value=s.query||defaults[mode];$('goal').value=s.goal||'';$('days').value=String(s.days||7);directLinks()}
 render();timer=setTimeout(poll,s.busy?1200:30000);
 }catch(err){alertMsg('Cannot reach CareerPilot. Check that the server window is open.')}
}
function switchMode(m){
 mode=m;press('jobs',m==='jobs');press('companies',m==='companies');state={};render();
 $('scope').textContent=m==='jobs'?'Saudi Arabia · Riyadh first · No IT support or helpdesk':'Riyadh first, then Jeddah and Dammam · Smaller employers prioritized · A public email is not a vacancy.';show('when',m==='jobs');show('routingOption',m==='companies');directLinks();
 poll(true);
}
$('jobs').onclick=()=>switchMode('jobs');$('companies').onclick=()=>switchMode('companies');
$('goal').oninput=()=>{$('goal').value=$('goal').value.replace(/[٠-٩۰-۹]/g,c=>String(c.charCodeAt(0)%16)).replace(/\D/g,'')};
$('searchForm').onsubmit=action(async()=>{
 if(Number($('goal').value)>500){alertMsg('Choose a target of 1 to 500.');return}
 // Search uses local contact history even if Gmail is disconnected; sending still requires a live connection.
 state=await api('start',{query:$('query').value,mode,goal:Number($('goal').value)||null,profile,account:account.account||'',days:Number($('days').value||7),local:$('engine').value==='local',google:$('engine').value==='google',routing:mode==='companies'&&$('routing').checked,saver:$('quotaSaver').checked});render();poll()
});
$('stop').onclick=action(async()=>{await api('stop',{});$('progress').textContent='Stopping…'});
$('editProfile').onclick=$('profile2').onclick=()=>{$('profile').value=profile;open('profileBox')};
$('profileForm').onsubmit=e=>{e.preventDefault();profile=$('profile').value.trim();localStorage.setItem('careerProfile',profile);$('profileBox').close();reset();if(state.query)alertMsg('Profile saved. Search again to update the skill matches.')};
for(const b of document.querySelectorAll('.close'))b.onclick=()=>b.closest('dialog').close();
let scanning=false,paused=false;
let csvRows=[],csvPage=0;
function showAccount(a){
 const changed=a.account!==account.account;
 account=a;$('mail').textContent=a.email||'Connect Gmail';
 if(changed){queue.clear();csvRows=[];csvPage=0;reset();window.dispatchEvent(new Event('mail-changed'))}
 $('connection').textContent=a.error||(a.pending?'Finish signing in with Google.':a.email||'Connect with your Google account.');
 show('connected',!!a.email&&!a.pending);show('connectPanel',!a.email&&!a.pending&&!a.can_reconnect);
 show('reconnect',!!a.can_reconnect&&!a.pending&&(!a.email||!!a.error));
 const last=a.last_scan?new Date(a.last_scan*1000).toLocaleString('en-GB',{timeZone:'Asia/Riyadh'}):'Never';
 $('stats').textContent=(a.count||0)+' unique addresses · Last scan: '+last+(a.last_scan?' (Saudi time)':'')+
    (a.last_scan||a.running?' · '+a.scanned+' messages scanned, '+a.added+' new addresses.':'');
 $('sync').textContent=a.running?'Resume scan':a.last_scan?'Scan new Sent':'Scan all Sent';
 show('full',!!a.last_scan&&!scanning);show('pause',scanning);show('sync',!scanning);
}
async function refresh(){
 const a=await api('account');showAccount(a);
 if(a.pending)setTimeout(()=>refresh().catch(e=>alertMsg(e.message)),1300);
}
$('mail').onclick=action(async()=>{await refresh();open('mailBox')});
$('connect').onclick=action(async()=>{const f=$('oauth').files[0];if(!f||f.size>25000)throw Error('Choose your Desktop OAuth JSON file.');await api('connect',JSON.parse(await f.text()));$('oauth').value='';await refresh()});
$('reconnect').onclick=$('switchGmail').onclick=action(async()=>{await api('connect',{});await refresh()});
$('disconnect').onclick=action(async()=>{if(confirm('Remove the saved Gmail connection? Local contact history will be kept.')){await api('disconnect',{});await refresh();reset()}});
async function scan(full){
 scanning=true;paused=false;$('pause').textContent='Pause';showAccount(account);
 try{
  do{
   const s=await mail('scan',{full});full=false;showAccount({...account,...s});
  }while(account.running&&!paused);
 }finally{scanning=false;await refresh()}
 if(!paused&&account.done)alertMsg('Scan complete. '+account.added+' new addresses saved.');
}
$('sync').onclick=action(()=>scan(false));$('full').onclick=action(()=>scan(true));
$('pause').onclick=()=>{paused=true;$('pause').textContent='Pausing…'};
$('mailBox').onclose=()=>{paused=true;$('pause').textContent='Pause'};
function requireAccount(){
 if(!account.email||!account.done){open('mailBox');return false}
 return true;
}
// CSV contacts are separate from Sent history. A batch is only prepared, never sent by import.
function renderCsv(){
 const available=csvRows.filter(row=>!queue.has(row.to));
 const pages=Math.max(1,Math.ceil(csvRows.length/50));
 csvPage=Math.max(0,Math.min(csvPage,pages-1));
 $('csvRemaining').textContent=csvRows.length+' unsent imported contacts · '+available.length+' not in this batch · '+queue.size+' selected.';
 $('csvPage').textContent='Page '+(csvPage+1)+' of '+pages;
 $('csvPrev').disabled=csvPage===0;$('csvNext').disabled=csvPage>=pages-1;
 $('csvAdd').disabled=!available.length||queue.size>=50;
 $('csvRows').replaceChildren(...csvRows.slice(csvPage*50,(csvPage+1)*50).map(row=>{
  const line=el('div','','csvRow'),info=el('div');
  info.append(el('strong',row.company),el('p',row.to+(row.location?' · '+row.location:'')+' · '+row.role));
  if(row.source){const a=el('a','Source ↗');a.href=row.source;a.target='_blank';a.rel='noopener noreferrer';info.append(a)}
  const added=queue.has(row.to),b=button(added?'Remove':'Add',()=>{
   if(added)queue.delete(row.to);
   else if(queue.size<50)queue.set(row.to,row);
   else {alertMsg('This batch is full (50). Review it first.');return}
   reset();render();renderCsv();
  });
  b.disabled=!added&&queue.size>=50;line.append(info,b);return line;
 }));
}
async function refreshCsv(){
 const result=await mail('csv/leads');csvRows=result.rows;renderCsv();
}
$('importCsv').onclick=action(async()=>{
 if(!account.email){open('mailBox');return}
 // Bring the deduplication index current, without repeating a full scan for every batch.
 if(!account.done||account.running||!account.last_scan||Date.now()/1000-account.last_scan>120){
  open('mailBox');alertMsg('Updating Gmail Sent before importing contacts…');
  await scan(false);
  if(paused||account.running||!account.done)throw Error('Finish the Sent scan before importing new contacts.');
  $('mailBox').close();
 }
 $('csvSummary').textContent='';csvPage=0;await refreshCsv();open('csvBox');
});
$('csvUpload').onclick=action(async()=>{
 const file=$('csvFile').files[0];
 if(!file||!file.size||file.size>2000000||!file.name.toLowerCase().endsWith('.csv'))throw Error('Choose a UTF-8 CSV file up to 2 MB.');
 const res=await mail('csv/import',{text:await file.text()});
 csvRows=res.rows;csvPage=0;$('csvFile').value='';
 $('csvSummary').textContent='Imported '+res.added+' new contacts. Skipped '+res.already_sent+' previously contacted, '+res.already_imported+' already imported, '+res.duplicates+' duplicates, '+res.invalid+' invalid or excluded.';
 renderCsv();
});
$('csvPrev').onclick=()=>{csvPage--;renderCsv()};
$('csvNext').onclick=()=>{csvPage++;renderCsv()};
$('csvAdd').onclick=()=>{
 const count=Number($('csvCount').value);
 if(!Number.isInteger(count)||count<1||count>50){alertMsg('Choose a whole number from 1 to 50 per batch.');return}
 const available=csvRows.filter(row=>!queue.has(row.to));
 const capacity=50-queue.size;
 if(count>capacity){alertMsg('This batch has room for '+capacity+' more addresses.');return}
 const picked=available.slice(0,count);
 for(const row of picked)queue.set(row.to,row);
 $('csvSummary').textContent='Added '+picked.length+' contacts to the current review batch. Nothing has been sent.';
 reset();render();renderCsv();
};
$('csvReview').onclick=()=>{$('csvBox').close();reset();tab('send')};
async function exportSentCsv(){
 if(!account.email){open('mailBox');return}
 if(!$('mailBox').open)open('mailBox');
 alertMsg('Updating Gmail Sent before exporting. Large mailboxes may take a few minutes…');
 await scan(false);
 if(paused||account.running||!account.done)throw Error('Export paused. Finish the Sent scan before downloading.');
 const res=await fetch('/api/pilot/csv/export',{method:'POST',headers:{'X-HQ':'1','Content-Type':'application/json'},cache:'no-store',body:JSON.stringify({account:account.account})});
 if(!res.ok){const detail=await res.json();throw Error(detail.detail||'CSV export failed.')}
 const url=URL.createObjectURL(await res.blob()),a=el('a');
 a.href=url;a.download='CareerPilot_Sent_Contacts_'+new Date().toISOString().slice(0,10)+'.csv';
 document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1500);
 alertMsg('Sent CSV downloaded. Unknown employer names use their domain if available. Rescan all to look for older recipient labels.');
}
$('exportCsv').onclick=action(exportSentCsv);
$('mailExportCsv').onclick=action(exportSentCsv);
$('cv').onchange=action(async()=>{
 cv=null;const f=$('cv').files[0];if(!f)return;
 if(f.size>5000000||!f.size||!(/\.(pdf|docx|txt)$/i.test(f.name)))throw Error('Choose a PDF, DOCX or TXT CV up to 5 MB.');
 const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(f)});
 cv={name:f.name,data};
});
$('self').onclick=action(async()=>{
 if(!account.email){open('mailBox');return}
 if(!cv)throw Error('Attach your CV first.');
 if(!confirm('Send a test with '+cv.name+' to '+account.email+' only?'))return;
 const res=await mail('self-test',{cv});$('batchNote').textContent=res.error||'Gmail accepted your test. Check your inbox and attachment.';
});
function draftEditor(row){
 const d=el('article','','draft');d.append(el('strong',row.to));if(row.method)d.append(el('p',row.method));
 for(const [key,title] of [['subject','Subject'],['body','Message']]){
  const label=el('label',title),field=el(key==='body'?'textarea':'input');field.value=row[key];field.rows=7;field.oninput=()=>row[key]=field.value;
  label.append(field);d.append(label);
 }
 return d;
}
$('draft').onclick=action(async()=>{
 if(!cv)throw Error('Attach your CV before preparing the batch.');
 const rows=[...queue.values()];const drafts=[];
 if($('ai').value==='external'&&!confirm('Send public role titles and matching skill names to your configured provider? Up to '+rows.length+' API requests. Usage charges may apply.'))return;
 $('drafts').replaceChildren();show('review',true);show('composer',false);$('preview').disabled=true;
 try{
  if(!$('ai').value){
   const res=await api('pilot/drafts',{profile,account:account.account||'',items:rows});
   drafts.push(...res.drafts);$('drafts').append(...drafts.map(draftEditor));
  }else for(const [i,item] of rows.entries()){
   $('reviewNote').textContent='Preparing '+(i+1)+' of '+rows.length+'…';
   const res=await api('pilot/drafts',{profile,account:account.account||'',model:$('ai').value,items:[item]});
   drafts.push(res.drafts[0]);$('drafts').append(draftEditor(drafts.at(-1)));
  }
  review=drafts;reviewStatus('Edit your messages below. Each includes '+cv.name+'. Check Sent to see the final Send button.');$('preview').disabled=false;
  $('review').scrollIntoView({block:'start'});
 }catch(e){reset();throw e}
});
$('back').onclick=()=>{if(!locked)reset()};
$('confirmBox').onclose=()=>{if(!locked&&review)reviewStatus('Nothing sent. Check Sent again when you are ready.')};
function reviewStatus(text,error=false){
 $('reviewNote').textContent=text;$('reviewNote').dataset.error=error?'yes':'no';
}
$('preview').onclick=action(async()=>{
 if(!account.email||!account.done){reviewStatus('Connect Gmail and finish the first Sent scan to send. Your drafts have not been sent.',true);open('mailBox');return}
 if(!review?.length||!cv){reviewStatus('Prepare drafts with a CV before sending.',true);return}
 reviewStatus('Checking Gmail Sent for '+review.length+' recipient(s)… Nothing has been sent.');
 let r;
 try{r=await mail('preview',{drafts:review,files:[cv]})}
 catch(e){reviewStatus('Could not prepare the send confirmation. '+e.message+' No emails sent. Your drafts are still here.',true);return}
 if(!r.ticket){reviewStatus('Nothing to send. All selected addresses are already in Sent: '+r.previous.join(', '),true);return}
 reviewStatus('Ready for confirmation. Nothing sent yet.'+(r.previous.length?' Already contacted: '+r.previous.join(', '):''));
 $('summary').textContent='From '+r.email+' · '+r.files[0].name+' · '+r.drafts.length+' separate emails. Approval expires in 5 minutes.'+(r.previous.length?' Skipped: '+r.previous.join(', '):'');
 $('finalList').replaceChildren(...r.drafts.map(row=>{const d=el('details');d.append(el('summary',row.to+' — '+row.subject),el('p',row.body));return d}));
 $('approve').textContent='Send '+r.drafts.length+' email'+(r.drafts.length===1?'':'s');
 $('approve').onclick=action(async()=>{
  $('confirmBox').close();$('reviewNote').textContent='Sending. Keep CareerPilot open. Do not retry until you check Gmail Sent.';
  let out;
  try{out=await mail('send',{ticket:r.ticket})}
  catch(e){reviewStatus('Sending stopped. '+e.message+' Check Gmail Sent before retrying. Use Check Sent again for a new confirmation.',true);return}
  for(const a of [...out.sent,...r.previous])queue.delete(a);
  reset();render();$('sendPane').scrollIntoView({block:'start'});$('batchNote').textContent='Gmail accepted '+out.count+' of '+r.drafts.length+' emails. '+(out.error?'Stopped at '+out.failed+': '+out.error:'Check application history for replies.');
 });
 open('confirmBox');
});
function log(rows){
 $('log').replaceChildren(...rows.map(row=>{const line=el('div',row.to);line.append(el('p',row.status+' · '+row.when+' UTC'));return line}));
 if(!rows.length)$('log').append(el('p','No CareerPilot applications logged yet.'));
}
$('history').onclick=action(async()=>{if(!account.email){open('mailBox');return}log(await mail('history'));open('historyBox')});
$('responses').onclick=action(async()=>{log(await mail('responses'))});
reset();switchMode(mode);refresh().catch(e=>alertMsg(e.message));
