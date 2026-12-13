const activityDialog = $('activityDialog');
const mineDialog = $('mineDialog');
const productDialog = $('productDialog');
const cartDialog = $('cartDialog');
$('leaveShop').onclick = () => {
  sessionStorage.removeItem('shiji-shop-entry');
  location.replace('/');
};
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

function showActivity(panel, id) {
  const wasOpen = activityDialog.open;
  if (id && id !== selected) chooseSession(id);
  const booking = panel === 'booking';
  $('activitySelection').hidden = booking;
  $('activityConfirmation').hidden = !booking;
  $('activityNext').hidden = booking;
  $('activityDetails').setAttribute('aria-pressed', String(!booking));
  $('activityBooking').setAttribute('aria-pressed', String(booking));
  updateActivityTicket();
  if (!activityDialog.open) activityDialog.showModal();
  if (!wasOpen || activityDialog.dataset.panel !== panel) {
    activityDialog.querySelector('.member-content').scrollTop = 0;
    activityDialog.dataset.panel = panel;
  }
  if (booking || !wasOpen) sync();
}

hero.onclick = event => {
  if (event.detail && suppressSwipeClick) return;
  if (currentSlide?.product) showProduct(currentSlide.product);
  else showActivity('details', currentSlide?.activity?.id);
};
$('tabActivity').onclick = $('activityDetails').onclick = () => showActivity('details');
$('activityBooking').onclick = () => showActivity('booking');
$('activityNext').onclick = () => {
  showActivity('booking');
  $('activityBooking').focus();
};
$('activityMyBookings').onclick = () => {
  activityDialog.close();
  loadMine('bookings');
  mineDialog.showModal();
};
$('activityTicket').onclick = () => {
  activityDialog.close();
  openMember();
};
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
  cardTheme(product,activity,artwork);
  artwork.classList.add('with-photo');
  productArt.hidden = !product;
  if (product) productArt.src = product.image;
  else productArt.removeAttribute('src');
  banner.hidden = Boolean(product);
  const bannerImage = activity?.banner || activityArtwork;
  if (!product && banner.getAttribute('src') !== bannerImage) banner.src = bannerImage;
  $('heroKind').textContent = product ? '门店精选' : '门店快闪';
  $('heroTitle').textContent = product?.title || activity?.title || '把小小快乐装进口袋';
  $('heroPlace').textContent = product ? yuan(product.cents) + ' / 抽' : (activity?.location || '免费预约，到店相见');
  $('heroPlace').classList.toggle('money-amount', Boolean(product));
  $('heroCta').textContent = product ? '查看商品 ›' : '查看活动 ›';
  if (!animate) return;
  hero.classList.remove('is-rotating');
  requestAnimationFrame(() => hero.classList.add('is-rotating'));
}
function cardTheme(product,activity,artwork) {
  const palette = product ? 'product' : ['peach','mint','purple','blue'][(activity?.id || 0) % 4];
  hero.dataset.palette = palette;
  artwork.dataset.palette = palette;
}
$('heroBanner').onerror = () => {
  if ($('heroBanner').getAttribute('src') !== activityArtwork) {
    $('heroBanner').src = activityArtwork;
    return;
  }
  $('heroBanner').hidden = true;
  $('heroArtwork').classList.remove('with-photo');
};
sessionsReady.then(() => {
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
  const headers = /^(catalog|feed)(?:\?|$)/.test(path) ? {} : {'X-Demo-Shop-Key': shopKey()};
  if (data) headers['Content-Type'] = 'application/json';
  let result;
  try {
    result = await fetch('/api/demo-shop/' + path, {
      method: data ? 'POST' : 'GET', headers,
      body: data ? JSON.stringify(data) : undefined, signal: AbortSignal.timeout(20000)
    });
  } catch {
    throw Error('门店商品连接超时或已断开，请重试。');
  }
  const payload = await result.json().catch(() => null);
  if (payload === null) throw Error('门店商品服务暂时无法响应，请重试。');
  if (result.status === 404 && payload.error === '门店商品暂未开放') {
    if (path.startsWith('catalog?page=')) return {items:[],total:0};
    if (path === 'orders') return [];
  }
  if (!result.ok) throw Error(payload.error || '请稍后重试');
  return payload;
}

const SHIPPING_KEY = 'shiji-shipping-address';
const shippingDialog = $('shippingDialog');
const shippingForm = $('shippingForm');
let savedShipping = null;
let shippingChanged;
try {
  const address = JSON.parse(localStorage.getItem(SHIPPING_KEY));
  if (address && ['name','phone','region','street'].every(key => typeof address[key] === 'string' && address[key])) {
    savedShipping = address;
  }
} catch {
  // Invalid or unavailable browser storage should not prevent browsing.
}

function shippingDetails(address) {
  const details = element('div', undefined, 'shipping-details');
  details.append(element('strong', address.name + ' · ' + address.phone),
    element('p', address.region + ' ' + address.street));
  return details;
}

function openShipping(onChange) {
  shippingChanged = onChange;
  shippingForm.reset();
  $('shipPhone').setCustomValidity('');
  for (const input of shippingForm.querySelectorAll('input')) {
    input.value = savedShipping?.[input.name] || '';
  }
  $('shippingMessage').textContent = '';
  $('removeShipping').hidden = !savedShipping;
  shippingDialog.showModal();
}

function saveShipping(address) {
  try {
    if (address) localStorage.setItem(SHIPPING_KEY, JSON.stringify(address));
    else localStorage.removeItem(SHIPPING_KEY);
  } catch {
    $('shippingMessage').textContent = '当前浏览器无法保存地址';
    return;
  }
  savedShipping = address;
  shippingDialog.close();
  shippingChanged?.();
}

$('mineShipping').onclick = () => openShipping();
$('closeShipping').onclick = () => shippingDialog.close();
$('removeShipping').onclick = () => saveShipping(null);
$('shipPhone').oninput = () => $('shipPhone').setCustomValidity('');
shippingForm.onsubmit = event => {
  event.preventDefault();
  const address = Object.fromEntries(Array.from(new FormData(shippingForm), ([key,value]) => [key,value.trim()]));
  if (Object.values(address).some(value => !value || /[\x00-\x1f\x7f]/.test(value))) {
    $('shippingMessage').textContent = '请完整填写四项收货信息';
    return;
  }
  const phoneLength = address.phone.replace(/\D/g, '').length;
  if (!/^\+?[0-9][0-9 -]+[0-9]$/.test(address.phone) || phoneLength < 7 || phoneLength > 15) {
    $('shipPhone').setCustomValidity('请输入有效的联系电话');
    $('shipPhone').reportValidity();
    return;
  }
  saveShipping(address);
};

function renderShipping(card, address, onChange, disabled = false) {
  const heading = element('strong', onChange ? '收货地址' : '订单收货地址');
  card.replaceChildren(heading, address ? shippingDetails(address) : element('p', '请填写收货地址'));
  if (onChange) {
    const edit = element('button', address ? '修改地址' : '填写地址', 'soft-button');
    edit.type = 'button';
    edit.disabled = disabled;
    edit.onclick = () => openShipping(onChange);
    card.append(edit);
  }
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
  price.append(element('strong', yuan(cents), 'money-amount'), element('span', '每抽'));
  return price;
}

const CART_KEY = 'shiji-cart';
let organizingCart = false;
let checkoutQuote = null;
let cartBusy = false;
const cartSelection = new Set();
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
  checkoutQuote = null;
  renderCart();
}

