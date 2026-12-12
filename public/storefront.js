const activityDialog = $('activityDialog');
const mineDialog = $('mineDialog');
const productDialog = $('productDialog');
let slide = 0;
let rotationPaused = false;
const motion = matchMedia('(prefers-reduced-motion: reduce)');
let autoplayPaused = motion.matches;
let mineRequest = 0;
let productBusy = false;
let activeProduct = null;

function selectActivity(id) {
  if (!id || busy || Number($('session').value) === id) return;
  $('session').value = String(id);
  $('session').onchange();
}

function showActivity(panel, id) {
  selectActivity(id);
  const booking = panel === 'booking';
  activityDialog.querySelector('.event-card').hidden = booking;
  activityDialog.querySelector('.reserve-card').hidden = !booking;
  $('activityDetails').setAttribute('aria-pressed', String(!booking));
  $('activityBooking').setAttribute('aria-pressed', String(booking));
  if (!activityDialog.open) activityDialog.showModal();
  if (booking) sync();
}

$('heroActivity').onclick = () => showActivity('details', availableSessions[slide]?.id);
$('openActivity').onclick = $('tabActivity').onclick = $('activityDetails').onclick = () => showActivity('details');
$('openBooking').onclick = $('activityBooking').onclick = () => showActivity('booking');
$('closeActivity').onclick = () => activityDialog.close();
$('activityReminder').onclick = () => $('openReminders').click();

function renderSlide(animate = false) {
  const item = availableSessions[slide];
  $('heroTitle').textContent = item?.title || '查看活动';
  $('heroPlace').textContent = item?.location || '';
  const count = availableSessions.length;
  $('heroPosition').textContent = count ? (slide + 1) + ' / ' + count : '';
  for (const id of ['previousHero','nextHero','pauseHero']) $(id).disabled = count < 2;
  $('pauseHero').textContent = autoplayPaused ? '继续轮播' : '暂停轮播';
  $('pauseHero').setAttribute('aria-pressed', String(autoplayPaused));
  if (!animate) return;
  const card = $('heroActivity');
  card.classList.remove('is-rotating');
  requestAnimationFrame(() => card.classList.add('is-rotating'));
}
document.addEventListener('sessions-ready', () => {slide = 0;renderSlide();});
$('heroActivity').addEventListener('focus', () => {rotationPaused = true;});
$('heroActivity').addEventListener('blur', () => {rotationPaused = false;});
function advanceSlide(step) {
  if (availableSessions.length < 2) return;
  slide = (slide + step + availableSessions.length) % availableSessions.length;
  renderSlide(true);
}
$('previousHero').onclick = () => advanceSlide(-1);
$('nextHero').onclick = () => advanceSlide(1);
$('pauseHero').onclick = () => {autoplayPaused = !autoplayPaused;renderSlide();};
setInterval(() => {
  if (autoplayPaused || document.hidden || rotationPaused || document.querySelector('dialog[open]')) return;
  advanceSlide(1);
}, 5500);
renderSlide();

function shopKey() {
  let key = localStorage.getItem('demo-shop-key');
  if (!key) {
    key = Array.from(crypto.getRandomValues(new Uint8Array(32)), value => value.toString(16).padStart(2, '0')).join('');
    localStorage.setItem('demo-shop-key',key);
  }
  return key;
}

async function shopApi(path, data) {
  const headers = path === 'catalog' ? {} : {'X-Demo-Shop-Key': shopKey()};
  if (data) headers['Content-Type'] = 'application/json';
  const result = await fetch('/api/demo-shop/' + path, {
    method: data ? 'POST' : 'GET', headers,
    body: data ? JSON.stringify(data) : undefined, signal: AbortSignal.timeout(5000)
  });
  if (result.status === 404 && path === 'catalog') return [];
  const payload = await result.json();
  if (!result.ok) throw Error(payload.error || '请稍后重试');
  return payload;
}

const yuan = cents => '¥' + (cents / 100).toFixed(2);
const shopProducts = new Map();
function photo(product) {
  const image = element('span', undefined, 'shop-photo ' + product.id);
  image.setAttribute('role','img');
  image.setAttribute('aria-label',product.title + '示意图');
  return image;
}

async function loadCatalog() {
  const grid = $('shopCatalog');
  try {
    for (const product of await shopApi('catalog')) {
      shopProducts.set(product.id, product);
      const button = element('button', undefined, 'shop-item');
      button.append(photo(product), element('strong', product.title),
        element('small', product.description), element('span', yuan(product.cents), 'shop-price'));
      button.onclick = () => showProduct(product);
      grid.append(button);
    }
    $('shopCatalogMessage').textContent = shopProducts.size ? '' : '门店商品暂未开放';
  } catch (error) {
    $('shopCatalogMessage').textContent = error.message;
  } finally {
    grid.setAttribute('aria-busy','false');
  }
}

