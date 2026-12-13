const byId = id => document.getElementById(id);
const form = byId('accountEntry');
const message = byId('entryMessage');
const password = byId('entryPassword');
const eye = byId('showEntryPassword');
let config, staff = false, register = false;

async function entryApi(path, data) {
  const response = await fetch('/api/' + path, {
    method:data ? 'POST' : 'GET',
    headers:data ? {'Content-Type':'application/json'} : undefined,
    body:data ? JSON.stringify(data) : undefined,
    signal:AbortSignal.timeout(10000)
  });
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) throw Error(result?.error || '连接失败，请稍后重试');
  return result;
}

function showPassword(show) {
  password.type = show ? 'text' : 'password';
  eye.setAttribute('aria-pressed', String(show));
  eye.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
}

function renderEntry() {
  byId('pickCustomer').setAttribute('aria-pressed', String(!staff));
  byId('pickStaff').setAttribute('aria-pressed', String(staff));
  byId('staffInviteField').hidden = !(staff && register);
  byId('entryInvite').required = staff && register;
  byId('entryConsent').hidden = staff || !register;
  byId('entryAgreed').required = !staff && register;
  password.autocomplete = register ? 'new-password' : 'current-password';
  byId('submitEntry').textContent = register ? '注册并登录' : staff ? '登录工作台' : '登录顾客端';
  byId('toggleEntryMode').textContent = register ? '已有账号，返回登录' : '注册新账号';
  message.textContent = '';
}

async function loadEntry() {
  byId('retryEntry').hidden = true;
  message.textContent = '正在连接门店…';
  try {
    config = await entryApi('client-config');
    byId('entryChoices').hidden = config.staffWeb !== true;
    staff = config.staffWeb === true && new URLSearchParams(location.search).get('role') === 'staff';
    form.hidden = false;
    renderEntry();
  } catch (error) {
    message.textContent = error.message;
    byId('retryEntry').hidden = false;
  }
}

function selectStaff(value) {
  if (byId('submitEntry').disabled) return;
  staff = value;
  register = false;
  password.value = '';
  byId('entryInvite').value = '';
  showPassword(false);
  renderEntry();
}

byId('retryEntry').onclick = loadEntry;
byId('pickStaff').onclick = () => selectStaff(true);
byId('pickCustomer').onclick = () => selectStaff(false);
byId('toggleEntryMode').onclick = () => {
  register = !register;
  showPassword(false);
  renderEntry();
};
eye.onclick = () => showPassword(password.type === 'password');
byId('readEntryPrivacy').onclick = async () => {
  try {
    const policy = await entryApi('privacy');
    byId('entryPrivacyText').textContent = [policy.operator,policy.contact,...policy.purposes,policy.rights].join('\n\n');
    byId('entryPrivacy').showModal();
  } catch (error) {message.textContent = error.message;}
};
byId('closeEntryPrivacy').onclick = () => byId('entryPrivacy').close();

form.onsubmit = async event => {
  event.preventDefault();
  const button = byId('submitEntry');
  if (!config || button.disabled) return;
  const fields = {username:byId('entryUsername').value.trim(),password:password.value};
  if (staff && register) fields.invite = byId('entryInvite').value.trim();
  if (!staff && register) {
    fields.privacyAccepted = byId('entryAgreed').checked;
    fields.privacyVersion = config.privacyVersion;
  }
  button.disabled = byId('toggleEntryMode').disabled = true;
  message.textContent = '正在核验账号…';
  try {
    const session = await entryApi((staff ? 'staff/' : 'account/') + (register ? 'register' : 'login'),fields);
    sessionStorage.removeItem('shiji-staff-entry');
    sessionStorage.removeItem('shiji-account');
    if (staff) sessionStorage.setItem('shiji-staff-entry',session.token);
    else sessionStorage.setItem('shiji-account',JSON.stringify(session));
    password.value = '';
    byId('entryInvite').value = '';
    location.replace(staff ? '/admin.html' : '/shop.html');
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = byId('toggleEntryMode').disabled = false;
  }
};
loadEntry();
