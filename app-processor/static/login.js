(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const views = ['signin','register','verify','forgot','reset','totp'];
    let csrf = '', stage = '', busy = false, qrUrl = '';
    function notice(text, error=false) { $('auth-status').textContent=text; $('auth-status').className=error?'text-danger':'text-secondary'; }
    function clearQR(){if(qrUrl) URL.revokeObjectURL(qrUrl); qrUrl=''; $('totp-qr').removeAttribute('src'); $('totp-qr').hidden=true; $('manual-key').value=''; $('manual-key').type='password'; $('toggle-key').textContent='Show manual key'; $('enroll').hidden=true;}
    function view(id) { for(const name of views) $(name).hidden=name!==id; $('auth-nav').hidden=stage!=='anonymous'; }
    async function request(path, body, method='POST') {
        const headers = new Headers();
        if(method==='POST'){headers.set('X-CSRF-Token',csrf); if(body!==undefined) headers.set('Content-Type','application/json');}
        const res=await fetch(path,{method,headers,credentials:'same-origin',cache:'no-store',...(body===undefined?{}:{body:JSON.stringify(body)})});
        const data=await res.json();
        if(!res.ok) throw new Error(typeof data.detail==='string'?data.detail:'Request could not be completed.');
        return data;
    }
    function accept(data){csrf=data.csrf_token;stage=data.stage;}
    async function showTotp(setup){view('totp'); clearQR(); if(!setup)return;
        const data=await request('/auth/totp/setup'); $('manual-key').value=data.secret; $('enroll').hidden=false;
        const response=await fetch('/auth/totp/qr',{method:'POST',headers:{'X-CSRF-Token':csrf},credentials:'same-origin',cache:'no-store'});
        if(!response.ok) throw new Error('QR unavailable. Use the private manual setup key, or reload to retry.');
        qrUrl=URL.createObjectURL(await response.blob()); $('totp-qr').src=qrUrl; $('totp-qr').hidden=false;
    }
    async function init(){let response=await fetch('/auth/state',{credentials:'same-origin',cache:'no-store'}); let data;
        if(response.status===401)data=await request('/auth/session',undefined,'GET'); else if(response.ok)data=await response.json(); else throw new Error('Unable to connect to authentication. Reload to retry.');
        accept(data); if(stage==='authenticated'){location.replace('/');return;} notice(''); if(stage==='password_verified')await showTotp(data.totp_setup_required); else view('signin');
    }
    async function run(fn){if(busy)return;busy=true;const buttons=[...document.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);try{await fn();}catch(e){notice(e.message||'Unable to complete request.',true);}finally{busy=false;buttons.forEach(b=>b.disabled=false);}}
    for(const button of document.querySelectorAll('[data-view]'))button.addEventListener('click',()=>{if(stage!=='anonymous'||busy)return;for(const id of views)$(id).reset();view(button.dataset.view);notice('');});
    const values=form=>Object.fromEntries(new FormData(form));
    const bind=(id,fn)=>$(id).addEventListener('submit',event=>{event.preventDefault();run(async()=>{const data=values($(id));await fn(data);});});
    bind('register',async data=>{const result=await request('/auth/register',data);$('register').reset();$('verify-email').value=data.email; $('verify-password').value=''; $('verify-token').value=result.local_verification_token||'';view('verify');notice(result.local_verification_token?'Local simulation: token entered automatically. Re-enter your registration password.':'Check your Temple inbox for the verification token.');});
    bind('verify',async data=>{await request('/auth/verify-email',data);$('verify').reset();$('login-email').value=data.email;view('signin');notice('Email verified. Sign in to continue.');});
    bind('signin',async data=>{const result=await request('/auth/login',data);$('signin').reset();accept(result);notice('Password accepted. Authenticator required.');await showTotp(result.totp_setup_required);});
    bind('totp',async data=>{const result=await request('/auth/totp/verify',data);accept(result);$('totp').reset();clearQR();location.replace('/');});
    bind('forgot',async data=>{const result=await request('/auth/forgot-password',data);$('forgot').reset();$('reset-email').value=data.email;$('reset-token').value=result.local_reset_token||'';view('reset');notice(result.local_reset_token?'Local simulation: reset token entered automatically.':result.message);});
    bind('reset',async data=>{const result=await request('/auth/reset-password',data);$('reset').reset();$('login-email').value=data.email;view('signin');notice(result.message);});
    $('toggle-key').addEventListener('click',()=>{const visible=$('manual-key').type==='password';$('manual-key').type=visible?'text':'password';$('toggle-key').textContent=visible?'Hide manual key':'Show manual key';});
    $('cancel-totp').addEventListener('click',()=>run(async()=>{await request('/auth/logout');clearQR();location.replace('/login');}));
    window.addEventListener('pagehide',clearQR);window.addEventListener('pageshow',event=>{if(event.persisted)location.reload();});
    run(init);
})();
