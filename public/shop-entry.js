if (sessionStorage.getItem('shiji-shop-entry') !== '1') {
  document.documentElement.hidden = true;
  location.replace('/');
}
