window.addEventListener('DOMContentLoaded',()=>{
 const api=window.arguments[0];
 document.getElementById('license').textContent=api.license;
 document.getElementById('notices').textContent=api.notices;
 for(const link of document.querySelectorAll('a[href]'))link.addEventListener('click',event=>{event.preventDefault();api.openURL(link.href);});
});
