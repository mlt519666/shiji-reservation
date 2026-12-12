const activityDialog = $('activityDialog');
const mineDialog = $('mineDialog');
const productDialog = $('productDialog');
const cartDialog = $('cartDialog');
const startup = $('startup');
let sessionsSettled = false;
let catalogSettled = false;
function finishStartup() {
  if (sessionsSettled && catalogSettled) startup.classList.add('is-ready');
}
let slide = 0;
let rotationPaused = false;
let swipe;
let lastManualTurn = -Infinity;
let suppressSwipeClick = false;
const motion = matchMedia('(prefers-reduced-motion: reduce)');
const hero = $('heroActivity');
let currentSlide = null;
const heroProducts = [];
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

hero.onclick = event => {
  if (event.detail && suppressSwipeClick) return;
  if (currentSlide?.product) showProduct(currentSlide.product);
  else showActivity('details', currentSlide?.activity?.id);
};
$('tabActivity').onclick = $('activityDetails').onclick = () => showActivity('details');
$('activityBooking').onclick = () => showActivity('booking');
$('closeActivity').onclick = () => activityDialog.close();
$('activityReminder').onclick = () => $('openReminders').click();

function slides() {
  const results = [];
  let productIndex = 0;
  availableSessions.forEach((activity, i) => {
    results.push({activity});
    if (i % 2 === 0 && heroProducts[productIndex]) {
      results.push({product:heroProducts[productIndex++]});
    }
  });
  return results.concat(heroProducts.slice(productIndex).map(product => ({product})));
}

function renderSlide(animate = false) {
  const items = slides();
  currentSlide = items[slide] || null;
  const product = currentSlide?.product;
  const activity = currentSlide?.activity;
  const banner = $('heroBanner');
  const artwork = $('heroArtwork');
  const productArt = $('heroProductArt');
  artwork.dataset.theme = String(slide % 4);
  artwork.classList.toggle('with-photo', Boolean(product || activity?.banner));
  productArt.hidden = !product;
  if (product) productArt.src = product.image;
  else productArt.removeAttribute('src');
  banner.hidden = !activity?.banner;
  if (activity?.banner) {
    if (banner.getAttribute('src') !== activity.banner) banner.src = activity.banner;
  } else banner.removeAttribute('src');
  $('heroKind').textContent = product ? '门店精选' : '门店快闪';
  $('heroTitle').textContent = product?.title || activity?.title || '把小小快乐装进口袋';
  $('heroPlace').textContent = product ? yuan(product.cents) + ' / 抽' : (activity?.location || '免费预约，到店相见');
  $('heroCta').textContent = product ? '查看商品 ›' : '查看活动 ›';
  if (!animate) return;
  hero.classList.remove('is-rotating');
  requestAnimationFrame(() => hero.classList.add('is-rotating'));
}
$('heroBanner').onerror = () => {
  $('heroBanner').hidden = true;
  $('heroArtwork').classList.remove('with-photo');
};
document.addEventListener('sessions-ready', () => {
  slide = 0;
  renderSlide();
  sessionsSettled = true;
  finishStartup();
});
hero.addEventListener('focus', () => {rotationPaused = true;});
hero.addEventListener('blur', () => {rotationPaused = false;});

function turnHero(direction) {
  const count = slides().length;
  if (count < 2) return;
  slide = (slide + direction + count) % count;
  hero.style.setProperty('--turn-angle', direction > 0 ? '-12deg' : '12deg');
  renderSlide(true);
}

hero.addEventListener('pointerdown', event => {
  if (!event.isPrimary || event.button !== 0) return;
  suppressSwipeClick = false;
  swipe = {id: event.pointerId, x: event.clientX, y: event.clientY};
  hero.setPointerCapture(event.pointerId);
});
hero.addEventListener('pointerup', event => {
  if (swipe?.id !== event.pointerId) return;
  const dx = event.clientX - swipe.x;
  const dy = event.clientY - swipe.y;
  swipe = undefined;
  if (Math.abs(dx) < 36 || Math.abs(dx) <= Math.abs(dy) * 1.35) return;
  lastManualTurn = performance.now();
  suppressSwipeClick = true;
  turnHero(dx < 0 ? 1 : -1);
});
hero.addEventListener('lostpointercapture', event => {
  if (swipe?.id === event.pointerId) swipe = undefined;
});
hero.addEventListener('keydown', event => {
  if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
  event.preventDefault();
  turnHero(event.key === 'ArrowRight' ? 1 : -1);
});
setInterval(() => {
  if (motion.matches || document.hidden || rotationPaused || swipe ||
      performance.now() - lastManualTurn < 5000 || document.querySelector('dialog[open]')) return;
  turnHero(1);
}, 5000);

