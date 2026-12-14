const webAccount = (() => {
  try {
    return JSON.parse(sessionStorage.getItem('shiji-account'));
  } catch {
    return null;
  }
})();
if (!webAccount?.token || webAccount.expires <= Date.now()) {
  document.documentElement.hidden = true;
  location.replace('/');
}
async function customerFetch(url,options={}) {
  const headers={...options.headers};
  const publicStatus=/^\/api\/(?:status|sessions)(?:\?|$)/.test(url);
  if (!publicStatus) headers.Authorization='Bearer '+webAccount.token;
  const response=await fetch(url,{...options,headers});
  if (response.status===401) {
    sessionStorage.removeItem('shiji-account');
    location.replace('/');
  }
  return response;
}
const customerKey = key => (webAccount?.user || '')+':'+key;
