"""Add Good / Bad buttons, notes and a Submit button to a listening page (voices/index.html, voices/fx/index.html).
  python3 research/add_review.py ~/Downloads/voices/index.html ~/Downloads/voices/fx/index.html
Submit downloads <page>_review.json into the browser's Downloads folder (Claude reads it) and copies a summary.
Marks are kept in the browser (localStorage) while listening, so a reload does not lose them."""
import os, sys

MARK = '<!-- review-kit -->'
KIT = MARK + r'''
<style>
.rv{display:inline-flex;gap:4px;margin:0 10px 0 2px;vertical-align:middle}
.rv button{border:1px solid #bbb;background:#fff;border-radius:6px;padding:2px 8px;cursor:pointer;font-size:13px}
.rv button.on.good{background:#1f9d55;color:#fff;border-color:#1f9d55}
.rv button.on.bad{background:#d64545;color:#fff;border-color:#d64545}
.rvnote{width:220px;margin-left:6px;font-size:13px;padding:2px 6px}
#rvbar{position:sticky;top:0;z-index:9;background:#fffbe6;border:1px solid #e6d58a;border-radius:8px;padding:8px 10px;margin-bottom:10px;display:flex;gap:10px;align-items:center;flex-wrap:wrap}
#rvbar button{padding:6px 14px;border-radius:6px;border:0;background:#5b3df5;color:#fff;font-weight:600;cursor:pointer}
#rvbar .sec{background:#eee;color:#333;font-weight:400}
</style>
<script>
(function(){
  const page = location.pathname.split('/').slice(-2).join('/');
  const KEY = 'review:' + page;
  let st = {}; try { st = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} count(); };
  const name = a => decodeURIComponent(a.getAttribute('src').split('/').pop()).replace(/\.(wav|ogg|mp3)$/, '');
  function buttons(id, label) {
    const box = document.createElement('span'); box.className = 'rv'; box.title = label;
    for (const [k, t] of [['good', '✓ Good'], ['bad', '✗ Bad']]) {
      const b = document.createElement('button'); b.textContent = t; b.className = k;
      const paint = () => b.classList.toggle('on', (st[id] || {}).mark === k);
      b.onclick = () => { st[id] = st[id] || {}; st[id].mark = st[id].mark === k ? '' : k; save();
                          box.querySelectorAll('button').forEach(x => x.classList.toggle('on', st[id].mark === x.className.split(' ')[0])); };
      paint(); box.appendChild(b);
    }
    const n = document.createElement('input'); n.className = 'rvnote'; n.placeholder = 'note (optional)';
    n.value = (st[id] || {}).note || '';
    n.oninput = () => { st[id] = st[id] || {}; st[id].note = n.value; save(); };
    box.appendChild(n); return box;
  }
  // rows: every element whose own children include <audio>
  const rows = new Set([...document.querySelectorAll('audio')].map(a => a.parentElement));
  for (const row of rows) {
    const auds = [...row.children].filter(e => e.tagName === 'AUDIO');
    const ref = auds.find(a => /_REF\.wav$/.test(a.getAttribute('src')));
    if (ref) {                       // a voice take: one mark for the whole take (e.g. NAR-01_s2)
      const id = name(ref).replace(/_REF$/, '');
      row.appendChild(buttons(id, id));
    } else {                         // effects / tones: one mark per clip, except the "original"
      for (const a of auds) {
        if (/\/?\.\.\//.test(a.getAttribute('src')) || /_try1$/.test(name(a))) continue;
        a.after(buttons(name(a), name(a)));
      }
    }
  }
  const bar = document.createElement('div'); bar.id = 'rvbar';
  bar.innerHTML = '<b>Review</b><span id="rvcount"></span><button id="rvsub">Submit (save file)</button>' +
                  '<button class="sec" id="rvcopy">Copy summary</button><button class="sec" id="rvclear">Clear all</button>' +
                  '<span style="color:#666">Marks are kept if you reload. Submit saves <b>' + page.replace('/', '_').replace('.html', '') + '_review.json</b> to Downloads.</span>';
  document.body.prepend(bar);
  function marked() { return Object.entries(st).filter(([k, v]) => v.mark || (v.note || '').trim()); }
  function count() {
    const m = marked(); const g = m.filter(([k, v]) => v.mark === 'good').length, b = m.filter(([k, v]) => v.mark === 'bad').length;
    document.getElementById('rvcount').textContent = `${g} good · ${b} bad · ${m.length} marked`;
  }
  function summary() {
    const m = marked(), line = ([k, v]) => k + (v.note ? ` (${v.note.trim()})` : '');
    return `PAGE ${page}\nGOOD: ${m.filter(x => x[1].mark === 'good').map(line).join(', ')}\nBAD: ${m.filter(x => x[1].mark === 'bad').map(line).join(', ')}` +
           `\nNOTES ONLY: ${m.filter(x => !x[1].mark).map(line).join(', ')}`;
  }
  document.getElementById('rvsub').onclick = () => {
    const data = {page, saved_at: new Date().toISOString(), marks: Object.fromEntries(marked())};
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], {type: 'application/json'}));
    a.download = page.replace('/', '_').replace('.html', '') + '_review.json'; a.click();
    navigator.clipboard && navigator.clipboard.writeText(summary()).catch(() => {});
    alert('Saved ' + a.download + ' to Downloads. Tell Claude "submitted".');
  };
  document.getElementById('rvcopy').onclick = () => navigator.clipboard.writeText(summary()).then(() => alert('Summary copied: paste it to Claude.'));
  document.getElementById('rvclear').onclick = () => { if (confirm('Clear all marks on this page?')) { st = {}; save(); location.reload(); } };
  count();
})();
</script>
'''

def add(path):
    s = open(path, encoding='utf-8').read()
    if MARK in s: s = s[:s.index(MARK)]
    open(path, 'w', encoding='utf-8').write(s + KIT)
    print('review buttons added:', path)

if __name__ == '__main__':
    for p in sys.argv[1:]: add(os.path.expanduser(p))