function shopKey() {
  let key = localStorage.getItem('demo-shop-key');
  if (!key) {
    key = Array.from(crypto.getRandomValues(new Uint8Array(32)), value => value.toString(16).padStart(2, '0')).join('');
    localStorage.setItem('demo-shop-key',key);
  }
  return key;
}

async function shopApi(path, data) {
  const headers = path.startsWith('catalog') ? {} : {'X-Demo-Shop-Key': shopKey()};
  if (data) headers['Content-Type'] = 'application/json';
  const result = await fetch('/api/demo-shop/' + path, {
    method: data ? 'POST' : 'GET', headers,
    body: data ? JSON.stringify(data) : undefined, signal: AbortSignal.timeout(5000)
  });
  if (result.status === 404 && path.startsWith('catalog?page=')) return {items:[],total:0};
  const payload = await result.json();
  if (!result.ok) throw Error(payload.error || '请稍后重试');
  return payload;
}

const yuan = cents => '¥' + (cents / 100).toFixed(2);
const shopProducts = new Map();
function photo(product, loading = 'lazy') {
  const image = element('img', undefined, 'shop-photo');
  image.alt = product.title + '示意图';
  image.loading = loading;
  image.decoding = 'async';
  image.draggable = false;
  image.src = product.image;
  return image;
}

function drawPrice(cents) {
  const price = element('span', undefined, 'shop-price draw-price');
  price.append(element('strong', yuan(cents)), element('span', '每抽'));
  return price;
}

const CART_KEY = 'shiji-cart';
function cartItems() {
  try {
    return Object.values(JSON.parse(localStorage.getItem(CART_KEY) || '{}'));
  } catch {
    return [];
  }
}

function updateCart(product, added) {
  const entries = new Map(cartItems().map(item => [item.id, item]));
  if (added) entries.set(product.id, {id:product.id, title:product.title, image:product.image, cents:product.cents});
  else entries.delete(product.id);
  localStorage.setItem(CART_KEY, JSON.stringify(Object.fromEntries(entries)));
  renderCart();
}

function renderCart() {
  const list = $('cartItems');
  const items = cartItems();
  $('cartCount').textContent = items.length ? ' · ' + items.length : '';
  list.replaceChildren();
  for (const item of items) {
    const row = element('article', undefined, 'cart-item');
    const info = element('div', undefined, 'cart-item-info');
    const actions = element('div', undefined, 'cart-item-actions');
    const pay = element('button', '去结算', 'soft-button cart-pay');
    const remove = element('button', '移除', 'soft-button');
    pay.setAttribute('aria-label', '结算 ' + item.title);
    remove.setAttribute('aria-label', '移除 ' + item.title);
    pay.onclick = async () => {
      pay.disabled = true;
      $('cartMessage').textContent = '';
      try {
        const product = await shopApi('catalog?product=' + encodeURIComponent(item.id));
        if (cartDialog.open && cartItems().some(entry => entry.id === item.id)) showProduct(product, null, true);
      } catch (error) {
        $('cartMessage').textContent = error.message;
      } finally {
        pay.disabled = false;
      }
    };
    remove.onclick = () => updateCart(item, false);
    info.append(element('strong', item.title), drawPrice(item.cents));
    actions.append(pay, remove);
    info.append(actions);
    row.append(photo(item), info);
    list.append(row);
  }
  if (!items.length) list.textContent = '购物车还是空的。';
}
function openCart() {
  renderCart();
  $('cartMessage').textContent = '';
  if (!cartDialog.open) cartDialog.showModal();
}
$('openCart').onclick = $('mineCart').onclick = openCart;
$('closeCart').onclick = () => cartDialog.close();
window.addEventListener('storage', event => {if (event.key === CART_KEY) renderCart();});
renderCart();

let catalogPage = 1;
let catalogLoading = false;
let catalogFinished = false;
let catalogFailed = false;
const catalogObserver = new IntersectionObserver(entries => {
  if (!catalogFailed && entries.some(entry => entry.isIntersecting)) loadCatalog();
}, {rootMargin:'0px 0px 80px'});
const catalogGrid = $('shopCatalog');
const catalogMarker = $('shopSentinel');

