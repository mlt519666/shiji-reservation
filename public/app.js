const $=id=>document.getElementById(id);let availableSessions=[];let state,offset=0,busy=false,pending=false,selected=1,ticketCode="",ticketRequest=0;
function customerLabel(value, fallback = '') {
  return String(value ?? '').replace(/(?:演示|测试)店|本地演练门店/gu,'门店')
    .replace(/\s*[·｜|—-]\s*(?:演示场|测试场次|本地)$/u,'')
    .replace(/全流程演练|全流程复查|新功能复查|提醒取消复查|演练|复查|演示|测试|体验场/gu,match=>match==='体验场'?'场':'')
    .replace(/^[\s·｜|—-]+|[\s·｜|—-]+$/gu,'') || fallback;
}
const publicActivityTitle = title => customerLabel(title,'门店快闪');
const publicActivityLocation = location => customerLabel(location,'门店');
const activityArtwork = '/ui-art/popup-collectors.webp';
let statusStream=null,streamSession=null,streamHealthy=false;
function connectStatusStream(){
  if(typeof EventSource==='undefined')return;
  if(statusStream&&streamSession===selected)return;
  statusStream?.close();streamHealthy=false;streamSession=selected;
  const requested=selected;
  statusStream=new EventSource('/api/status-stream?session='+requested);
  statusStream.onmessage=event=>{
    if(requested!==selected)return;
    try{
      const next=JSON.parse(event.data);
      if(next.id!==requested||!Number.isFinite(next.serverTime))return;
      state=next;streamHealthy=true;
      showSessionInfo(state);$('remaining').textContent=state.remaining;render();
    }catch{streamHealthy=false;}
  };
  statusStream.onerror=()=>{streamHealthy=false;};
}
$('eventBanner').onerror = () => {
  if ($('eventBanner').getAttribute('src') !== activityArtwork) $('eventBanner').src = activityArtwork;
};
const accountBookings = new Map();
function bookingNickname() {
  return localStorage.getItem(customerKey('display-nickname')) || webAccount?.nickname || '';
}
$('user').value=bookingNickname();
$('user').readOnly=true;

async function refreshBookings() {
  if (!webAccount) return;
  const next = new Map();
  for (let page=1; ; page++) {
    const response = await customerFetch('/api/my-bookings?page='+page,{signal:AbortSignal.timeout(12000)});
    if (!response.ok) throw Error('预约记录暂时无法加载');
    const {items,total,size} = await response.json();
    for (const item of items) next.set(item.session,item);
    if (page * size >= total || !items.length) break;
  }
  for (const [session,booking] of accountBookings) if (!next.has(session)) next.set(session,booking);
  accountBookings.clear();
  for (const [session,booking] of next) accountBookings.set(session,booking);
}
const eventDate = new Intl.DateTimeFormat('zh-CN', {
  timeZone:'Asia/Shanghai', year:'numeric', month:'long', day:'numeric', weekday:'short', hour:'2-digit', minute:'2-digit',
});
const formatEventTime = timestamp => eventDate.format(timestamp);

function showSessionInfo(session) {
  const poster = $('eventBanner');
  const posterSource = session.banner || activityArtwork;
  if (poster.getAttribute('src') !== posterSource) poster.src = posterSource;
  $('title').textContent = publicActivityTitle(session.title);
  const location = publicActivityLocation(session.location);
  $('location').textContent = location;
  $('venueName').textContent = location === '门店' ? '详细地点以门店通知为准' : location;
  const map = $('eventMap');
  map.hidden = location === '门店';
  if (map.hidden) map.removeAttribute('href');
  else map.href = 'https://uri.amap.com/search?' + new URLSearchParams({
    keyword:location, view:'list', callnative:'0', src:'shiji-reservation',
  });
  $('eventVenueCard').hidden = false;
  $('eventInfo').hidden = false;
  $('eventTime').textContent = session.starts ? formatEventTime(session.starts) : '即日起';
  $('eventVisit').textContent = session.visit_start ? formatEventTime(session.visit_start) +
    (session.visit_end ? ' 至 ' + formatEventTime(session.visit_end) : '') : '以门店通知为准';
  $('eventNotes').textContent = session.notes || '每人每场限约一次。预约成功后，请携带预约凭证到店核销。';
}

