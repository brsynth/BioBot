/* Administrator maintenance. All displayed server values use textContent/value. */
(() => {
  const modal = document.getElementById('admin-modal');
  if (!modal) return;
  const feedback = document.getElementById('admin-feedback');
  const token = document.getElementById('admin-csrf-token').value;
  let deviceRows = [];
  const deviceForms = new Map(), deviceEditVisible = new Set(), deviceCards = new Map();
  const deckPanel = document.getElementById('admin-device-deck');
  function message(text, error = false) {
    feedback.textContent = text;
    feedback.classList.toggle('is-error', error);
  }
  async function api(url, method = 'GET', body) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(url, {method, signal:controller.signal,
        headers: {'Content-Type':'application/json', 'X-CSRF-Token':token},
        ...(body === undefined ? {} : {body:JSON.stringify(body)})});
      let result;
      try {result = await response.json();} catch (_) {throw Error("The server could not complete this change. Please retry.");}
      if (!response.ok) throw Error(result.error || 'Could not save this change.');
      return result;
    } catch (error) {
      if (error.name === 'AbortError') throw Error('Administration request timed out. Please retry.');
      throw error;
    } finally {clearTimeout(timer);}
  }

  function node(tag, text, className) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  }
  function button(text, action, disableWhileRunning = true) {
    const el = node('button', text, 'btn');
    let pending = false;
    el.type = 'button';
    el.addEventListener('click', async () => {
      if (pending) return;
      pending = true;
      if (disableWhileRunning) el.disabled = true;
      try {await action();} catch (error) {message(error.message, true);}
      finally {pending = false; if (disableWhileRunning) el.disabled = false;}
    });
    return el;
  }
  function field(parent, label, value = '', type = 'text') {
    const wrapper = node('label', label, 'admin-field');
    const input = node(type === 'textarea' ? 'textarea' : 'input');
    if (type !== 'textarea') input.type = type;
    input.value = value ?? '';
    wrapper.appendChild(input); parent.appendChild(wrapper);
    return input;
  }
  function actions(form, save, cancel) {
    const bar = node('div', undefined, 'admin-actions');
    const submit = button('Save changes', save);
    bar.append(submit, button('Cancel', cancel)); form.appendChild(bar);
  }
  function card(title, subtitle) {
    const el = node('article', undefined, 'admin-card');
    el.append(node('h4', title), node('p', subtitle, 'admin-card-summary'));
    return el;
  }
  const tabs = ['users', 'devices', 'models', 'survey'];
  function selectTab(name) {
    for (const tab of tabs) {
      const active = tab === name;
      const button = document.getElementById(`admin-tab-${tab}`);
      button.setAttribute('aria-selected', String(active)); button.tabIndex = active ? 0 : -1;
      document.getElementById(`admin-panel-${tab}`).hidden = !active;
    }
    scheduleDeviceRefresh();
    if (name === 'models' && !modelsLoaded) {modelsLoaded = true; loadPanel('models', refreshModels);}  // loaded on first visit
    if (name === 'survey') loadPanel('survey', refreshSurvey);
  }
  let deviceRefreshTimer;
  function scheduleDeviceRefresh() {
    clearTimeout(deviceRefreshTimer);
    if (document.getElementById('admin-panel-devices').hidden) return;
    deviceRefreshTimer = setTimeout(async () => {
      try {
        if (!document.hidden) await refreshDevices({quiet:true});
      } catch (_) { /* Keep the current list and retry after temporary connection failures. */ }
      finally {scheduleDeviceRefresh();}
    }, 3000);
  }
  let modelsLoaded = false;
  for (const [index, name] of tabs.entries()) {
    const tab = document.getElementById(`admin-tab-${name}`);
    tab.addEventListener('click', () => selectTab(name));
    tab.addEventListener('keydown', event => {
      if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) {
        event.preventDefault();
        const target = event.key === 'Home' ? tabs[0] : event.key === 'End' ? tabs.at(-1) : tabs[(index + (['ArrowLeft','ArrowUp'].includes(event.key) ? tabs.length - 1 : 1)) % tabs.length];
        selectTab(target); document.getElementById(`admin-tab-${target}`).focus();
      }
    });
  }
  let surveyData = null;
  function renderSurvey() {
    const box = document.getElementById('admin-survey');
    const query = document.getElementById('admin-survey-search').value.trim().toLocaleLowerCase();
    const users = surveyData.users.filter(user => [user.first_name, user.last_name, user.email]
      .filter(Boolean).join(' ').toLocaleLowerCase().includes(query));
    const questions = new Map(surveyData.questions.map(question => [question.id, question]));
    box.replaceChildren();
    if (!users.length) {box.appendChild(node('p', 'No matching users.', 'admin-help')); return;}
    const table = node('table', undefined, 'admin-survey-table');
    table.appendChild(node('caption', 'Survey results per user'));
    const head = node('thead'), headings = node('tr');
    for (const label of ['User', 'Survey submitted', 'First script generated', 'First protocol downloaded', 'First protocol saved']) {
      const cell = node('th', label); cell.scope = 'col'; headings.appendChild(cell);
    }
    head.appendChild(headings); table.appendChild(head);
    const body = node('tbody');
    for (const user of users) {
      const row = node('tr'), who = node('th'); who.scope = 'row';
      who.append(node('p', [user.first_name, user.last_name].filter(Boolean).join(' ') || user.email || `User ${user.id}`),
                 node('p', user.email || 'No email', 'admin-help'));
      const answerList = entries => {
        const list = node('dl');
        for (const [key, value] of entries) {
          if (['protocol_upload', 'uploaded_run'].includes(key) || !value || !String(value).trim()) continue;
          const question = questions.get(key);
          list.append(node('dt', question ? `${question.page} · ${question.text}` : key),
            node('dd', key === 'protocol_run' ? (String(value).startsWith('upload:') ? 'Participant-uploaded script' : 'Own generated script selected') : value));
        }
        return list;
      };
      const stamp = value => new Date(value).toLocaleString();
      const current = (user.tasks || []).find(task => task.active && !task.submitted_at);
      if (current) {
        const detail = node('details');
        const saved = user.answers.filter(answer => answer.answer.trim());
        detail.append(node('summary', 'Current task (in progress)'), node('p', current.text),
          node('p', `Task ${current.id} · Assigned ${stamp(current.assigned_at)} · Not submitted yet`, 'admin-help'));
        if (saved.length) detail.appendChild(answerList(saved.map(answer => [answer.question_id, answer.answer])));
        else detail.appendChild(node('p', 'No answers saved yet.', 'admin-help'));
        who.appendChild(detail);
      }
      const submissions = user.submissions || [];
      if (submissions.length) {
        const all = node('details', undefined, 'admin-survey-history');
        all.appendChild(node('summary', `Filled surveys (${submissions.length})`));
        for (const entry of submissions) {
          const detail = node('details');
          const label = entry.version > 1 ? `Edited answers (version ${entry.version})` : 'First submission';
          detail.append(node('summary', `${stamp(entry.submitted_at)} · ${label}`),
            node('p', entry.task_text, 'admin-survey-task'),
            node('p', `Task ${entry.task_id}${entry.device ? ` · ${entry.device}` : ''}${entry.task_active ? ' · Current task' : ' · Previous task'}`, 'admin-help'),
            answerList(Object.entries(entry.answers || {})));
          if (entry.has_script) {
            const script = node('div'); script.hidden = true;
            let loaded = false;
            const toggle = button('View linked script', async () => {
              if (!loaded) {
                const run = await api(`/admin/survey/${user.id}/run?submission=${encodeURIComponent(entry.id)}`);
                const definition = node('details');
                definition.append(node('summary', 'Protocol definition'), node('pre', run.protocol, 'admin-survey-code'));
                script.append(node('p', run.generated_at ? `Generated ${stamp(run.generated_at)}` : 'Participant-uploaded script · generation date unverified', 'admin-help'),
                  node('pre', run.code, 'admin-survey-code'));
                if (run.protocol) script.appendChild(definition);
                loaded = true;
              }
              script.hidden = !script.hidden;
              toggle.textContent = script.hidden ? 'View linked script' : 'Hide linked script';
            });
            detail.append(toggle, script);
          } else detail.appendChild(node('p', 'Unsuccessful attempt reported; no generated script linked.', 'admin-help'));
          all.appendChild(detail);
        }
        who.appendChild(all);
      } else if (!current) who.appendChild(node('p', 'No survey answers', 'admin-help'));
      row.appendChild(who);
      for (const field of ['survey_submitted_at', 'first_protocol_generated_at', 'first_protocol_downloaded_at', 'first_protocol_saved_at']) {
        const cell = node('td');
        if (user[field]) {
          const time = node('time', new Date(user[field]).toLocaleString(undefined, {year:'numeric', month:'short', day:'2-digit',
            hour:'2-digit', minute:'2-digit', second:'2-digit', timeZoneName:'short'}));
          time.dateTime = user[field]; time.title = user[field]; cell.appendChild(time);
        } else cell.appendChild(node('span', 'Not recorded', 'admin-help'));
        row.appendChild(cell);
      }
      body.appendChild(row);
    }
    table.appendChild(body); box.appendChild(table);
  }
  async function refreshSurvey() {
    const data = await api('/admin/survey');
    surveyData = data;
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const started = new Date(surveyData.tracking_started_at).toLocaleString();
    document.getElementById('admin-survey-note').textContent = `Times shown in ${zone}. Generation means Generate code completed successfully. Tracking started ${started}; historical generation and save times use the earliest retained records. Earlier survey submissions and downloads were not recorded. Blank events are shown as “Not recorded”.`;
    renderSurvey();
  }
  document.getElementById('admin-survey-search')?.addEventListener('input', () => {if (surveyData) renderSurvey();});
  document.getElementById('admin-refresh-survey')?.addEventListener('click', async event => {
    event.currentTarget.disabled = true;
    try {await loadPanel('survey', refreshSurvey);} finally {event.currentTarget.disabled = false;}
  });
  function renderDefaultQuota(settings) {
    const box = document.getElementById('admin-default-quota');
    box.replaceChildren(node('h2', 'Default daily quota'));
    box.appendChild(node('p', 'Applies to new users and existing users without a custom quota. Changes take effect immediately for their next API request.', 'admin-help'));
    const form = node('div', undefined, 'admin-editor');
    const amount = field(form, 'Daily allowance per user (USD)', String(settings.daily_api_limit ?? ''), 'number');
    amount.id = 'admin-default-quota-amount';
    amount.min = '0'; amount.max = '1000000'; amount.step = 'any';
    const unlimitedLabel = node('label', 'Unlimited', 'admin-toggle');
    const unlimited = node('input'); unlimited.type = 'checkbox'; unlimited.checked = settings.daily_api_limit === null;
    unlimited.id = 'admin-default-quota-unlimited';
    amount.disabled = unlimited.checked;
    unlimitedLabel.appendChild(unlimited);
    unlimited.addEventListener('change', () => {amount.disabled = unlimited.checked;});
    const allLabel = node('label', 'Apply to all existing users, including manually set quotas', 'admin-toggle');
    const all = node('input'); all.type = 'checkbox'; all.checked = false; all.id = 'admin-default-quota-all';
    allLabel.appendChild(all);
    form.append(unlimitedLabel, allLabel, node('p', 'Applying to all replaces custom quotas with this default. Today’s usage and extra recharges are kept.', 'admin-help'));
    form.appendChild(button('Save default quota', async () => {
      if (!unlimited.checked && (!amount.reportValidity() || !amount.value.trim() || !Number.isFinite(Number(amount.value)) || Number(amount.value) < 0)) {
        throw Error('Enter 0 or a positive USD amount, or select Unlimited.');
      }
      await api('/admin/users/default-quota', 'PATCH', {daily_api_limit:unlimited.checked ? null : Number(amount.value), apply_to_all:all.checked});
      message(all.checked ? 'Default quota saved and applied to all users.' : 'Default quota saved. Custom user quotas are retained.');
      await refreshUsers();
    }));
    box.appendChild(form);
  }
  async function refreshUsers() {
    const box = document.getElementById('admin-users');
    const [users, quota] = await Promise.all([api('/admin/users'), api('/admin/users/default-quota')]);
    renderDefaultQuota(quota);
    const count = document.getElementById('admin-count-users');
    if (count) count.textContent = String(users.length);
    box.replaceChildren();
    for (const user of users) {
      const row = card(`${user.first_name || ''} ${user.last_name || ''}`.trim() || user.email, user.email || 'No email');
      const tags = node('p', user.server_owner ? 'Server owner' : user.admin_status === 'approved' ? 'Administrator' : 'User', 'admin-tags');
      row.appendChild(tags);
      const allowance = user.daily_api_limit === undefined ? 0.5 : user.daily_api_limit;
      const credit = Number(user.daily_api_credit || 0);
      const remaining = allowance === null ? '' : ` · $${Math.max(0,Number(allowance)+credit-Number(user.daily_api_spent || 0)).toFixed(2)} remaining today`;
      row.appendChild(node('p', `Shared API allowance: ${allowance === null ? 'Unlimited' : `$${Number(allowance).toFixed(2)} / day`}${user.uses_default_quota ? ' (default)' : ''} · $${Number(user.daily_api_spent || 0).toFixed(4)} used or reserved today${credit ? ` · +$${credit.toFixed(2)} recharged today` : ''}${remaining}`, 'admin-help'));
      if (allowance !== null) row.appendChild(button('Recharge quota', () => {
        const form = node('div',undefined,'admin-editor');
        const amount = field(form,'Extra allowance for today (USD)','0.50','number');
        amount.min='0.000001';amount.max='1000000';amount.step='any';
        form.appendChild(node('p','Expires at 00:00 UTC. The normal daily limit and usage history stay unchanged.','admin-help'));
        actions(form,async()=>{
          if (!amount.reportValidity() || !amount.value.trim() || !Number.isFinite(Number(amount.value)) || Number(amount.value)<=0) throw Error('Enter a recharge amount greater than 0 USD.');
          const result=await api(`/admin/users/${user.id}/recharge`,'POST',{amount:Number(amount.value)});
          message(result.message);await refreshUsers();
        },()=>form.remove());
        row.appendChild(form);
      }));
      row.appendChild(button('Edit user', () => {
            const form = node('div', undefined, 'admin-editor');
        const inputs = {};
        for (const [key, label] of [['first_name','First name'],['last_name','Last name'],['email','Email'],['role','Role / job title'],['country','Country']]) {
          inputs[key] = field(form, label, user[key], key === 'email' ? 'email' : 'text');
        }
        const wrapper = node('label', 'Administrator access', 'admin-field');
        const access = node('select');
        for (const [value, label] of [['','User'],['requested','Requested'],['approved','Administrator']]) {
          const option = node('option', label); option.value = value; access.appendChild(option);
        }
        access.value = user.admin_status || ''; access.disabled = user.server_owner || String(user.id) === document.body.dataset.userId;
        wrapper.appendChild(access); form.appendChild(wrapper);
        const allowanceInput = field(form, 'Daily protocol allowance (USD; 0 disables the allowance)', allowance === null ? '0.50' : allowance, 'number');
        allowanceInput.min = '0'; allowanceInput.max = '1000000'; allowanceInput.step = 'any';
        allowanceInput.disabled = allowance === null;
        const unlimitedLabel = node('label', 'Unlimited', 'admin-field');
        const unlimited = node('input'); unlimited.type = 'checkbox'; unlimited.checked = allowance === null;
        unlimited.setAttribute('aria-label', 'Unlimited daily allowance');
        unlimitedLabel.appendChild(unlimited); form.appendChild(unlimitedLabel);
        unlimited.addEventListener('change', () => {allowanceInput.disabled = unlimited.checked;});
        form.appendChild(node('p', 'This user’s own daily allowance; resets at 00:00 UTC. Personal API keys are excluded.', 'admin-help'));
        actions(form, async () => {
          if (!inputs.email.reportValidity()) return;
          if (!unlimited.checked && (!allowanceInput.value.trim() || !Number.isFinite(Number(allowanceInput.value)) || Number(allowanceInput.value) < 0)) {
            throw Error('Enter 0 or a positive USD amount, or select Unlimited.');
          }
          const data = Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, input.value]));
          const nextAllowance = unlimited.checked ? null : Number(allowanceInput.value);
          if (!user.uses_default_quota || nextAllowance !== allowance) data.daily_api_limit = nextAllowance;
          if (!access.disabled) data.admin_status = access.value || null;
          await api(`/admin/users/${user.id}`, 'PATCH', data);
          message('User changes saved.'); await refreshUsers();
        }, () => form.remove());
        row.appendChild(form);
      }));
      row.appendChild(button('Reset password', () => {
            const form = node('div', undefined, 'admin-editor');
        form.appendChild(node('p', 'This signs the user out everywhere and clears their saved API key. Chats and protocols are retained.'));
        const password = field(form, 'New password (at least 12 characters)', '', 'password');
        password.minLength = 12; password.maxLength = 200; password.required = true; password.autocomplete = 'new-password';
        const repeat = field(form, 'Repeat new password', '', 'password'); repeat.autocomplete = 'new-password';
        actions(form, async () => {
          if (!password.reportValidity()) return;
          if (password.value !== repeat.value) throw Error('The passwords do not match.');
          if (!confirm(`Reset the password for ${user.email}, sign out their sessions and clear their saved API key?`)) return;
          const result = await api(`/admin/users/${user.id}/reset`, 'POST', {password:password.value});
          password.value = ''; repeat.value = ''; form.remove();
          if (result.sign_in_required) {window.location.assign('/login'); return;}
          message('Password reset. The user must sign in again and re-enter their API key.');
        }, () => form.remove());
        row.appendChild(form);
      }));
      box.appendChild(row);
    }
  }
  function constraintEditor(parent, constraints) {
    const list = node('div', undefined, 'admin-constraints');
    parent.appendChild(node('h4', 'Constraints'));
    parent.appendChild(node('p', 'Keep the units and scope explicit. Numeric limits inform protocol generation; validation formulas are checked by the simulator.', 'admin-help'));
    const entries = [];
    function add(rule = {}) {
      const row = node('div', undefined, 'admin-constraint');
      const description = field(row, 'Constraint / scope', rule.description || rule.name);
      const unit = field(row, 'Unit', rule.unit);
      const increment = field(row, 'Multiple of (optional)', rule.multiple_of, 'number'); increment.step = 'any'; increment.min = '0';
      const minimum = field(row, 'Minimum (optional)', rule.minimum, 'number'); minimum.step = 'any';
      const maximum = field(row, 'Maximum (optional)', rule.maximum, 'number'); maximum.step = 'any';
      const source = field(row, 'Source or correction note', rule.source);
      const advanced = node('details'); advanced.appendChild(node('summary', 'Validation formula (optional)'));
      const scope = field(advanced, 'Applies to', rule.applies_to);
      const expression = field(advanced, 'Formula', rule.rule);
      row.appendChild(advanced);
      const entry = {row, value:() => ({...rule, description:description.value, unit:unit.value,
        source:source.value || 'Administrator correction',
        ...(increment.value ? {multiple_of:Number(increment.value)} : {multiple_of:undefined}),
        ...(minimum.value ? {minimum:Number(minimum.value)} : {minimum:undefined}),
        ...(maximum.value ? {maximum:Number(maximum.value)} : {maximum:undefined}),
        ...(scope.value ? {applies_to:scope.value} : {applies_to:undefined}),
        ...(expression.value ? {rule:expression.value} : {rule:undefined})})};
      entries.push(entry);
      row.appendChild(button('Remove constraint', () => {row.remove(); entries.splice(entries.indexOf(entry),1);}));
      list.appendChild(row);
    }
    for (const rule of constraints || []) add(rule);
    parent.append(list, button('Add constraint', () => add()));
    return () => entries.map(entry => entry.value());
  }
  function syncEditorToggles() {
    for (const [key, card] of deviceCards) {
      card.edit.setAttribute('aria-pressed', String(deviceEditVisible.has(key)));
      const deckOpen = window.adminDeckEditor?.isOpen?.(key) || false;
      card.deck.setAttribute('aria-pressed', String(deckOpen));
      const form = deviceForms.get(key);
      if (form) {
        form.hidden = !deviceEditVisible.has(key);
        if (form.parentElement !== card.row) card.row.appendChild(form);
      }
      if (deckOpen && deckPanel && deckPanel.parentElement !== card.row) card.row.appendChild(deckPanel);
    }
  }
  function dismissDeviceForm(key) {
    deviceForms.get(key)?.remove(); deviceForms.delete(key); deviceEditVisible.delete(key); syncEditorToggles();
  }
  async function editDevice(device) {
    if (deviceForms.has(device.key)) {
      if (deviceEditVisible.has(device.key)) deviceEditVisible.delete(device.key); else deviceEditVisible.add(device.key);
      syncEditorToggles(); return;
    }
    const detail = await api(`/admin/devices/${encodeURIComponent(device.key)}`);
    const form = node('div', undefined, 'admin-editor');
    form.id = `admin-device-form-${encodeURIComponent(device.key)}`;
    const profile = detail.profile || {};
    const features = field(form, 'Features (one per line)', (profile.features || []).join('\n'), 'textarea');
    const format = field(form, 'Instruction format / language', profile.output_type);
    const identifier = field(form, 'Format identifier', profile.output_format || 'text');
    const extension = field(form, 'File extension', profile.file_extension || '.txt');
    const programming = field(form, 'Programming interface', profile.programming_interface || '', 'textarea');
    const constraints = constraintEditor(form, profile.constraints || []);
    const sources = node('details'); sources.appendChild(node('summary', 'Reference sources'));
    for (const source of profile.sources || profile.programming_sources || []) sources.appendChild(node('p', `${source.claim || ''} ${source.url || ''}`));
    form.appendChild(sources);
    actions(form, async () => {
      const body = {profile: {features:features.value.split('\n').map(value=>value.trim()).filter(Boolean),
        output_type:format.value, output_format:identifier.value, file_extension:extension.value,
        programming_interface:programming.value, constraints:constraints()}};
      await api(`/admin/devices/${encodeURIComponent(device.key)}`, 'PATCH', body);
      dismissDeviceForm(device.key);
      message('Device changes saved.'); await refreshDevices();
    }, () => dismissDeviceForm(device.key));
    deviceForms.set(device.key, form); deviceEditVisible.add(device.key); syncEditorToggles();
  }
  const searchQuery = () => document.getElementById('admin-device-search').value.trim().toLowerCase();
  function matchesDevice(device, query) {
    return [device.device_name, device.status, device.output_type, device.output_format,
      ...(device.features || []),
      ...(device.constraints || []).map(rule => rule.description || rule.name || '')]
      .some(value => String(value || '').toLowerCase().includes(query));
  }
  function highlight(element, value, query) {
    const text = String(value || '');
    element.replaceChildren();
    if (!query) {element.textContent = text; return;}
    const lower = text.toLowerCase();
    let start = 0, index;
    while ((index = lower.indexOf(query, start)) !== -1) {
      element.append(node('span', text.slice(start, index)), node('mark', text.slice(index, index + query.length)));
      start = index + query.length;
    }
    element.appendChild(node('span', text.slice(start)));
  }
  function renderDeviceCards() {
    const box = document.getElementById('admin-devices');
    const query = searchQuery();
    const visible = deviceRows.filter(device => matchesDevice(device, query));
    document.getElementById('admin-device-results').textContent = `${visible.length} of ${deviceRows.length} devices${query ? ' match your search' : ''}`;
    // Keep the live editor and its draft attached while result cards are rebuilt.
    if (deckPanel && box.contains?.(deckPanel)) box.parentElement.appendChild(deckPanel);
    box.replaceChildren(); deviceCards.clear();
    for (const device of visible) {
      const status = `${device.status==='documentation_unavailable' ? 'documentation unavailable' : device.status}${device.scope_pending ? ' · scope check pending' : ''}`;
      const row = card(device.device_name, `${status} · ${device.output_type || device.output_format || 'Instruction format pending'}`);
      row.classList.toggle('is-search-match', !!query);
      highlight(row.children[0], device.device_name, query);
      highlight(row.children[1], `${status} · ${device.output_type || device.output_format || 'Instruction format pending'}`, query);
      const features = node('p', undefined, 'admin-tags'); highlight(features, (device.features || []).join(' · ') || 'Features not yet documented', query);
      row.appendChild(features);
      for (const constraint of device.constraints || []) {
        const description = node('p', undefined, 'admin-limit'); highlight(description, constraint.description || constraint.name || '', query); row.appendChild(description);
      }
      if (device.error) row.appendChild(node('p', device.error, 'is-error'));
      const busy = ['queued','building'].includes(device.status);
      const edit = button('Edit device', () => editDevice(device)); edit.disabled = busy || !device.device_id;
      edit.setAttribute('aria-controls', `admin-device-form-${encodeURIComponent(device.key)}`);
      const reset = button('Reset from sources', async () => {
        if (!confirm(`Rediscover ${device.device_name}? This replaces administrator edits and rebuilds its shared default workspace. Personal layout copies and saved protocols are retained.`)) return;
        const result = await api(`/admin/devices/${encodeURIComponent(device.key)}/reset`, 'POST', {});
        message(result.message); await refreshDevices();
      }); reset.disabled = busy;
      const deck = button('Edit deck', async () => {
        if (!window.adminDeckEditor?.toggle) throw Error('The deck editor could not load. Reload the administration page and try again.');
        const accepted = await window.adminDeckEditor.toggle(device.key);
        if (accepted === false) return;
        syncEditorToggles();
      }, false);
      deck.setAttribute('aria-controls', 'admin-device-deck');
      deck.disabled = busy || !device.device_id;
      row.append(edit, deck, reset); box.appendChild(row); deviceCards.set(device.key,{row,edit,deck});
    }
    syncEditorToggles();
    if (!box.children.length) box.appendChild(node('p', 'No matching devices. Discovered devices will appear here.'));
  }
  function renderDevices() {renderDeviceCards();}
  let integrationRequestsSnapshot = null;
  const integrationRequestDrafts = new Map();
  async function refreshIntegrationRequests() {
    const box=document.getElementById('admin-integration-requests');
    if (!box) return;
    try {
      const requests=await api('/admin/devices/integration-requests');
      const snapshot=JSON.stringify(requests);
      if (snapshot===integrationRequestsSnapshot) return;
      integrationRequestsSnapshot=snapshot;
      box.replaceChildren();
      if (!requests.length) {box.textContent='No integration requests.';return;}
      const labels={pending:'Awaiting review',reviewing:'Checking evidence',integrated:'Integrated',declined:'Declined',not_verified:'Further evidence needed',documentation_unavailable:'Documentation unavailable',failed:'Check failed'};
      for (const request of requests) {
        const row=card(request.device_name,`${labels[request.status] || request.status} · ${request.email || 'User'}`);
        row.appendChild(node('p',request.reason));
        if (request.reference_url) {
          const link=node('a','Submitted documentation');
          link.href=request.reference_url;link.target='_blank';link.rel='noopener noreferrer';row.appendChild(link);
        }
        if (request.review_note) row.appendChild(node('p',request.review_note,'admin-help'));
        if (!['reviewing','integrated'].includes(request.status)) {
          const note=field(row,'Review note',integrationRequestDrafts.get(request.id) || '', 'textarea');
          note.maxLength=2000;
          note.addEventListener('input',()=>integrationRequestDrafts.set(request.id,note.value));
          const act=async action=>{
            const result=await api(`/admin/devices/integration-requests/${request.id}`,'POST',{action,note:note.value});
            integrationRequestDrafts.delete(request.id);
            message(result.message);await refreshIntegrationRequests();await refreshDevices();
          };
          row.append(button('Recheck and integrate',()=>act('recheck')),button('Decline',()=>act('decline')));
        }
        box.appendChild(row);
      }
    } catch (error) {integrationRequestsSnapshot=null;box.textContent=error.message;}
  }
  async function refreshDevices({quiet = false} = {}) {
    const [rows, state] = await Promise.all([api('/admin/devices'), api('/devices/catalog')]);
    renderCatalogProgress(state);
    await refreshIntegrationRequests();
    if (quiet && JSON.stringify(rows) === JSON.stringify(deviceRows)) return;
    deviceRows = rows;
    const count = document.getElementById('admin-count-devices');
    if (count) count.textContent = String(deviceRows.length);
    renderDevices();
  }
  document.getElementById('admin-refresh-users')?.addEventListener('click', () => loadPanel('users', refreshUsers));
  document.getElementById('admin-device-search').addEventListener('input', renderDevices);
  document.getElementById('admin-device-search-reset').addEventListener('click', () => {
    document.getElementById('admin-device-search').value = ''; renderDevices();
  });
  document.getElementById('admin-refresh-devices').addEventListener('click', () => refreshDevices().catch(error=>message(error.message,true)));
  const resetButtons = ['admin-reset-db'].map(id => document.getElementById(id)).filter(Boolean);
  const updateButtons = ['admin-update-db'].map(id => document.getElementById(id)).filter(Boolean);
  const sanitizeButton = document.getElementById('admin-sanitize-db');
  function disableCatalogActions(disabled) {for (const button of [...resetButtons, ...updateButtons, sanitizeButton].filter(Boolean)) button.disabled = disabled;}
  async function refreshCatalogViews() {await refreshDevices();}
  let rebuildTimer;
  function renderCatalogProgress(state) {
      const counts = state.counts || {};
      document.getElementById('admin-catalog-progress').textContent = `Device database ${state.status}: ${counts.ready || 0} ready · ${(counts.discovered || 0) + (counts.documentation_unavailable || 0)} identified, awaiting documentation · ${state.updating || 0} checking online · ${(counts.queued || 0) + (counts.building || 0)} being prepared · ${(counts.failed || 0) + (state.update_errors || 0)} need retry.`;
      const history = state.history || {};
      const discovery = history['liquid-handler-discovery'] || {};
      const update = history['liquid-handler-catalog'] || {};
      const date = value => value ? new Date(value).toLocaleString() : 'never recorded';
      document.getElementById('admin-catalog-progress').textContent += ` Last discovery attempt: ${date(discovery.attempted_at)}. Last discovery completed: ${date(discovery.completed_at)}. Last profile update attempt: ${date(update.attempted_at)}.`;
  }
  async function followDatabaseRebuild() {
    try {
      const state = await api('/devices/catalog');
      renderCatalogProgress(state);
      if (['complete', 'failed'].includes(state.status)) {disableCatalogActions(false); return;}
      rebuildTimer = setTimeout(async () => {
        try {await refreshCatalogViews(); await followDatabaseRebuild();}
        catch (error) {disableCatalogActions(false); message(error.message, true);}
      }, 3000);
    } catch (error) {disableCatalogActions(false); message(error.message, true);}
  }
  sanitizeButton?.addEventListener('click', async () => {
    if (!confirm('Sanitize the device catalog? This deletes incomplete automatic entries outside the discovery shortlist, confirmed non-robot entries and incomplete unrequested unverified entries, including their aliases, shared decks, hardware catalogs and cached profiles. Ready robots, explicit user requests, and devices protected by pending or permitted integration requests are retained. Saved protocols, chats and personal decks are preserved.')) return;
    disableCatalogActions(true);
    try {
      const result = await api('/admin/devices/sanitize', 'POST', {});
      window.adminDeckEditor?.close?.({discard:true});
      deviceForms.clear(); deviceEditVisible.clear();
      message(result.message); await refreshCatalogViews();
    } catch (error) {message(error.message, true);}
    finally {disableCatalogActions(false);}
  });
  for (const resetButton of resetButtons) resetButton.addEventListener('click', async () => {
    if (!confirm('RESET DB removes every device from the shared catalog, including aliases, profiles, hardware catalogs and default decks, then starts discovery again from scratch. Users, chats, saved protocols and personal decks are preserved. Protocols retain private layout snapshots. Reset the device catalog?')) return;
    disableCatalogActions(true);
    clearTimeout(rebuildTimer);
    try {
      const result = await api('/admin/devices/reset', 'POST', {confirm:'RESET DB'});
      window.adminDeckEditor?.close?.({discard:true});
      deviceForms.clear(); deviceEditVisible.clear();
      document.getElementById('admin-device-search').value = '';
      message(result.message); await refreshCatalogViews(); await followDatabaseRebuild();
    } catch (error) {disableCatalogActions(false); message(error.message, true);}
  });
  for (const updateButton of updateButtons) updateButton.addEventListener('click', async () => {
    disableCatalogActions(true); clearTimeout(rebuildTimer);
    try {
      const result = await api('/admin/devices/update', 'POST', {});
      message(result.message); await refreshCatalogViews(); await followDatabaseRebuild();
    } catch (error) {disableCatalogActions(false); message(error.message, true);}
  });
  async function loadPanel(kind, loader) {
    const box = document.getElementById(`admin-${kind}`);
    box.replaceChildren(node('p', `Loading ${kind}…`));
    box.setAttribute('aria-busy', 'true');
    try {
      await loader();
      return true;
    } catch (error) {
      box.replaceChildren(node('p', error.message, 'is-error'), button(`Retry ${kind}`, async () => {
        const ok = await loadPanel(kind, loader);
        if (ok) message('');
      }));
      return false;
    } finally {box.setAttribute('aria-busy', 'false');}
  }
  async function refreshRequests() {
    const box = document.getElementById('admin-requests');
    if (!box) return;
    try {
      const requests = await api('/admin/requests');
      box.replaceChildren();
      for (const user of requests) {
        const row = card(`${user.first_name || ''} ${user.last_name || ''}`, user.email);
        for (const [label,approve] of [['Approve',true],['Reject',false]]) row.appendChild(button(label, async () => {
          await api(`/admin/requests/${user.id}`,'POST',{approve});
          await Promise.all([refreshRequests(), refreshUsers()]);
        }));
        box.appendChild(row);
      }
      if (!requests.length) box.appendChild(node('p','No pending access requests.','admin-help'));
    } catch (error) {box.replaceChildren(node('p',error.message,'is-error'));}
  }
  // Models: one OpenAI model per task, with official prices, and the installation-wide default API key.
  const price = value => value == null ? '—' : `$${value}`;
  function renderModels(data) {
    const box = document.getElementById('admin-models');
    const models = data.catalog?.models || [];
    const releaseDate = id => models.find(model => model.id === id)?.released_at
      || id.match(/\d{4}-\d{2}-\d{2}$/)?.[0]
      || models.find(model => model.id === id.replace(/-\d{4}-\d{2}-\d{2}$/, ''))?.released_at || '';
    box.replaceChildren();
    const checked = data.catalog?.checked_at ? new Date(data.catalog.checked_at).toLocaleString() : 'never';
    box.appendChild(node('p', `Prices in USD per 1M tokens (input · cached input · output), Standard tier, from OpenAI's pricing page. Last checked: ${checked}.`, 'admin-help'));
    box.appendChild(node('p', 'Choices show the latest generation of general-purpose or task-specific models. The selected model stays available, even if older. Recommended is used when no model is explicitly configured. Recommendations are provisional if metadata is incomplete.', 'admin-help'));
    if (data.catalog?.price_error) box.appendChild(node('p', `Prices could not be updated (${data.catalog.price_error}); the last known prices are shown. The next automatic attempt is in 24 hours; you can also refresh manually.`, 'is-error'));
    if (data.catalog?.description_error) box.appendChild(node('p', `The official model description index could not be fetched (${data.catalog.description_error}). Cached reference descriptions are retained.`, 'is-error'));
    for (const role of data.roles) {
      const row = card(role.label, role.detail);
      const recommended = role.recommended_model;
      const ids = [...new Set([...(role.choices || []), role.model].filter(Boolean))]
        .sort((a, b) => releaseDate(b).localeCompare(releaseDate(a))
          || b.localeCompare(a, undefined, {numeric:true, sensitivity:'base'}));
      const choices = node('div', undefined, 'admin-model-choices');
      if (!recommended) row.appendChild(node('p', 'No recommendation could be verified from the current catalog. Refresh models and prices to update the metadata.', 'admin-help'));
      for (const id of ids) {
        const exact = models.find(model => model.id === id);
        const family = models.find(model => model.id === id.replace(/-\d{4}-\d{2}-\d{2}$/, ''));
        const info = exact || family ? {
          input: exact?.input ?? family?.input,
          cached_input: exact?.cached_input ?? family?.cached_input,
          output: exact?.output ?? family?.output,
        } : null;
        const choice = node('button', undefined, `admin-model-choice${id === role.model ? ' is-selected' : ''}`);
        choice.type = 'button'; choice.setAttribute('aria-pressed', String(id === role.model));
        const name = node('span', id, 'admin-model-choice-name');
        choice.appendChild(name);
        choice.appendChild(node('span', data.descriptions?.[id] || 'No official model description in the local catalog.', 'admin-model-choice-description'));
        if (info) choice.appendChild(node('span', `${price(info.input)} · ${price(info.cached_input)} cached · ${price(info.output)}`, 'admin-model-choice-price'));
        const badges = node('div', undefined, 'admin-model-badges');
        if (id === recommended) {
          const badge = node('span', 'Recommended', 'admin-model-recommended');
          badges.appendChild(badge);
          const explanations = {
            partial_capability: 'Provisional: documented capability; compatibility metadata incomplete.',
            below_target: 'Provisional: strongest available model; below the desired capability.',
            relative_price: 'Provisional: estimated tier from relative token prices; capability not verified.',
            limited_metadata: 'Provisional: insufficient metadata to compare model performance.'
          };
          const explanation = explanations[role.recommendation_basis];
          if (explanation) badge.title = explanation;
        }
        if (id === role.model) {
          const currentLabel = role.is_configured ? 'Configured' : 'In use';
          badges.appendChild(node('span', currentLabel, `admin-model-selected${role.is_configured ? '' : ' is-default'}`));
        }
        if (badges.children.length) choice.appendChild(badges);
        choice.addEventListener('click', async () => {
          if (id === role.model && role.is_configured) return;
          choices.querySelectorAll('button').forEach(button => {button.disabled = true;});
          try {
            renderModels(await api('/admin/models', 'PATCH', {[role.role]: id}));
            message(`${role.label} set to ${id}.`);
          } catch (error) {
            message(error.message, true);
            choices.querySelectorAll('button').forEach(button => {button.disabled = false;});
          }
        });
        choices.appendChild(choice);
      }
      const policy = node('select');
      policy.setAttribute('aria-label', `${role.label} automatic updates`);
      for (const [value, label] of [['off', 'Off — keep the selected model'],
        ['cheaper', 'Newer in the same class, same price or cheaper'],
        ['always', 'Newer in the same class, regardless of price']]) {
        policy.append(new Option(label, value, false, value === (role.auto_update || 'off')));
      }
      policy.addEventListener('change', async () => {
        try {
          renderModels(await api('/admin/models', 'PATCH', {updates: {[role.role]: policy.value}}));
          message(`${role.label} automatic update policy saved.`);
        } catch (error) {message(error.message, true); policy.value = role.auto_update || 'off';}
      });
      const policyLabel = node('label', 'Automatic updates');
      policyLabel.appendChild(policy);
      row.append(choices, node('p', `Model class: ${role.model_class || 'unverified — automatic changes are skipped'}.`, 'admin-help'), policyLabel);
      box.appendChild(row);
    }
    box.appendChild(node('p', 'Automatic updates of configured models run after the daily catalog refresh or a manual refresh. Unconfigured roles follow Recommended. Only newer, stable, available models in the same class are eligible. Documentation and main models must support web search. “Same price or cheaper” requires no increase in input, output or published cached-input rates. Missing prices or unverified equivalence keep the current model.', 'admin-help'));
    const keyRow = card('Default API key', data.system_key
      ? `Used for every user without their own key. Stored encrypted; ends with …${data.system_key.last4}.`
      : 'Used for every user without their own key. None set here: the deployment secret or environment key applies, if any.');
    const input = node('input'); input.type = 'password'; input.autocomplete = 'off'; input.placeholder = 'sk-…';
    input.setAttribute('aria-label', 'Default OpenAI API key');
    keyRow.append(input, button('Save key', async () => {
      renderModels(await api('/admin/models', 'PATCH', {system_api_key: input.value})); message('Default API key saved.');
    }));
    if (data.system_key) keyRow.appendChild(button('Remove key', async () => {
      renderModels(await api('/admin/models', 'PATCH', {system_api_key: ''})); message('Default API key removed.');
    }));
    box.appendChild(keyRow);
  }
  async function refreshModels() {renderModels(await api('/admin/models'));}
  document.getElementById('admin-refresh-models')?.addEventListener('click', async event => {
    event.currentTarget.disabled = true; message('Checking OpenAI models and prices… this can take a minute.');
    try {
      const response = await fetch('/admin/models/refresh', {method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':token}, body:'{}'});
      const result = await response.json();
      if (!response.ok) throw Error(result.error || 'Could not refresh the models.');
      renderModels(result);
      const incomplete = result.catalog?.price_error || result.catalog?.description_error;
      message(incomplete ? 'Model catalog partially updated. See details below.' : 'Models, descriptions and prices updated.', Boolean(incomplete));
    } catch (error) {message(error.message, true);}
    finally {document.getElementById('admin-refresh-models').disabled = false;}
  });
  const debug = document.getElementById('debug-logs');
  if (debug) {
    try {debug.checked = localStorage.getItem('biobot-debug-logs') === '1';} catch (_) {}
    debug.addEventListener('change', () => {try {localStorage.setItem('biobot-debug-logs',debug.checked ? '1' : '0');} catch (_) {}});
  }
  window.adminConsole = {api, selectTab, syncEditorToggles, async open() {
    message('Loading administration…');
    const results = await Promise.all([loadPanel('users', refreshUsers), loadPanel('devices', refreshDevices)]);
    message(results.every(Boolean) ? '' : 'Some administration data could not be loaded. Retry the affected list.', !results.every(Boolean));
  }};
  if (document.body?.classList?.contains('admin-app')) {window.adminConsole.open(); refreshRequests();}
})();