function productCard(product) {
  shopProducts.set(product.id, product);
  const button = element('button', undefined, 'shop-item');
  const tag = element('span', '抽', 'draw-sticker');
  tag.setAttribute('aria-hidden', 'true');
  button.append(photo(product), tag, element('strong', product.title),
    element('small', product.description), drawPrice(product.cents));
  button.onclick = () => showProduct(product);
  return button;
}

async function loadCatalog() {
  if (catalogLoading || catalogFinished) return;
  catalogLoading = true;
  catalogFailed = false;
  catalogObserver.unobserve(catalogMarker);
  $('shopRetry').hidden = true;
  catalogGrid.setAttribute('aria-busy','true');
  $('shopCatalogMessage').textContent = '商品加载中…';
  try {
    const {items, total} = await shopApi('catalog?page=' + catalogPage);
    for (let i = 0; i < items.length; i += 4) {
      const group = element('div',undefined,'shop-group');
      group.append(...items.slice(i,i + 4).map(productCard));
      catalogGrid.append(group);
    }
    if (catalogPage === 1 && items.length) {
      heroProducts.push(...items.filter(product => product.featured));
      renderSlide();
    }
    catalogPage++;
    catalogFinished = shopProducts.size >= total || items.length === 0;
    $('shopCatalogMessage').textContent = !total ? '门店商品暂未开放' : catalogFinished ? '啊噢~已经没有啰~' : '';
    $('shopBack').hidden = !total || !catalogFinished;
  } catch (error) {
    catalogFailed = true;
    $('shopCatalogMessage').textContent = error.message || '商品加载失败';
    $('shopRetry').hidden = false;
  } finally {
    catalogSettled = true;
    finishStartup();
    catalogLoading = false;
    catalogGrid.setAttribute('aria-busy','false');
    if (!catalogFailed && !catalogFinished) catalogObserver.observe(catalogMarker);
  }
}
$('shopRetry').onclick = loadCatalog;
$('shopBack').onclick = () => {
  const first = catalogGrid.querySelector('button');
  if (!first) return;
  first.focus({preventScroll:true});
  $('shopTitle').scrollIntoView({block:'start',behavior:motion.matches ? 'instant' : 'smooth'});
};
renderSlide();

function variantArtwork(variant, loading = 'lazy') {
  if (variant.image) return photo({image:variant.image, title:variant.name}, loading);
  const art = element('span', undefined, 'hidden-variant');
  const silhouette = element('img');
  silhouette.alt = '';
  silhouette.src = variant.silhouette;
  const mystery = element('b', '？');
  mystery.setAttribute('aria-hidden', 'true');
  art.append(silhouette, mystery);
  return art;
}

