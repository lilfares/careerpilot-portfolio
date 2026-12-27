'use strict';
let inboxTimer,checking=false,weeklyEnabled=false,cvResult=null,notices=[];
const fmtTime=t=>new Date(t*1000).toLocaleString('en-GB',{timeZone:'Asia/Riyadh',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});
const forMail=(route,extra={})=>api(route,{account:account.account,...extra});
const titles={interview:'Interview',assessment:'Assessment',request:'Recruiter request',reply:'Possible reply',bounce:'Possible delivery failure',update:'Application update'};
function renderInbox(data){
 const rows=data.rows;
 notices=rows;
 $('desktop').checked=data.enabled;
 $('attention').textContent=rows.filter(x=>x.priority<2&&!x.dismissed&&x.latest).length||'';
 $('inboxStatus').textContent=[data.error||data.notice||'',data.busy?'Checking Gmail…':data.last?'Last checked '+fmtTime(data.last)+' (Saudi time)':'Waiting for the first check',
   'Checks every 5 minutes while CareerPilot runs.'].filter(Boolean).join(' · ');
 $('refreshInbox').disabled=!!data.busy;
 $('rescanInbox').disabled=!!data.busy;
 const list=$('inboxRows');
 const content=JSON.stringify(rows);
 if(list.dataset.content===content)return;
 list.dataset.content=content;
 list.replaceChildren(...rows.map(r=>{
   const card=el('article','','notice'+(r.priority===0?' urgent':''));
   const top=el('div','','bar');
   const due=r.due?'Estimated '+(r.expired?'expired ':'deadline: ')+fmtTime(r.due)+' (Saudi time)':r.day?'Date mentioned: '+r.day+' · Verify the time in Gmail':'';
   top.append(el('span',titles[r.kind],'kind'),el('span',due,'due'));
   card.append(top,el('h3',r.subject||'No subject'),el('p',r.sender+' · '+fmtTime(r.ts)));
   card.append(el('p',r.expired?'Check whether you completed this. If not, ask for a new link.':r.action));
   if(r.failed)card.append(el('p','Possible failed address: '+r.failed));
   const links=el('div','','actions');
   const original=el('a','Open in Gmail ↗');
   original.href='https://mail.google.com/mail/u/?authuser='+encodeURIComponent(account.email)+'#all/'+encodeURIComponent(r.id);
   original.target='_blank';original.rel='noopener noreferrer';
   if(r.failed&&/^[a-z0-9.-]+\.[a-z]{2,}$/i.test(r.failed.split('@')[1])){
     const host=r.failed.split('@')[1];
     const replacement=el('a','Look for another HR channel ↗');
     replacement.href='https://www.google.com/search?q='+encodeURIComponent('site:'+host+' careers recruitment jobs "CV"');
     replacement.target='_blank';replacement.rel='noopener noreferrer';links.append(replacement);
   }
   links.append(original,button(r.dismissed?'Restore':'Mark handled',action(async()=>{
     const res=await forMail('followups/mark',{mid:r.id,dismissed:!r.dismissed,history:$('showHistory').checked});
     renderInbox(res);
   })));card.append(links);return card;
 }));
 if(!rows.length)list.append(el('p',data.busy?'Looking for relevant messages…':data.error?'Check the connection and try again.':data.last?'No pending follow-ups found.':'The first scan has not finished yet.'));
}
async function inboxPoll(){
 clearTimeout(inboxTimer);
 if(checking){inboxTimer=setTimeout(inboxPoll,1000);return}
 if(!account.account){
    $('inboxStatus').textContent='Connect Gmail to check for missed interviews and recruiter replies.';
    $('inboxRows').replaceChildren();$('inboxRows').dataset.content='';
    $('attention').textContent='';$('desktop').checked=false;return;
 }
 checking=true;
 const id=account.account;
 let interval=30000;
 try{
  const res=await forMail('followups/list',{history:$('showHistory').checked});
  if(account.account===id){renderInbox(res);if(res.busy)interval=3500}
 }catch(e){$('inboxStatus').textContent=e.message}
 finally{checking=false;inboxTimer=setTimeout(inboxPoll,interval)}
}
$('inboxTab').onclick=()=>{tab('inbox');if(!account.account)open('mailBox');inboxPoll()};
$('showHistory').onchange=inboxPoll;
$('desktop').onchange=action(async()=>{
 if(!account.account){$('desktop').checked=false;open('mailBox');return}
 try{renderInbox(await forMail('followups/settings',{enabled:$('desktop').checked,history:$('showHistory').checked}))}
 catch(e){$('desktop').checked=!$('desktop').checked;throw e}
});
function checkNow(full){return action(async()=>{
 if(!account.account){open('mailBox');return}
 await forMail('followups/scan',{full});$('inboxStatus').textContent='Checking Gmail…';inboxPoll();
})}
$('refreshInbox').onclick=checkNow(false);
$('rescanInbox').onclick=checkNow(true);
window.addEventListener('mail-changed',()=>{inboxPoll();$('inboxRows').replaceChildren();$('inboxRows').dataset.content='';$('attention').textContent=''});
inboxPoll();

function plan(data){
 weeklyEnabled=data.enabled;
 $('weeklyInfo').textContent=(data.enabled?'Enabled · Next search: '+fmtTime(data.next)+' (Saudi time)':'Not enabled.')+
   (data.last?' · Last scheduled run: '+fmtTime(data.last):'')+(data.note?' '+data.note:'');
 $('weeklyToggle').textContent=data.enabled?'Turn off':'Enable weekly search';
}
$('schedule').onclick=action(async()=>{
 if(!account.account){open('mailBox');return}
 plan(await forMail('weekly/state'));open('weeklyBox')
});
$('weeklyToggle').onclick=action(async()=>{
 plan(await forMail('weekly/set',{enabled:!weeklyEnabled,profile,local:$('engine').value==='local',goal:25}))
});
$('profileCV').onchange=action(async()=>{
 show('cvCheck',false);cvResult=null;
 const f=$('profileCV').files[0];if(!f)return;
 if(f.size>5000000||!f.size)throw Error('Use a CV up to 5 MB.');
 const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(f)});
 const res=await api('cv',{name:f.name,data});cvResult=res;
 $('cvFindings').textContent=(res.skills.length?'Skills found: '+res.skills.join(', ')+'. ':'')+(res.checks.length?'Check for: '+res.checks.join(', ')+'.':'Basic sections found.');
 $('cvFacts').replaceChildren(...[...res.facts,...(res.skills.length?['Skills: '+res.skills.join(', ')]:[])].map(fact=>{
   const label=el('label','','check'),box=el('input');box.type='checkbox';box.value=fact;label.append(box,el('span',fact));return label
 }));
 show('cvCheck',true);
});
$('useCV').onclick=()=>{
 const rows=[...$('cvFacts').querySelectorAll('input:checked')].map(c=>c.value);
 const before=$('profile').value.trim();
 if(!rows.length){alertMsg('Select the facts you want to add.');return}
 const value=[before,...rows.filter(s=>!before.includes(s))].filter(Boolean).join('\n');
 if(value.length>2200){alertMsg('Shorten the profile before adding more facts.');return}
 $('profile').value=value;alertMsg('Review the profile before saving.');
};
$('profileBox').onclose=()=>{cvResult=null;$('profileCV').value='';show('cvCheck',false);$('cvFacts').replaceChildren()};