function pendingShopRequest(id) {
  const key = 'demo-shop-pending:' + id;
  const request = localStorage.getItem(key) || crypto.randomUUID();
  localStorage.setItem(key, request);
  return request;
}

function updateCartControls(items) {
  const selected = items.filter(item => cartSelection.has(item.id));
  $('cartFooter').hidden = !items.length;
  $('cartTotal').replaceChildren('已选 ' + selected.length + ' 件 · ',
    element('strong', yuan(selected.reduce((sum,item) => sum + item.cents,0)), 'money-amount'));
  $('checkoutAll').textContent = checkoutQuote ? '确认测试付款' : '一键结算';
  $('checkoutAll').hidden = organizingCart;
  $('checkoutAll').disabled = cartBusy || !selected.length || Boolean(checkoutQuote && !savedShipping);
  const shipping = $('cartShipping');
  shipping.hidden = !checkoutQuote || organizingCart;
  if (!shipping.hidden) renderShipping(shipping, savedShipping, renderCart, cartBusy);
  $('removeSelected').hidden = !organizingCart;
  $('removeSelected').disabled = !selected.length;
  $('selectCart').checked = items.length > 0 && selected.length === items.length;
  $('selectCart').indeterminate = selected.length > 0 && selected.length < items.length;
  $('selectCart').disabled = cartBusy;
}

