let memberPage = 1;
let memberRequest = 0;
let memberLoading = false;
const memberDialog = $('memberDialog');
const rulesDialog = $('rulesDialog');
function timestamp(value) {
  return new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(new Date(value));
}
async function loadMember(silent=false) {
  if (silent && memberLoading) return;
  const request = ++memberRequest;
  const code = ticketCode;
  if(!silent){
    $('pointsBalance').textContent = '—';
    $('memberMessage').textContent = '';
    $('pointsRecords').replaceChildren();
  }
  $('memberEmpty').hidden = !!code;
  $('ticket').hidden = !code;
  $('memberName').textContent = localStorage.getItem(customerKey('display-nickname')) || $('user').value.trim() || '欢迎来到拾集';
  if (!code) {
    memberLoading = false;
    $('pointsPrev').disabled = true;
    $('pointsNext').disabled = true;
    $('pointsPage').textContent = '1 / 1';
    $('memberMessage').textContent = '完成预约后，可在这里查看积分记录。';
    return;
  }
  memberLoading = true;
  try {
    const response = await customerFetch('/api/member?' + new URLSearchParams({code,page:memberPage}),{signal:AbortSignal.timeout(12000)});
    const data = await response.json().catch(() => null);
    if (request !== memberRequest || code !== ticketCode) return;
    if (!response.ok || !data) throw Error(data?.error || '积分记录暂时无法加载，请稍后重试。');
    $('pointsBalance').textContent = data.balance;
    $('memberName').textContent = (data.nickname||data.user) + ' 的小小积累';
    memberPage = data.page;
    const pages = Math.max(1,Math.ceil(data.total/data.size));
    $('pointsPage').textContent = memberPage + ' / ' + pages;
    $('pointsPrev').disabled = memberPage <= 1;
    $('pointsNext').disabled = memberPage >= pages;
    $('pointsRecords').replaceChildren();
    $('memberMessage').textContent='';
    for (const entry of data.records) {
      const row = document.createElement('div');
      row.className = 'point-entry';
      row.dataset.kind = entry.kind;
      const detail = document.createElement('div');
      for (const [className,text] of [
        ['point-store',publicActivityLocation(entry.store)],
        ['point-money',entry.kind === 'earn' ? '消费 ' : entry.kind === 'refund' ? '退回 ' : '抵扣 '],
        ['point-time',timestamp(entry.created)]
      ]) {
        const line = document.createElement('div');
        line.className = className;
        line.textContent = text;
        if (className === 'point-money') {
          const amount = document.createElement('strong');
          amount.className = 'money-amount';
          amount.textContent = (entry.amount_cents / 100).toFixed(2) + ' 元';
          line.append(amount);
        }
        detail.append(line);
      }
      const amount = document.createElement('div');
      amount.className = 'point-amount pixel' + (entry.delta<0?' spend':'');
      amount.textContent = (entry.delta>0?'+':'') + entry.delta;
      const balance = document.createElement('div');
      balance.className = 'point-balance';
      balance.textContent = '余额 ' + entry.balance_after;
      amount.append(balance);
      row.append(detail,amount);
      $('pointsRecords').append(row);
    }
    if (!data.records.length) $('memberMessage').textContent = '还没有积分记录，门店登记后将在这里同步显示。';
  } catch (error) {
    if (request === memberRequest) $('memberMessage').textContent =
      error.name === 'TimeoutError' ? '积分记录连接超时，稍后会自动重试。' : error.message;
  } finally {
    if (request === memberRequest) memberLoading = false;
  }
}
function showPointsHistory(show) {
  const panel = $('pointsHistory');
  panel.hidden = !show;
  $('togglePointsHistory').setAttribute('aria-expanded', String(show));
  if (show) panel.scrollIntoView({block:'start'});
}
function openMember() {
  memberPage = 1;
  showPointsHistory(false);
  if (!memberDialog.open) memberDialog.showModal();
  memberDialog.scrollTop = 0;
  $('qr').removeAttribute('src');
  $('ticketStatus').textContent='正在同步入场凭证';
  refreshTicket();
  loadMember();
}
$('openMember').onclick = openMember;
$('tabMember').onclick = openMember;
$('closeMember').onclick = () => memberDialog.close();
$('togglePointsHistory').onclick = () => showPointsHistory($('pointsHistory').hidden);
$('openRules').onclick = () => rulesDialog.showModal();
$('closeRules').onclick = () => rulesDialog.close();
$('pointsPrev').onclick = () => {memberPage--;loadMember();};
$('pointsNext').onclick = () => {memberPage++;loadMember();};
for (const dialog of [memberDialog,rulesDialog]) dialog.addEventListener('click',event => {if(event.target===dialog){const rect=dialog.getBoundingClientRect();if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom)dialog.close();}});

setInterval(()=>{if(memberDialog.open&&!document.hidden&&!mallBusy)loadMember(true);},10000);
