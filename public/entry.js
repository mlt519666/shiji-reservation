const byId = id => document.getElementById(id);
const customerForm = byId('customerEntry');
const staffForm = byId('staffEntry');
const message = byId('entryMessage');
let config;

async function entryApi(path, headers) {
  const response = await fetch('/api/' + path, {headers, signal:AbortSignal.timeout(10000)});
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) throw Error(result?.error || '连接失败，请稍后重试');
  return result;
}

async function loadEntry() {
  byId('retryEntry').hidden = true;
  message.textContent = '正在连接门店…';
  try {
    config = await entryApi('client-config');
    const demo = config.authMode === 'demo';
    byId('entryChoices').hidden = config.staffWeb !== true;
    byId('customerIdentity').hidden = !demo;
    byId('entryNickname').required = demo;
    byId('entryNickname').disabled = !demo;
    byId('entryNickname').value = demo ? localStorage.getItem('demoUser') || '' : '';
    byId('webGuestNotice').hidden = demo;
    if (!demo) byId('enterShop').textContent = '查看门店活动';
    customerForm.hidden = false;
    message.textContent = '';
  } catch (error) {
    message.textContent = error.message;
    byId('retryEntry').hidden = false;
  }
}

function selectStaff(staff) {
  staffForm.hidden = !staff;
  customerForm.hidden = staff;
  byId('pickCustomer').setAttribute('aria-pressed', String(!staff));
  byId('pickStaff').setAttribute('aria-pressed', String(staff));
  byId('entryCredential').value = '';
  message.textContent = '';
}

byId('retryEntry').onclick = loadEntry;
byId('pickStaff').onclick = () => selectStaff(true);
byId('pickCustomer').onclick = () => selectStaff(false);
customerForm.onsubmit = event => {
  event.preventDefault();
  if (config.authMode === 'demo') {
    const name = byId('entryNickname').value.trim();
    if (!name) {
      message.textContent = '请填写体验昵称';
      return;
    }
    localStorage.setItem('demoUser',name);
  }
  sessionStorage.removeItem('shiji-staff-entry');
  sessionStorage.setItem('shiji-shop-entry','1');
  location.replace('/shop.html');
};

staffForm.onsubmit = async event => {
  event.preventDefault();
  const button = byId('enterStaff');
  if (config?.staffWeb !== true || button.disabled) return;
  const credential = byId('entryCredential').value.trim();
  if (!credential) {
    message.textContent = '请填写工作人员凭证';
    return;
  }
  for (const id of ['enterStaff','pickStaff','pickCustomer']) byId(id).disabled = true;
  message.textContent = '正在确认工作人员身份…';
  try {
    const {actor} = await entryApi('staff/me',{Authorization:'Bearer ' + credential});
    if (!['super','operator','verifier','readonly'].includes(actor?.role)) throw Error('工作人员身份无法确认');
    sessionStorage.removeItem('shiji-shop-entry');
    sessionStorage.setItem('shiji-staff-entry',credential);
    location.replace('/admin.html');
  } catch (error) {
    message.textContent = error.message;
  } finally {
    for (const id of ['enterStaff','pickStaff','pickCustomer']) byId(id).disabled = false;
  }
};

loadEntry();