function renderCart() {
  const list = $('cartItems');
  const items = cartItems();
  $('cartCount').textContent = items.length ? ' · ' + items.length : '';
  $('cartTools').hidden = !items.length;
  $('organizeCart').textContent = organizingCart ? '完成整理' : '一键整理';
  $('organizeCart').setAttribute('aria-pressed', String(organizingCart));
  $('organizeCart').disabled = cartBusy;
  for (const id of cartSelection) if (!items.some(item => item.id === id)) cartSelection.delete(id);
  updateCartControls(items);
  list.replaceChildren();
  for (const item of items) {
    const row = element('article', undefined, 'cart-item');
    const info = element('div', undefined, 'cart-item-info');
    const actions = element('div', undefined, 'cart-item-actions');
    const pay = element('button', '去结算', 'soft-button cart-pay');
    const remove = element('button', '移除', 'soft-button');
    pay.setAttribute('aria-label', '结算 ' + item.title);
    remove.setAttribute('aria-label', '移除 ' + item.title);
    pay.disabled = remove.disabled = cartBusy;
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
    const choose = element('input',undefined,'cart-choose');
    choose.type = 'checkbox';
    choose.checked = cartSelection.has(item.id);
    choose.disabled = cartBusy;
    choose.setAttribute('aria-label', '选择 ' + item.title);
    choose.onchange = () => {
      if (choose.checked) cartSelection.add(item.id);
      else cartSelection.delete(item.id);
      checkoutQuote = null;
      $('cartMessage').textContent = '';
      updateCartControls(items);
    };
    if (!organizingCart) {
      actions.append(pay, remove);
      info.append(actions);
    }
    const selection = element('label',undefined,'cart-choice');
    selection.append(choose);
    row.append(photo(item),info,selection);
    list.append(row);
  }
  if (!items.length) list.textContent = '购物车还是空的。';
}
function openCart() {
  checkoutQuote = null;
  renderCart();
  $('cartMessage').textContent = '';
  if (!cartDialog.open) cartDialog.showModal();
}
$('openCart').onclick = $('mineCart').onclick = openCart;
$('closeCart').onclick = () => {if (!cartBusy) cartDialog.close();};
cartDialog.addEventListener('cancel', event => {if (cartBusy) event.preventDefault();});
cartDialog.addEventListener('close', () => {organizingCart = false;cartSelection.clear();});
$('organizeCart').onclick = () => {
  organizingCart = !organizingCart;
  checkoutQuote = null;
  cartSelection.clear();
  $('cartMessage').textContent = '';
  renderCart();
};
$('selectCart').onchange = event => {
  const items = cartItems();
  cartSelection.clear();
  if (event.currentTarget.checked) items.forEach(item => cartSelection.add(item.id));
  checkoutQuote = null;
  $('cartMessage').textContent = '';
  renderCart();
};
$('removeSelected').onclick = () => {
  const remaining = cartItems().filter(item => !cartSelection.has(item.id));
  localStorage.setItem(CART_KEY, JSON.stringify(Object.fromEntries(remaining.map(item => [item.id,item]))));
  $('cartMessage').textContent = '已移除所选商品。';
  renderCart();
};
$('checkoutAll').onclick = async () => {
  if (cartBusy || organizingCart) return;
  if (!checkoutQuote) {
    checkoutQuote = cartItems().filter(item => cartSelection.has(item.id));
    if (!checkoutQuote.length) {checkoutQuote = null;return;}
    $('cartMessage').textContent = '本次结算 ' + checkoutQuote.length + ' 件。仅测试结算，不会扣款。';
    renderCart();
    return;
  }
  if (!savedShipping) return;
  cartBusy = true;
  $('closeCart').disabled = true;
  renderCart();
  try {
    const items = checkoutQuote.map(item => ({product:item.id,cents:item.cents,requestId:pendingShopRequest(item.id)}));
    const orders = await shopApi('checkout',{items,shipping:savedShipping});
    const settled = new Set(items.map(item => item.product));
    const left = cartItems().filter(item => !settled.has(item.id));
    localStorage.setItem(CART_KEY, JSON.stringify(Object.fromEntries(left.map(item => [item.id,item]))));
    items.forEach(item => localStorage.removeItem('demo-shop-pending:' + item.product));
    checkoutQuote = null;
    cartDialog.close();
    openBatch(orders);
  } catch (error) {
    $('cartMessage').textContent = error.message;
  } finally {
    cartBusy = false;
    $('closeCart').disabled = false;
    renderCart();
  }
};
window.addEventListener('storage', event => {
  if (event.key === CART_KEY) {
    if (!cartBusy) checkoutQuote = null;
    renderCart();
  }
});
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

