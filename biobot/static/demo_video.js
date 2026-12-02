(() => {
  const link = document.getElementById('demo-video-link');
  const dialog = document.getElementById('demo-video-dialog');
  const video = document.getElementById('demo-video');
  link.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || typeof dialog.showModal !== 'function') return;
    event.preventDefault();
    if (!video.getAttribute('src')) video.src = link.href;
    dialog.showModal();
    video.play()?.catch(() => {}); // Native controls remain available if playback is blocked.
  });
  dialog.addEventListener('close', () => video.pause());
})();
