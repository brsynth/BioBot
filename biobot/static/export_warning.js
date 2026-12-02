/* Export limitations remain attached to their artifact after acknowledgement. */
window.ExportWarning = class ExportWarning {
  constructor() {
    this.dialog = document.getElementById('export-warning-dialog');
    this.message = document.getElementById('export-warning-message');
    this.title = document.getElementById('export-warning-title');
    this.icon = document.getElementById('export-warning-icon');
    this.button = document.getElementById('export-warning-button');
    this.tooltip = document.getElementById('export-warning-tooltip');
    this.acknowledged = new Map();
    document.getElementById('export-warning-close').addEventListener('click',() => this.close());
    this.button.addEventListener('click',() => this.open());
    this.dialog.addEventListener('cancel',event => event.preventDefault());
  }
  set(job, chatId) {
    const text = typeof job?.warning === 'string' ? job.warning.trim() : '';
    if (!text) {
      this.current = null;
      this.icon.hidden = true;
      if (this.dialog.open) this.dialog.close();
      return;
    }
    const key = `biobot-export-warning:${document.body.dataset.userId}:${chatId}:${job.warning_key || job.download_url || ''}`;
    this.current = {key,text};
    this.message.textContent = text;
    this.title.textContent = job.title || 'Export warning';
    this.tooltip.textContent = text;
    this.button.title = text;
    let acknowledged = this.acknowledged.get(key) === text;
    try {acknowledged ||= localStorage.getItem(key) === text;} catch (_) {}
    this.icon.hidden = !acknowledged;
    if (!acknowledged) this.open();
  }
  open() {
    if (this.current && !this.dialog.open) this.dialog.showModal();
  }
  close() {
    if (!this.current) return;
    const {key,text} = this.current;
    this.acknowledged.set(key,text);
    try {localStorage.setItem(key,text);} catch (_) {}
    this.dialog.close();
    this.icon.hidden = false;
  }
};