let feedTimer;
function startDrawTicker(product, ticker) {
  clearInterval(feedTimer);
  let entries = [];
  let index = 0;
  let ticks = 0;
  function display() {
    const item = entries[index];
    ticker.classList.toggle('rare-draw', Boolean(item?.hidden));
    ticker.replaceChildren(item
      ? element('span', item.alias + ' · ' + timestamp(item.time) + ' · 抽到' + item.name, 'draw-ticker-line')
      : element('span', '暂无公开抽取记录'));
  }
  async function refresh() {
    try {
      entries = await shopApi('feed?product=' + encodeURIComponent(product.id));
      index = 0;
      display();
    } catch {
      if (!entries.length) ticker.textContent = '抽取播报暂不可用';
    }
  }
  void refresh();
  feedTimer = setInterval(() => {
    if (document.hidden || document.querySelector('#revealDialog[open]')) return;
    if (++ticks % 5 === 0) {void refresh();return;}
    if (motion.matches || entries.length < 2) return;
    index = (index + 1) % entries.length;
    display();
  }, 4000);
}

const revealDialog = $('revealDialog');
$('closeReveal').onclick = () => revealDialog.close();
async function showReveal(order, status) {
  const active = () => status.isConnected && status.closest('dialog')?.open;
  try {
    const result = await shopApi('reveal?order=' + encodeURIComponent(order.id));
    if (!active()) return false;
    const image = photo({image:result.image,title:result.name},'eager');
    await image.decode();
    if (!active()) return false;
    $('revealContent').replaceChildren(image, element('strong',result.name));
    if (!revealDialog.open) revealDialog.showModal();
    return true;
  } catch {
    status.textContent = '已抽中隐藏款，图片加载失败，可点「查看隐藏款」重试。';
    return false;
  }
}

