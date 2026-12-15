const copy = document.querySelector('#copy');
if (copy) copy.onclick = async () => {
 const text = document.querySelector('#reply');
 try {await navigator.clipboard.writeText(text.textContent); copy.textContent='Copied ✓';}
 catch {const r=document.createRange(); r.selectNodeContents(text); getSelection().removeAllRanges();getSelection().addRange(r);copy.textContent='Selected';}
};
document.querySelectorAll('form.review').forEach(form => form.addEventListener('submit', () => {
 form.setAttribute('aria-busy','true');
}));
