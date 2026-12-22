'use strict';
const chatForm = document.getElementById('chat-form');
if (chatForm) {
  const log = document.getElementById('chat-log');
  const box = chatForm.elements.message;
  const button = chatForm.querySelector('button');
  const bubble = (role, text) => {
    document.getElementById('chat-empty')?.remove();
    const item = document.createElement('div');
    item.className = 'bubble ' + role;
    item.textContent = text;
    log.append(item);
    item.scrollIntoView({block:'end', behavior:'smooth'});
    return item;
  };
  async function send(text) {
    if (!text.trim() || button.disabled) return;
    bubble('user', text);
    box.value = '';
    button.disabled = true;
    const waiting = bubble('assistant waiting', 'Ton coach réfléchit… (cela peut prendre jusqu’à une minute)');
    try {
      const body = new URLSearchParams({csrf: chatForm.elements.csrf.value, message: text});
      const data = await (await fetch('/coach/message', {method:'POST', body})).json();
      waiting.remove();
      if (data.reply) bubble('assistant', data.reply);
      else bubble('error', data.error + (data.advice ? '\n\nConseil du programme : ' + data.advice : ''));
    } catch {
      waiting.remove();
      bubble('error', 'Le coach ne répond pas. Recharge la page et réessaie.');
    } finally {
      button.disabled = false;
      box.focus();
    }
  }
  chatForm.onsubmit = event => { event.preventDefault(); send(box.value); };
  box.addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); send(box.value); } });
  document.querySelectorAll('.suggestion').forEach(item => item.onclick = () => send(item.textContent));
  log.lastElementChild?.scrollIntoView({block:'end'});
}
const sideTime = document.getElementById('side-time');
if (sideTime) {
  const tick = () => { sideTime.textContent = new Date().toLocaleTimeString('fr-FR', {hour:'2-digit', minute:'2-digit'}); };
  tick();
  setInterval(tick, 15000);
}
const copyInvite = document.getElementById('copy-invite');
if (copyInvite) {
  copyInvite.onclick = async () => {
    const field = document.getElementById('invite-url');
    try { await navigator.clipboard.writeText(field.value); }
    catch { field.select(); document.execCommand('copy'); }
    copyInvite.textContent = 'Lien copié ✓';
    setTimeout(() => { copyInvite.textContent = 'Copier le lien'; }, 2500);
  };
}
