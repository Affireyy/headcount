const REFRESH_MS = 5000;

const rows = document.getElementById('rows');
const meta = document.getElementById('meta');
const note = document.getElementById('note');

function td(text, cls) {
  const c = document.createElement('td');
  if (cls) c.className = cls;
  c.textContent = text;
  return c;
}

function linkCell(href, text, cls) {
  const c = document.createElement('td');
  if (cls) c.className = cls;
  const a = document.createElement('a');
  a.href = href;
  a.textContent = text;
  a.target = '_blank';
  a.rel = 'noopener';
  c.appendChild(a);
  return c;
}

const dash = (cls) => td('-', 'muted ' + (cls || ''));

function render(data) {
  document.getElementById('host').textContent = 'Headcount - ' + data.host;
  note.style.display = data.root ? 'none' : 'block';
  note.textContent = 'Not running as root. Processes owned by other users are not visible. Start with sudo.';

  rows.replaceChildren();
  if (!data.sites.length) {
    const tr = document.createElement('tr');
    const c = td('No listening Python processes found.', 'muted');
    c.colSpan = 10;
    tr.appendChild(c);
    rows.appendChild(tr);
  }

  for (const s of data.sites) {
    const tr = document.createElement('tr');

    tr.appendChild(s.title ? td(s.title) : dash());
    tr.appendChild(linkCell(location.protocol + '//' + location.hostname + ':' + s.port, s.port, 'num'));

    if (!s.url) tr.appendChild(dash());
    else if (s.url.startsWith('https://')) tr.appendChild(linkCell(s.url, s.url.replace('https://', ''), 'mono'));
    else tr.appendChild(td(s.url, 'muted'));

    tr.appendChild(td(s.path, 'mono'));
    tr.appendChild(td(s.mem_mb.toFixed(1) + ' MB', 'num'));
    tr.appendChild(td(s.cpu.toFixed(1) + '%', 'num'));
    tr.appendChild(td(s.uptime, 'num'));
    tr.appendChild(td(s.user, 'mono'));
    tr.appendChild(s.systemd ? td('Started by systemd', 'sd') : td('Not started by systemd', 'muted'));
    tr.appendChild(s.service ? td(s.service, 'mono') : dash());

    rows.appendChild(tr);
  }

  meta.textContent = data.sites.length + (data.sites.length === 1 ? ' site' : ' sites') +
    ' - updated ' + new Date().toLocaleTimeString();
}

async function refresh() {
  try {
    const r = await fetch('/api/sites', { cache: 'no-store' });
    render(await r.json());
  } catch (e) {
    meta.textContent = 'Cannot reach Headcount';
  }
}

refresh();
setInterval(refresh, REFRESH_MS);
