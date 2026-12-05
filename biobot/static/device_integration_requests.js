/* Appeals for rejected device classifications. User text is rendered as text only. */
(() => {
  const offer = document.getElementById('device-integration-offer');
  if (!offer) return;
  const form = document.getElementById('device-integration-form');
  const feedback = document.getElementById('device-integration-feedback');
  const model = document.getElementById('device-integration-name');
  const reason = document.getElementById('device-integration-reason');
  const reference = document.getElementById('device-integration-url');
  const history = document.getElementById('device-integration-history');
  const labels = {pending:'Awaiting administrator review',reviewing:'Checking evidence',integrated:'Integrated',declined:'Declined',not_verified:'Further evidence needed',failed:'Check failed; review needed'};
  async function api(method='GET',body) {
    const response = await fetch('/devices/integration-requests',{method,
      headers:{'Content-Type':'application/json','X-CSRF-Token':document.getElementById('device-integration-csrf').value},
      ...(body ? {body:JSON.stringify(body)} : {})});
    const result = await response.json();
    if (!response.ok) throw Error(result.error || 'Could not save your request. Please retry.');
    return result;
  }
  async function refresh() {
    const list = document.getElementById('device-integration-list');
    try {
      const rows = await api();
      list.replaceChildren();
      if (!rows.length) {list.textContent='No integration requests yet.';return;}
      for (const row of rows) {
        const item=document.createElement('p');
        item.textContent=`${row.device_name} — ${labels[row.status] || row.status}${row.review_note ? ': ' + row.review_note : ''}`;
        list.appendChild(item);
      }
    } catch (error) {list.textContent=error.message;}
  }
  window.deviceIntegrationRequests = {
    offer(name) {offer.hidden=false;form.hidden=true;model.value=name.slice(0,200);reason.value='';reference.value='';feedback.textContent='';},
    clear() {offer.hidden=true;form.hidden=true;}
  };
  document.getElementById('device-integration-open').addEventListener('click',()=>{form.hidden=false;model.focus();});
  document.getElementById('device-integration-cancel').addEventListener('click',()=>{form.hidden=true;});
  history.addEventListener('toggle',()=>{if(history.open)refresh();});
  form.addEventListener('submit',async event=>{
    event.preventDefault();
    if (!form.reportValidity()) return;
    const button=form.querySelector('button[type="submit"]');
    button.disabled=true;feedback.textContent='Submitting request…';
    try {
      const result=await api('POST',{device_name:model.value,reason:reason.value,reference_url:reference.value});
      feedback.textContent=result.message;form.hidden=true;history.open=true;await refresh();
    } catch (error) {feedback.textContent=error.message;}
    finally {button.disabled=false;}
  });
})();
