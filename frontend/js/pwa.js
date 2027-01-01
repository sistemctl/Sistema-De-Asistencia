/* pwa.js — Abrir sin conexión. No se ofrece instalar la app: se pidió quitar el botón */
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(e => console.log('No se pudo activar el modo sin conexión', e)));
}
// Sin esto, el navegador del celular muestra su propio aviso para instalarla
window.addEventListener('beforeinstallprompt', e => e.preventDefault());