const batchDialog = $('batchDialog');
let batchBusy = false;
let batchItems = [];
function renderBatch() {
  const pending = batchItems.filter(order => !order.variant);
  const firstAddress = batchItems[0]?.shipping;
  const commonAddress = firstAddress && batchItems.every(order => JSON.stringify(order.shipping) === JSON.stringify(firstAddress));
  const batchShipping = $('batchShipping');
  batchShipping.className = 'shipping-card';
  batchShipping.hidden = !commonAddress;
  if (commonAddress) renderShipping(batchShipping, firstAddress);
  else batchShipping.replaceChildren();
  $('batchHeading').textContent = pending.length ? '本次抽取' : '抽取结果汇总';
  $('batchSummary').textContent = '已抽 ' + (batchItems.length - pending.length) + ' / ' + batchItems.length + ' 件';
  $('batchShare').hidden = !pending.length;
  $('batchConsent').disabled = batchBusy;
  $('drawBatch').hidden = !pending.length;
  $('drawBatch').disabled = batchBusy;
  $('closeBatch').disabled = batchBusy;
  $('batchItems').replaceChildren(...batchItems.map(order => {
    const row = element('li',undefined,order.variant_index === 2 ? 'batch-rare' : '');
    const info = element('div');
    info.append(element('strong',order.title),element('span',order.variant_name || '待抽取'));
    if (!commonAddress && order.shipping) info.append(shippingDetails(order.shipping));
    row.append(info);
    if (!order.variant || order.variant_index === 2) {
      const button = element('button',order.variant ? '查看隐藏款' : '抽这一件','soft-button');
      button.disabled = batchBusy;
      button.setAttribute('aria-label',button.textContent + ' · ' + order.title);
      button.onclick = () => order.variant ? showReveal(order,$('batchMessage')) : drawBatch(order.id);
      row.append(button);
    }
    return row;
  }));
}
function openBatch(items) {
  batchItems = items;
  $('batchConsent').checked = false;
  $('batchMessage').textContent = '';
  renderBatch();
  if (!batchDialog.open) batchDialog.showModal();
  batchDialog.scrollTop = 0;
}
async function drawBatch(order) {
  if (batchBusy || !batchItems.length) return;
  const pendingIds = new Set(batchItems.filter(item => !item.variant).map(item => item.id));
  batchBusy = true;
  $('batchMessage').textContent = '';
  renderBatch();
  try {
    batchItems = await shopApi('draw-batch',{batch:batchItems[0].batch_id,order,share:$('batchConsent').checked});
    renderBatch();
    const rare = batchItems.filter(item => pendingIds.has(item.id) && item.variant_index === 2 && (!order || item.id === order));
    for (const result of rare) {
      if (await showReveal(result,$('batchMessage'))) {
        await new Promise(resolve => revealDialog.addEventListener('close',resolve,{once:true}));
      }
    }
  } catch (error) {
    $('batchMessage').textContent = error.message;
  } finally {
    batchBusy = false;
    renderBatch();
  }
}
$('drawBatch').onclick = () => drawBatch();
$('closeBatch').onclick = () => {if (!batchBusy) batchDialog.close();};
batchDialog.addEventListener('cancel', event => {if (batchBusy) event.preventDefault();});
batchDialog.addEventListener('close', () => {if (mineDialog.open && mineSection === 'orders') loadMine('orders');});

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
  const goCart = element('button', '查看购物车', 'cart-emblem product-cart-link');
  goCart.hidden = true;
  goCart.onclick = () => {productDialog.close();openCart();};
  const reveal = element('button', '查看隐藏款', 'cart-emblem product-cart-link');
  reveal.hidden = true;
  reveal.onclick = () => showReveal(order,status);
  const ticker = element('div', '正在加载抽取记录…', 'draw-ticker');
  const feed = element('section', undefined, 'draw-feed');
  feed.setAttribute('aria-label', '抽取播报');
  feed.append(element('strong','抽取播报'), ticker);
  const share = element('label', undefined, 'draw-share');
  const consent = element('input');
  consent.type = 'checkbox';
  share.append(consent, element('span','匿名加入本商品的抽取播报'));
  const notice = element('p', '当前仅支持测试结算，不会扣款。', 'checkout-note');
  const shipping = element('section', undefined, 'shipping-card');
  actions.append(action, add);
  content.replaceChildren(feed, art, element('p', product.description, 'product-description'), drawPrice(order?.cents ?? product.cents),
    element('h3', '款式预览'), variants, element('p', '每抽获得 1 款，含隐藏款在内各款等概率。', 'draw-rules'),
    notice, shipping, status, share, actions, goCart, reveal);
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
    const awaitingPayment = (checkout || Boolean(order)) && !order?.paid_at;
    if (awaitingPayment) {
      action.replaceChildren('确认测试付款 · ', element('strong', yuan(order?.cents ?? product.cents), 'money-amount'));
    } else {
      action.textContent = !order ? '购买' : !order.variant ? '抽取款式' : '已完成抽取';
    }
    shipping.hidden = !awaitingPayment && !order?.shipping;
    if (awaitingPayment) renderShipping(shipping, savedShipping, render);
    else if (order?.shipping) renderShipping(shipping, order.shipping);
    notice.hidden = (!checkout && !order) || Boolean(order?.paid_at);
    share.hidden = !order?.paid_at || Boolean(order.variant);
    reveal.hidden = order?.variant_index !== 2;
    if (order?.variant) {
      selectVariant(order.variant_index);
      status.textContent = '抽取结果：' + product.variants[order.variant_index].name;
    } else if (order?.paid_at) {
      status.textContent = '测试结算已确认，可以抽取。';
    }
    action.disabled = Boolean(order?.variant || (awaitingPayment && !savedShipping));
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
    if (!order?.paid_at && !savedShipping) return;
    productBusy = true;
    action.disabled = true;
    $('closeProduct').disabled = true;
    try {
      const draw = Boolean(order?.paid_at);
      if (!order) {
        order = await shopApi('create',{product: product.id, requestId:pendingShopRequest(product.id)});
      }
      if (draw) order = await shopApi('draw',{order: order.id, share:consent.checked});
      else {
        order = await shopApi('simulate-payment',{order: order.id, shipping:savedShipping});
        if (directCheckout) localStorage.removeItem(requestKey);
        if (cartItems().some(item => item.id === product.id)) updateCart(product, false);
      }
      render();
      if (draw) {
        startDrawTicker(product,ticker);
        if (order.variant_index === 2) await showReveal(order,status);
      }
    } catch (error) {
      render();
      status.textContent = error.message;
    } finally {
      productBusy = false;
      $('closeProduct').disabled = false;
      action.disabled = Boolean(order?.variant || (!order?.paid_at && !savedShipping));
      if (activeProduct === product && mineDialog.open && mineSection === 'orders') loadMine('orders');
    }
  };
  if (!productDialog.open) productDialog.showModal();
  startDrawTicker(product,ticker);
  productDialog.scrollTop = 0;
}
$('closeProduct').onclick = () => productDialog.close();
productDialog.addEventListener('close', () => {if (!productDialog.open) clearInterval(feedTimer);});
productDialog.addEventListener('cancel', event => {if (productBusy) event.preventDefault();});