function chooseSession(id) {
  const session = availableSessions.find(item => item.id === id);
  if (!session || busy) return;
  selected = id;
  localStorage.setItem('selectedSession', selected);
  state = null;
  $('message').textContent = '';
  $('reserve').disabled = true;
  $('reserve').textContent = '正在同步场次';
  $('state').textContent = '同步场次中';
  $('eventBadge').textContent = '门店快闪';
  $('remaining').textContent = '—';
  $('countdown').hidden = true;
  $('activityReminder').hidden = true;
  const venueSessions = availableSessions.filter(item => item.location === session.location);
  $('session').replaceChildren(...venueSessions.map(item => {
    const option = document.createElement('option');
    option.value = item.id;
    option.textContent = item.title + (item.starts ? ' · ' + formatEventTime(item.starts) : '');
    return option;
  }));
  $('session').value = id;
  $('eventSessionPicker').hidden = venueSessions.length < 2;
  for (const button of $('eventVenues').children) {
    button.setAttribute('aria-pressed', String(button.dataset.venue === session.location));
  }
  showSessionInfo(session);
  connectStatusStream();
  recoverTicket();
  $('activityBooking').disabled = false;
  $('activityNext').disabled = false;
  sync();
}
async function sync() {
  if (pending || !availableSessions.length) return;
  pending = true;
  const requested = selected;
  try {
    const start = Date.now();
    const response = await customerFetch('/api/status?session=' + requested, {signal:AbortSignal.timeout(12000)});
    if (!response.ok) throw Error('同步失败');
    const next = await response.json();
    if (requested !== selected) return;
    if(streamHealthy&&state&&next.serverTime<state.serverTime)return;
    state = next;
    offset = state.serverTime - (start + Date.now()) / 2;
    showSessionInfo(state);
    $('remaining').textContent = state.remaining;
    if ($('message').textContent === '连接中断，正在自动重试') $('message').textContent = '网络已恢复';
    render();
  } catch {
    if (requested !== selected) return;
    $('message').textContent = '连接中断，正在自动重试';
    $('reserve').disabled = true;
    state = null;
  } finally {
    pending = false;
    if (requested !== selected) sync();
  }
}

function render() {
  if (!state) return;
  const now = Date.now() + offset;
  const seconds = Math.ceil(Math.max(0, state.starts - now) / 1000);
  const ended = state.ends && now >= state.ends;
  const waiting = !ended && !state.paused && seconds > 0;
  const label = ended ? '本场已结束' : state.paused ? '放号已暂停' :
    waiting ? '等待开放' : state.remaining <= 0 ? '名额已约满' : '预约开放中';
  $('eventBadge').textContent = label;
  $('state').textContent = ticketCode ? '本机已有入场凭证' : label;
  $('countdown').hidden = !waiting;
  if (waiting) {
    $('countdown').textContent = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
      .map(value => String(value).padStart(2, '0')).join(':');
  }
  $('reserve').textContent = busy ? '正在预约…' : label === '预约开放中' ? '立即预约' : label;
  $('reserve').disabled = busy || label !== '预约开放中';
  $('activityReminder').hidden = !waiting;
}

function updateActivityTicket() {
  const booking = !$('activityConfirmation').hidden;
  $('reserve').hidden = !booking || Boolean(ticketCode);
  $('activityTicket').hidden = !booking || !ticketCode;
}