function showProduct(product, order = null) {
  const content = $('productContent');
  activeProduct = product;
  $('productHeading').textContent = product.title;
  const image = photo(product);
  image.classList.add('product-photo');
  const status = element('p', '', 'shop-status');
  status.setAttribute('role','status');
  const action = element('button', '', 'primary');
  content.replaceChildren(image, element('p', product.description),
    element('strong', yuan(order?.cents ?? product.cents), 'shop-price'),
    element('p', '演示流程。每单随机获得 1 款，各款等概率。款式：' + product.variants.join('、') + '。'), status, action);
  function render() {
    action.textContent = !order ? '创建演示订单' : !order.paid_at ? '模拟支付' : !order.variant ? '抽取款式' : '已完成抽取';
    action.disabled = productBusy || Boolean(order?.variant);
    status.textContent = !order ? '' : order.variant ? '抽取结果：' + order.variant :
      order.paid_at ? '支付校验通过，可以抽取' : '订单待支付';
  }
  render();
  const requestKey = 'demo-shop-pending:' + product.id;
  action.onclick = async () => {
    if (productBusy) return;
    productBusy = true;
    action.disabled = true;
    try {
      if (!order) {
        const requestId = localStorage.getItem(requestKey) || crypto.randomUUID();
        localStorage.setItem(requestKey, requestId);
        order = await shopApi('create',{product: product.id, requestId});
        localStorage.removeItem(requestKey);
      } else {
        const step = order.paid_at ? 'draw' : 'simulate-payment';
        order = await shopApi(step,{order: order.id});
      }
      render();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      productBusy = false;
      action.disabled = Boolean(order?.variant);
      if (activeProduct === product && mineDialog.open && mineSection === 'orders') loadMine('orders');
    }
  };
  if (!productDialog.open) productDialog.showModal();
}
$('closeProduct').onclick = () => productDialog.close();

let mineSection = 'bookings';
function mineRow(title, description, label, handler) {
  const row = element('article', undefined, 'mine-entry');
  row.append(element('strong',title), element('p',description));
  if (handler) {
    const button = element('button',label,'soft-button');
    button.onclick = handler;
    row.append(button);
  }
  return row;
}
function demoBookings() {
  const user = $('user').value.trim();
  if (!user) return [];
  return availableSessions.filter(item => localStorage.getItem('ticket:' + item.id + ':' + user));
}
function personalTicket() {
  if (ticketCode) return ticketCode;
  const user = $('user').value.trim();
  const last = localStorage.getItem('booking-last-session:' + user);
  return (last && localStorage.getItem('ticket:' + last + ':' + user)) ||
    demoBookings().map(item => localStorage.getItem('ticket:' + item.id + ':' + user))[0] || '';
}
async function loadMine(section) {
  mineSection = section;
  const request = ++mineRequest;
  const content = $('mineContent');
  const identity = $('user').value.trim();
  content.replaceChildren();
  $('mineIdentity').textContent = localStorage.getItem('display-nickname') || identity || '本地体验';
  $('mineSettings').hidden = section !== 'settings';
  mineDialog.querySelectorAll('[data-mine]').forEach(button =>
    button.setAttribute('aria-pressed',String(button.dataset.mine === section)));
  if (section === 'settings') {
    $('displayNickname').value = localStorage.getItem('display-nickname') || '';
    return;
  }
  if (section === 'bookings') {
    for (const item of demoBookings()) {
      content.append(mineRow(item.title, item.location + ' · ' + timestamp(item.starts), '查看入场凭证', () => {
        selectActivity(item.id);
        openMember();
      }));
    }
    if (!content.children.length) content.textContent = '本机当前体验身份暂无预约。';
    return;
  }
  const code = personalTicket();
  try {
    const checkout = section === 'orders' && shopProducts.size ? shopApi('orders') : Promise.resolve([]);
    async function redemptionHistory() {
      const orders = [];
      if (!code) return {orders};
      for (let page = 1; ; page++) {
        const data = await mallApi('mall?' + new URLSearchParams({code,page}));
        if (request !== mineRequest || !mineDialog.open) return {orders:[]};
        orders.push(...data.orders);
        if (data.page * data.size >= data.total || data.page !== page) return {orders};
      }
    }
    const redemption = redemptionHistory();
    const [demoOrders, redeemed] = await Promise.allSettled([checkout, redemption]);
    if (request !== mineRequest || identity !== $('user').value.trim() || !mineDialog.open) return;
    for (const order of demoOrders.value || []) {
      const product = shopProducts.get(order.product);
      const status = order.variant ? '已抽取 · ' + order.variant : order.paid_at ? '待抽取' : '待模拟支付';
      content.append(mineRow(order.title, '演示订单 · ' + yuan(order.cents) + ' · ' + status,
        '查看订单', product && (() => showProduct(product, order))));
    }
    for (const order of redeemed.value?.orders || []) {
      if (section === 'coupons' && (order.kind !== 'voucher' || order.status !== 'fulfilled')) continue;
      const status = {pending:'待领取', fulfilled:'已领取',cancelled:'已取消'}[order.status];
      content.append(mineRow(order.title,'积分兑换 · ' + status + ' · ' + order.store));
    }
    if (demoOrders.status === 'rejected' || redeemed.status === 'rejected') {
      content.append(element('p','部分记录加载失败，请重新打开查看。'));
    }
    if (!content.children.length) content.textContent = section === 'coupons' ? '暂无已领取的积分现金券。' : '暂无订单。';
  } catch (error) {
    if (request === mineRequest) content.textContent = error.message;
  }
}
$('openMine').onclick = () => {mineDialog.showModal();loadMine('bookings');};
$('closeMine').onclick = () => mineDialog.close();
mineDialog.querySelectorAll('[data-mine]').forEach(button => {
  button.onclick = () => {
    const section = button.dataset.mine;
    if (section === 'member' || section === 'points') {
      const code = personalTicket();
      if (!ticketCode && code) {
        const booking = demoBookings().find(item => localStorage.getItem('ticket:' + item.id + ':' + $('user').value.trim()) === code);
        if (booking) selectActivity(booking.id);
      }
      openMember();
      if (section === 'points') $('pointsRecords').scrollIntoView({block:'start'});
    } else loadMine(section);
  };
});
$('mineSettings').onsubmit = event => {
  event.preventDefault();
  const name = $('displayNickname').value.trim();
  localStorage.setItem('display-nickname',name);
  $('mineIdentity').textContent = name || $('user').value.trim() || '本地体验';
  $('mineContent').textContent = '本机昵称已保存';
};
loadCatalog();