let mineSection = 'bookings';
function mineRow(title, description, label, handler) {
  const row = element('article', undefined, 'mine-entry');
  const summary = element('p');
  summary.append(...[].concat(description));
  row.append(element('strong',title), summary);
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
  const heading = $('mineSectionHeading');
  heading.textContent = ({bookings:'我的预约',orders:'我的订单',coupons:'我的优惠券',settings:'设置'})[section] || '';
  heading.hidden = !heading.textContent;
  content.dataset.section = section || '';
  $('mineIdentity').textContent = localStorage.getItem('display-nickname') || identity || '访客';
  let id = localStorage.getItem('shiji-display-id');
  if (!id) {
    id = 'SJ-' + crypto.randomUUID().slice(0,8).toUpperCase();
    localStorage.setItem('shiji-display-id', id);
  }
  $('mineId').textContent = id;
  $('mineSettings').hidden = section !== 'settings';
  mineDialog.querySelectorAll('[data-mine]').forEach(button =>
    button.setAttribute('aria-pressed',String(button.dataset.mine === section)));
  if (!section) return;
  if (section === 'settings') {
    $('displayNickname').value = localStorage.getItem('display-nickname') || '';
    $('mineSettingsStatus').textContent = '';
    return;
  }
  if (section === 'bookings') {
    for (const item of demoBookings()) {
      content.append(mineRow(item.title, item.location + (item.visit_start ? ' · ' + formatEventTime(item.visit_start) : ''), '查看入场凭证', () => {
        if (item.id !== selected) chooseSession(item.id);
        openMember();
      }));
    }
    if (!content.children.length) content.textContent = '当前昵称暂无预约记录。';
    return;
  }
  const code = personalTicket();
  try {
    const checkout = section === 'orders' ? shopApi('orders') : Promise.resolve([]);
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
    const seenBatches = new Set();
    for (const order of demoOrders.value || []) {
      if (order.batch_id) {
        if (seenBatches.has(order.batch_id)) continue;
        seenBatches.add(order.batch_id);
        content.append(mineRow('购物车结算 · ' + order.title, timestamp(order.created), '查看抽取进度和结果', async () => {
          try {
            const items = await shopApi('batch?id=' + encodeURIComponent(order.batch_id));
            if (mineDialog.open && request === mineRequest) openBatch(items);
          } catch (error) {
            if (request === mineRequest) content.append(element('p',error.message));
          }
        }));
        continue;
      }
      const status = order.variant ? '已抽取' : order.paid_at ? '待抽取' : '待付款';
      content.append(mineRow(order.title, [element('strong', yuan(order.cents), 'money-amount'), ' · ' + status],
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
        if (booking && booking.id !== selected) chooseSession(booking.id);
      }
      openMember();
      if (section === 'points') showPointsHistory(true);
    } else loadMine(section);
  };
});
$('mineSettings').onsubmit = event => {
  event.preventDefault();
  const name = $('displayNickname').value.trim();
  localStorage.setItem('display-nickname',name);
  $('mineIdentity').textContent = name || $('user').value.trim() || '访客';
  $('mineSettingsStatus').textContent = '本机昵称已保存';
};
loadCatalog();