$('reserve').onclick = async () => {
  if (busy || $('reserve').disabled) return;
  const user = $('user').value.trim();
  if (!user) {
    $('message').textContent = '请先输入预约昵称';
    $('user').focus();
    return;
  }
  busy = true;
  $('session').disabled = true;
  $('user').disabled = true;
  render();
  try {
    const response = await customerFetch('/api/reserve', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({user, session:selected}), signal:AbortSignal.timeout(12000),
    });
    const data = await response.json().catch(() => null);
    if (!response.ok || !data) throw Error(data?.error || '暂时无法预约，请稍后重试。');
    const item=availableSessions.find(session=>session.id===selected);
    accountBookings.set(selected,{...item,session:selected,code:data.code,status:data.status});
    recoverTicket();
    $('message').textContent = data.status === 'verified' ? '此凭证已核销' :
      data.alreadyReserved ? '本场已预约' : '预约成功';
    await sync();
  } catch (error) {
    $('message').textContent = error.name === 'TimeoutError' ? '预约连接超时，可重试查看结果。' : error.message;
  } finally {
    busy = false;
    $('session').disabled = false;
    $('user').disabled = false;
    render();
  }
};
setInterval(render,100);
setInterval(()=>{if(!document.hidden && $('activityDialog').open&&!streamHealthy)sync();},500);
document.addEventListener('visibilitychange',()=>{if(!document.hidden && $('activityDialog').open)sync();});
async function refreshTicket(){if(!ticketCode||!$('memberDialog').open)return;const code=ticketCode,request=++ticketRequest;try{const r=await customerFetch('/api/ticket?code='+encodeURIComponent(code),{signal:AbortSignal.timeout(12000)});const t=await r.json();if(code!==ticketCode||request!==ticketRequest||!$('memberDialog').open)return;if(!r.ok)throw Error(t.error);$('qr').src=t.image;$('ticketStatus').textContent=t.status==='verified'?'已核销':'二维码每15秒刷新，到店扫码';}catch(e){if(code!==ticketCode||request!==ticketRequest)return;$('qr').removeAttribute('src');$('ticketStatus').textContent='二维码更新失败，请检查网络后重试';}}
async function sessions() {
  try {
    const response = await customerFetch('/api/sessions', {signal:AbortSignal.timeout(12000)});
    const items = await response.json();
    if (!response.ok || !Array.isArray(items)) throw Error('场次加载失败');
    const venues = new Map();
    availableSessions = items.map(item => ({
      ...item, title:publicActivityTitle(item.title), location:publicActivityLocation(item.location),
    }));
    for (const item of availableSessions) {
      if (!venues.has(item.location)) venues.set(item.location, item.id);
    }
    $('eventVenues').replaceChildren(...Array.from(venues, ([location, id]) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.venue = location;
      button.textContent = location;
      button.onclick = () => {
        if (button.getAttribute('aria-pressed') !== 'true') chooseSession(id);
      };
      return button;
    }));
    if (!items.length) {
      $('title').textContent = '暂无开放场次';
      $('message').textContent = '新的场次开放后会在这里显示';
      return;
    }
    const saved = Number(localStorage.getItem('selectedSession'));
    chooseSession(items.some(item => item.id === saved) ? saved : items[0].id);
    await refreshBookings().catch(()=>{});
    recoverTicket();
  } catch {
    $('title').textContent = '场次加载失败';
    $('message').textContent = '请检查连接后刷新页面';
  }
}
$('session').onchange = () => chooseSession(Number($('session').value));
setInterval(refreshTicket, 15000);
const sessionsReady = sessions();

function recoverTicket() {
  ticketCode = accountBookings.get(selected)?.code || '';
  $('ticket').hidden = !ticketCode;
  if (ticketCode) {
    $('code').textContent = ticketCode;
    refreshTicket();
  }
  updateActivityTicket();
}
$('user').addEventListener('input', recoverTicket);
window.addEventListener('online',()=>{sync();refreshTicket();});
window.addEventListener('offline',()=>{$('message').textContent='网络已断开，恢复网络后自动同步';$('qr').removeAttribute('src');$('reserve').disabled=true;state=null;});
