(() => {
    'use strict';
    const $=id=>document.getElementById(id);
    let csrf='', role='', email='', leaving=false;
    const status=(message,error=false)=>{$('account-status').textContent=message;$('account-status').className=error?'text-danger mb-0':'text-secondary mb-0';};
    function leave(){if(leaving)return;leaving=true;document.querySelector('main').hidden=true;location.replace('/login');}
    function setRole(value){role=value;$('account-role').textContent=value.replaceAll('_',' ');$('apply-admin').hidden=value!=='user';$('admin-panel').hidden=value!=='admin';if(value!=='admin')$('admin-rows').replaceChildren();}
    const ready=(async()=>{const res=await fetch('/auth/state',{cache:'no-store',credentials:'same-origin'});if(res.status===401){leave();throw new Error('Sign in required');}if(!res.ok)throw new Error('Account session unavailable. Reload to retry.');const data=await res.json();if(data.stage!=='authenticated'){leave();throw new Error('Sign in required');}csrf=data.csrf_token;email=data.email;$('account-email').textContent=email;setRole(data.role);$('account-panel').hidden=false;document.querySelector('main').hidden=false;})();
    ready.catch(e=>{if(!leaving){$('connection').textContent='Session unavailable';$('account-panel').hidden=false;status(e.message,true);}});
    window.svFetch=async function(path,options={}){await ready;if(leaving)throw new Error('Sign in required');const headers=new Headers(options.headers||{});if(!['GET','HEAD','OPTIONS'].includes((options.method||'GET').toUpperCase()))headers.set('X-CSRF-Token',csrf);const res=await fetch(path,{...options,headers,credentials:'same-origin',cache:'no-store'});if(res.status===401)leave();return res;};
    async function call(path,method='GET',body){const res=await window.svFetch(path,{method,...(body===undefined?{}:{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})});const data=await res.json();if(!res.ok)throw new Error(typeof data.detail==='string'?data.detail:'Request failed');return data;}
    async function refreshRole(){const data=await call('/auth/me');setRole(data.role);return data.role;}
    async function loadUsers(){if(await refreshRole()!=='admin'){status('Administrator access is not available.');return;}const data=await call('/admin/users');const rows=$('admin-rows');rows.replaceChildren();for(const user of data.users){const tr=rows.insertRow();for(const text of [user.first_name+' '+user.last_name,user.email,user.role,user.email_verified?'Verified':'Unverified',user.totp_enabled?'Enabled':'Not enabled',user.last_login_at?new Date(user.last_login_at).toLocaleString():'—',user.last_logout_at?new Date(user.last_logout_at).toLocaleString():'—'])tr.insertCell().textContent=text;const action=tr.insertCell();if(user.email===email||!user.email_verified||!user.totp_enabled||!['pending_admin','admin'].includes(user.role))continue;const button=document.createElement('button');button.type='button';button.className='btn btn-sm text-nowrap px-3  '+(user.role==='admin'?'btn-outline-danger':'btn-outline-success');const verb=user.role==='admin'?'revoke':'approve';button.textContent=verb==='revoke'?'Revoke':'Approve';button.addEventListener('click',async()=>{button.disabled=true;try{await call('/admin/'+verb,'POST',{user_id:user.id});status('Role updated.');await loadUsers();}catch(e){status(e.message,true);await refreshRole().catch(()=>{});}finally{button.disabled=false;}});action.append(button);}}
    function bind(id,fn){$(id).addEventListener('click',async()=>{const b=$(id);b.disabled=true;try{await fn();}catch(e){status(e.message,true);}finally{b.disabled=false;}});}
    bind('sign-out',async()=>{await call('/auth/logout','POST');leave();});
    bind('apply-admin',async()=>{await call('/admin/apply','POST');await refreshRole();status('Administrator application submitted.');});
    bind('refresh-admin',loadUsers);
    ready.then(()=>{if(role==='admin')return loadUsers();}).catch(e=>{if(!leaving)status(e.message,true);});
    window.addEventListener('focus',()=>{if(!leaving)ready.then(refreshRole).catch(()=>{});});
    window.addEventListener('pageshow',e=>{if(e.persisted)location.reload();});
})();