function showProduct(product, order = null, checkout = false) {
  if (productBusy) return;
  const content = $('productContent');
  activeProduct = product;
  $('productHeading').textContent = product.title;
  const image = photo(product, 'eager');
  image.classList.add('product-photo');
  const art = element('div', undefined, 'product-art');
  art.append(image);
  const variants = element('div', undefined, 'variant-grid');
  function selectVariant(index) {
    art.replaceChildren(variantArtwork(product.variants[index], 'eager'));
    variants.querySelectorAll('button').forEach((button, position) =>
      button.setAttribute('aria-pressed', String(position === index)));
  }
  product.variants.forEach((variant, index) => {
    const button = element('button');
    button.setAttribute('aria-pressed', String(index === 0));
    button.setAttribute('aria-label', variant.name);
    button.append(variantArtwork(variant), element('span', variant.name));
    button.onclick = () => selectVariant(index);
    variants.append(button);
  });
  const status = element('p', '', 'shop-status');
  status.setAttribute('role','status');
  const action = element('button', '', 'primary');
  const add = element('button', '加入购物车', 'soft-button');
  const actions = element('div', undefined, 'purchase-actions');
  const goCart = element('button', '查看购物车', 'soft-button');
  goCart.hidden = true;
  goCart.onclick = () => {productDialog.close();openCart();};
  const notice = element('p', '当前仅支持测试结算，不会扣款。', 'checkout-note');
  actions.append(action, add);
  content.replaceChildren(art, element('p', product.description, 'product-description'), drawPrice(order?.cents ?? product.cents),
    element('h3', '款式预览'), variants, element('p', '每抽获得 1 款，含隐藏款在内各款等概率。', 'draw-rules'),
    notice, status, actions, goCart);
  $('closeProduct').disabled = false;
  add.onclick = () => {
    try {
      const alreadyAdded = cartItems().some(item => item.id === product.id);
      if (!alreadyAdded) updateCart(product, true);
      status.textContent = alreadyAdded ? '这件商品已在购物车。' : '已加入购物车，可以稍后结算。';
      goCart.hidden = false;
      goCart.scrollIntoView({block:'nearest'});
    } catch {
      status.textContent = '购物车保存失败，请检查浏览器存储设置。';
    }
  };
  function render() {
    add.hidden = Boolean(order) || checkout;
    action.textContent = !checkout && !order ? '购买' :
      !order?.paid_at ? '确认付款 · ' + yuan(order?.cents ?? product.cents) :
      !order.variant ? '抽取款式' : '已完成抽取';
    notice.hidden = (!checkout && !order) || Boolean(order?.paid_at);
    if (order?.variant) {
      selectVariant(order.variant_index);
      status.textContent = '抽取结果：' + product.variants[order.variant_index].name;
    } else if (order?.paid_at) {
      status.textContent = '测试结算已确认，可以抽取。';
    }
    action.disabled = Boolean(order?.variant);
  }
  render();
  const requestKey = 'demo-shop-pending:' + product.id;
  const directCheckout = !order;
  action.onclick = async () => {
    if (productBusy) return;
    if (!order && !checkout) {
      checkout = true;
      goCart.hidden = true;
      status.textContent = '';
      render();
      action.scrollIntoView({block:'nearest'});
      return;
    }
    productBusy = true;
    action.disabled = true;
    $('closeProduct').disabled = true;
    try {
      const draw = Boolean(order?.paid_at);
      if (!order) {
        const requestId = localStorage.getItem(requestKey) || crypto.randomUUID();
        localStorage.setItem(requestKey, requestId);
        order = await shopApi('create',{product: product.id, requestId});
      }
      if (draw) order = await shopApi('draw',{order: order.id});
      else {
        order = await shopApi('simulate-payment',{order: order.id});
        if (directCheckout) localStorage.removeItem(requestKey);
        if (cartItems().some(item => item.id === product.id)) updateCart(product, false);
      }
      render();
    } catch (error) {
      render();
      status.textContent = error.message;
    } finally {
      productBusy = false;
      $('closeProduct').disabled = false;
      action.disabled = Boolean(order?.variant);
      if (activeProduct === product && mineDialog.open && mineSection === 'orders') loadMine('orders');
    }
  };
  if (!productDialog.open) productDialog.showModal();
  productDialog.scrollTop = 0;
}
$('closeProduct').onclick = () => productDialog.close();
productDialog.addEventListener('cancel', event => {if (productBusy) event.preventDefault();});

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
  $('mineIdentity').textContent = localStorage.getItem('display-nickname') || identity || '访客';
  $('mineSettings').hidden = section !== 'settings';
  mineDialog.querySelectorAll('[data-mine]').forEach(button =>
    button.setAttribute('aria-pressed',String(button.dataset.mine === section)));
  if (!section) return;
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
    if (!content.children.length) content.textContent = '当前昵称暂无预约记录。';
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
      const status = order.variant ? '已抽取' : order.paid_at ? '待抽取' : '待付款';
      content.append(mineRow(order.title, yuan(order.cents) + ' · ' + status,
        '查看订单', async () => {
          try {
            const product = shopProducts.get(order.product) ||
              await shopApi('catalog?product=' + encodeURIComponent(order.product));
            showProduct(product, order);
          } catch (error) {
            content.append(element('p',error.message));
          }
        }));
    }
    for (const order of redeemed.value?.orders || []) {
      if (section === 'coupons' && (order.kind !== 'voucher' || order.status !== 'fulfilled')) continue;
      const status = {pending:'待领取', fulfilled:'已领取',cancelled:'已取消'}[order.status];
      content.append(mineRow(customerLabel(order.title,'积分兑换'),'积分兑换 · ' + status + ' · ' + publicActivityLocation(order.store)));
    }
    if (demoOrders.status === 'rejected' || redeemed.status === 'rejected') {
      content.append(element('p','部分记录加载失败，请重新打开查看。'));
    }
    if (!content.children.length) content.textContent = section === 'coupons' ? '暂无已领取的积分现金券。' : '暂无订单。';
  } catch (error) {
    if (request === mineRequest) content.textContent = error.message;
  }
}
$('openMine').onclick = () => {loadMine(null);mineDialog.showModal();};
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
  $('mineIdentity').textContent = name || $('user').value.trim() || '访客';
  $('mineContent').textContent = '本机昵称已保存';
};
loadCatalog();
