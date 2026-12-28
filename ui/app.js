'use strict';
const $ = id => document.getElementById(id);
const icon = n => `<svg><use href="#i-${n}"/></svg>`;
const esc = t => String(t).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const num = t => `<bdi dir="ltr">${t}</bdi>`;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const minutes = s => s < 50 ? 'أقل من دقيقة' : s < 90 ? 'حوالي دقيقة' : s < 150 ? 'حوالي دقيقتين' : `حوالي ${num(Math.round(s / 60))} ${s < 630 ? 'دقايق' : 'دقيقة'}`;
const cm = (w, h) => num(`${(w / 300 * 2.54).toFixed(1)} × ${(h / 300 * 2.54).toFixed(1)}`) + ' سم';

let touching = null, choice = '0'; // the part being chosen: { id, box }, or for a repair { id, fix, painted, words, blob }
let state = { items: [], pace: {} }, picked = null, again = null, fresh = '';
let prefs = { scale: '4', mode: 'design', detail: '0.32', format: 'png', view: 'split' };
try { Object.assign(prefs, JSON.parse(localStorage.prefs)) } catch { }
const remember = () => { localStorage.prefs = JSON.stringify(prefs) };
const item = () => state.items.find(i => i.id === picked);

/* ---------- server ---------- */
async function call(path, body) {
  let r;
  try { r = await fetch(path, { method: 'POST', headers: { 'X-App': '1' }, body }) }
  catch { if (!leaving) toast('البرنامج مش بيرد. اقفله وافتحه تاني.'); return null }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { toast(typeof j.detail === 'string' ? j.detail : 'حصلت مشكلة. جرّب تاني.'); return null }
  return j;
}
let timer, turn = 0;
async function refresh() {
  clearTimeout(timer);
  const mine = ++turn;
  try {
    const j = await (await fetch('/state')).json();
    if (mine !== turn) return; // a newer request is on its way
    const was = new Set(state.items.filter(i => i.state === 'work').map(i => i.id));
    if (!document.hasFocus() && j.items.some(i => was.has(i.id) && i.state === 'done')) fresh = 'yes'; // shown on the taskbar
    state = j; render();
  } catch { }
  timer = setTimeout(refresh, state.fix?.state === 'work' || state.items.some(i => i.state === 'work' || i.state === 'wait' || ['wait', 'work'].includes(i.touch?.state)) ? 700 : 4000);
}
async function gpu() {
  const g = await fetch('/gpu').then(r => r.json()).catch(() => ({}));
  $('gpu').hidden = !g.name;
  $('unfit').hidden = !g.problem; $('unfit').querySelector('span').textContent = g.problem || '';
  if (g.name) {
    $('gpu').querySelector('bdi').textContent = `${g.name}  ${(g.used / 1024).toFixed(1)}/${(g.total / 1024).toFixed(0)} GB`;
    $('gpu').querySelector('meter').value = g.used / g.total;
  }
}
function toast(t) {
  $('toast').querySelector('span').textContent = t; $('toast').hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => { $('toast').hidden = true }, 9000);
}

/* ---------- adding ---------- */
async function add(files) {
  const ok = [...files].filter(f => /^image\//.test(f.type));
  if (!ok.length) return files.length && toast('الملف ده مش صورة. جرّب JPG أو PNG أو WebP أو TIFF.');
  let first;
  for (const f of ok) {
    const it = await call('/add?name=' + encodeURIComponent(f.name), f);
    if (it && !first) { first = it.id; again = null; picked = first }
    if (it) await refresh();
  }
  if (ok.length < files.length) toast('فيه ملفات مش صور، اتسابت.');
}

/* ---------- sums ---------- */
const finalScale = (i, s) => Math.min(s, state.maxSide / Math.max(i.w, i.h));
function seconds(i, o) {
  const k = Math.max(finalScale(i, +o.scale), Math.min(4, state.drawSide / Math.max(i.w, i.h)));
  const n = v => Math.max(1, Math.ceil((v * k - 512) / 448) + 1), [tile, part] = state.pace[o.mode];
  return 20 + n(i.w) * n(i.h) * tile + (o.mode === 'design' && i.people?.[+o.scale] || 0) * part;
}
const left = i => i.left ?? Math.max(20, seconds(i, i.options) - i.elapsed);
function before(i) { // seconds until a waiting picture starts
  let s = 0;
  for (const o of state.items) if (o.state === 'work') s += left(o); else if (o.state === 'wait' && o.id !== i.id && o.queued < i.queued) s += seconds(o, o.options);
  return s;
}

/* ---------- drawing the window ---------- */
const STATUS = {
  draft: () => 'جاهزة للبدء', wait: () => icon('clock') + 'في الدور', error: () => icon('alert') + 'ماكملتش',
  work: i => num(Math.round(i.progress * 100) + '%') + ' شغالة', done: i => icon('check') + num(`${i.rw}×${i.rh}`),
};
function render() {
  if (!item()) picked = state.items.at(-1)?.id ?? null;
  const cur = item(), drafts = state.items.filter(i => i.state === 'draft'), busy = state.items.find(i => i.state === 'work');
  document.body.className = !state.items.length ? 'first' : cur ? '' : 'none';
  document.title = busy ? `${Math.round(busy.progress * 100)}% دِقّة` : fresh ? 'خلصت، دِقّة' : 'دِقّة';

  const shape = JSON.stringify(state.items.map(i => [i.id, i.state])) + picked;
  if (render.list !== shape) {
    render.list = shape;
    $('list').innerHTML = state.items.map(i => `<li><button class="pic" data-id="${i.id}" aria-current="${i.id === picked}" title="${esc(i.name)}">
      <img src="/item/${i.id}/thumb" alt=""><div><strong>${esc(i.name)}</strong><span class="${i.state}"></span>${i.state === 'work' ? '<u><i></i></u>' : ''}</div></button>
      ${i.state === 'work' ? '' : `<button class="del icon" data-del="${i.id}" title="شيلها من القايمة" aria-label="شيل ${esc(i.name)} من القايمة">${icon('x')}</button>`}</li>`).join('');
  }
  for (const i of state.items) {
    const li = $('list').querySelector(`[data-id="${i.id}"]`), t = STATUS[i.state](i), s = li.querySelector('span');
    if (s._t !== t) { s._t = t; s.innerHTML = t }
    if (i.state === 'work') li.querySelector('u i').style.width = i.progress * 100 + '%';
  }
  $('all').hidden = drafts.length < 2;
  $('all').querySelector('span').innerHTML = drafts.length === 2 ? 'ابدأ الصورتين' : `ابدأ الـ ${num(drafts.length)} ${drafts.length > 10 ? 'صورة' : 'صور'}`;
  $('all').title = 'ابدأ كل الصور الجاهزة بنفس الإعدادات';
  $('folder').firstElementChild.textContent = state.out; $('ver').textContent = 'v' + state.version;
  news(); panel(cur); canvas(cur);
}

let hushed = '', leaving = false; // leaving: an update is closing the program
function news() {
  const u = state.update, seen = localStorage.version, fresh = !u && seen && seen !== state.version;
  if (!seen) localStorage.version = state.items.length ? '1.1' : state.version; // the first version that remembers
  const t = u ? `نسخة ${u.version} جاهزة. ${u.news} لو سيبتها هتنزل لوحدها لما تقفل البرنامج.` : fresh ? `البرنامج اتحدّث لنسخة ${state.version}. ${state.news}` : '';
  $('new').hidden = !t || hushed === t; $('now').hidden = !u;
  if ($('new')._t !== t) { $('new')._t = t; $('new').querySelector('span').textContent = t }
}
const radio = (name, list) => list.map(([v, t]) => `<label><input type="radio" name="${name}" value="${v}" ${prefs[name] === v ? 'checked' : ''}><span>${t}</span></label>`).join('');
const STEPS = [['prepare', 'save', 'تحميل الموديل'], ['whole', 'grid', 'الصورة كلها'], ['people', 'person', 'الوشوش'], ['save', 'folder', 'حفظ الصورة']];
const stepOf = p => STEPS.findIndex(s => s[0] === ({ head: 'people', face: 'people', hand: 'people' }[p] || p));
const SPOT = { head: ['person', 'الراس'], face: ['eye', 'الوش'], hand: ['hand', 'الإيد'] };

const inTouch = i => !!i && i.state === 'done' && again !== i.id && (!!i.touch || touching?.id === i.id);
const PICKS = [['0', 'طبيعية'], ['1', 'تفاصيل أكتر'], ['2', 'أقرب للأصل'], ['', 'زي ما هي']];
const FIXED = [['0', 'نسخة 1'], ['1', 'نسخة 2'], ['2', 'نسخة 3'], ['', 'زي ما هي']];
function fixPanel(P, i) { // marking what is wrong; before that, once, its files
  const f = state.fix, m = f.state === 'ready' ? 'paint' : f.state, key = i.id + 'fix' + m, built = P._k !== key; P._k = key;
  const back = '<button class="soft" data-do="leave">ارجع للنتيجة</button>';
  if (m === 'paint') {
    if (built) {
      P.innerHTML = `<div><h2>صلّح غلطة</h2><p>لوّن على الحتة الغلط كلها، والبرنامج هيرسمها من جديد</p></div>
      <label class="field">حجم الفرشة<input type="range" id="brush" min="10" max="120" value="${brush}"></label>
      <label class="field">المفروض يبقى فيها إيه؟ (مش لازم)<input type="text" id="words" maxlength="200" dir="auto" placeholder="مثلًا: a hand holding a cup"></label>
      <p class="note">الكتابة بالإنجليزي بتتفهم أحسن. لو الغلط في إيد، لوّن الإيد كلها مش صباع بس. قرّب بعجلة الماوس، وحرّك الصورة بـ Shift والسحب.</p>
      <div class="low"><button class="go" data-do="fix3">${icon('wand')}ارسم 3 نسخ</button><button class="soft" data-do="wipe">امسح التلوين</button>${back}</div>`;
      $('words').value = touching.words || '';
    }
    P.querySelector('.go').disabled = P.querySelector('[data-do=wipe]').disabled = !touching.painted;
  } else if (m === 'work') {
    if (built) P.innerHTML = `<div><h2>بينزّل ملفات «صلّح»</h2><p>مرة واحدة بس، وبعدها هتشتغل من غير نت</p></div><div><div id="pct"></div><div id="bar"><i></i></div><p class="note" id="eta"></p></div>
      <div class="low"><p class="note">تقدر تكمّل شغلك عادي. لو قفلت البرنامج هيكمّل من مكانه لما تفتحه.</p><button class="soft" data-do="unfetch">${icon('stop')}وقّف التحميل</button>${back}</div>`;
    $('pct').innerHTML = num(Math.floor(f.progress * 100) + '%'); $('bar').firstElementChild.style.width = f.progress * 100 + '%';
    $('eta').innerHTML = f.progress > .999 ? 'بيجهّز الملفات' : f.left ? `فاضل ${minutes(f.left)}` : 'بيبدأ';
  } else if (built) P.innerHTML = `<div><h2>صلّح غلطة</h2><p>إيد بصوابع زيادة، ساعة ملووحة، أو أي حاجة شكلها غلط: البرنامج يرسمها من جديد</p></div>
      ${m === 'error' ? `<p>${esc(f.error)}</p>` : ''}<p class="note">محتاجة ملفات ${num(f.gb + ' GB')} تنزل مرة واحدة، ومساحة فاضية حوالي ${num('9 GB')}. الصور نفسها بتفضل على جهازك.</p>
      <div class="low"><button class="go" data-do="fetch">${icon('save')}${m === 'error' ? 'كمّل التحميل' : 'نزّل الملفات'}</button>${back}</div>`;
}
function touchPanel(P, i) {
  if (!i.touch && touching?.fix) return fixPanel(P, i);
  const t = i.touch, m = t?.state || 'pick', key = i.id + 'touch' + m + (t?.v || ''), built = P._k !== key; P._k = key;
  if (m === 'pick') {
    if (built) P.innerHTML = `<div><h2>حسّن حتة</h2><p>اسحب بالماوس على الحتة اللي عايز تتحسّن</p></div>
      <p class="note">قرّب بعجلة الماوس. وعشان تحرّك الصورة دوس Shift واسحب. لو الحتة كبيرة، قسّمها على مرتين.</p>
      <div class="low"><button class="go" data-do="draw3">${icon('play')}ارسم 3 نسخ</button><button class="soft" data-do="leave">ارجع للنتيجة</button></div>`;
    P.querySelector('.go').disabled = !touching?.box;
  } else if (m === 'wait' || m === 'work') {
    if (built) P.innerHTML = `<div><h2>بيرسم 3 نسخ من الحتة</h2></div><div><div id="pct"></div><div id="bar"><i></i></div><p class="note" id="eta"></p></div>
      <div class="low"><button class="soft" data-do="stop">${icon('stop')}وقّف</button></div>`;
    $('pct').innerHTML = num(Math.round(t.progress * 100) + '%'); $('bar').firstElementChild.style.width = t.progress * 100 + '%';
    $('eta').innerHTML = m === 'wait' ? 'مستنية دورها' : t.left ? `فاضل ${minutes(t.left)}` : 'بيجهّز الموديل';
  } else if (m === 'ready') {
    if (built) { choice = '0'; P.innerHTML = `<div><h2>اختار الأحسن</h2><p>دوس على نسخة تشوفها في مكانها</p></div>
      <div class="picks">${(t.fix ? FIXED : PICKS).map(([v, n]) => `<label><input type="radio" name="touch" value="${v}" ${v === choice ? 'checked' : ''}><span><i style="background-image:url(/item/${i.id}/touch${v || 3}?v=${t.v})"></i>${n}</span></label>`).join('')}</div>
      <div class="low"><button class="go" data-do="keep">${icon('check')}ثبّت دي</button>${t.fix && touching?.blob ? `<button class="soft" data-do="fix3">${icon('again')}ارسم 3 غيرهم</button><button class="soft" data-do="repaint">عدّل التلوين</button>` : ''}<button class="soft" data-do="leave">سيبها زي ما كانت</button></div>` }
    P.querySelector('.go').disabled = !choice;
  } else if (built) P.innerHTML = `<div>${icon('alert').replace('<svg', '<svg class="big bad"')}<h2>الحتة ماكملتش</h2></div><p>${esc(t.error || '')}</p>
      <div class="low"><button class="soft" data-do="leave">ارجع للنتيجة</button></div>`;
}
function panel(i) {
  const P = $('panel'), mode = !i ? '' : again === i.id && i.state === 'done' ? 'setup' : { draft: 'setup' }[i.state] || i.state;
  if (i && inTouch(i)) return touchPanel(P, i);
  const key = i ? i.id + mode + (i.edits?.length || 0) : '';
  const built = P._k !== key; P._k = key;
  if (!i) { P.innerHTML = ''; return }
  const head = `<div><h2>${esc(i.name)}</h2><p>${num(`${i.w}×${i.h}`)} بكسل</p></div>`;

  if (mode === 'setup') {
    if (built) P.innerHTML = head + `
      <fieldset><legend>الحجم</legend><div class="seg">${radio('scale', [['2', 'ضعفين'], ['4', '4 أضعاف']])}</div></fieldset>
      <fieldset><legend>طريقة الشغل</legend><div class="modes">${radio('mode', [
        ['design', icon('print') + '<b>ديزاين وطباعة</b><small>عناية زيادة بالوشوش</small>'],
        ['fast', icon('bolt') + '<b>سريع</b><small>مناسب للسوشيال والمعاينة</small>']])}</div></fieldset>
      <fieldset><legend>قريب من الأصل ولا إبداع أكتر</legend><div class="seg">${radio('detail', [['0.15', 'أمين'], ['0.25', 'هادي'], ['0.32', 'متوازن'], ['0.42', 'غني'], ['0.55', 'مبدع']])}</div></fieldset>
      <fieldset><legend>نوع الملف</legend><div class="seg">${radio('format', [['png', 'PNG'], ['jpg', 'JPG']])}</div></fieldset>
      <dl class="facts"></dl><div class="low"><button class="go" data-do="start">${icon('play')}ابدأ</button>${i.state === 'done' ? '<button class="soft" data-do="back">ارجع للنتيجة</button>' : ''}</div>`;
    const k = finalScale(i, +prefs.scale), w = Math.round(i.w * k), h = Math.round(i.h * k);
    const t = `<dt>هتبقى</dt><dd>${num(`${w}×${h}`)}</dd><dt>طباعة ${num('300 dpi')}</dt><dd>${cm(w, h)}</dd><dt>الوقت</dt><dd>${minutes(seconds(i, prefs))}</dd>`;
    const f = P.querySelector('.facts'); if (f._t !== t) { f._t = t; f.innerHTML = t }
  } else if (mode === 'wait') {
    if (built) P.innerHTML = head + `<p class="note" id="soon"></p><div class="low"><button class="soft" data-do="stop">${icon('x')}خرّجها من الدور</button></div>`;
    $('soon').innerHTML = `في الدور. هتبدأ لوحدها بعد ${minutes(before(i))}.`;
  } else if (mode === 'work') {
    const steps = STEPS.filter(s => s[0] !== 'people' || i.options.mode === 'design');
    if (built) P.innerHTML = head + `<div><div id="pct"></div><div id="bar"><i></i></div><p class="note" id="eta"></p></div>
      <ol class="steps">${steps.map(s => `<li data-s="${s[0]}"></li>`).join('')}</ol>
      <div class="low"><p class="note">تقدر تصغّر الشباك وتكمّل شغلك.</p><button class="soft" data-do="stop">${icon('stop')}وقّف</button></div>`;
    const now = Math.max(0, stepOf(i.phase));
    $('pct').innerHTML = num(Math.round(i.progress * 100) + '%'); $('bar').firstElementChild.style.width = i.progress * 100 + '%';
    $('eta').innerHTML = i.phase === 'save' ? 'بحفظ الملف' : i.rest ? `كارت الشاشة سخن، بياخد راحة قصيرة. فاضل ${minutes(left(i))}` : `عدّى ${num(clock(i.elapsed))}، وفاضل ${minutes(left(i))}`;
    for (const li of P.querySelectorAll('.steps li')) {
      const n = stepOf(li.dataset.s), c = n < now ? 'ok' : n === now ? 'now' : '';
      if (li._c !== c) { li._c = c; li.className = c; li.innerHTML = icon(c === 'ok' ? 'check' : STEPS[n][1]) + STEPS[n][2]; c === 'now' ? li.setAttribute('aria-current', 'step') : li.removeAttribute('aria-current') }
    }
  } else if (mode === 'done') {
    if (!built) return;
    const seen = {}, spots = (i.regions || []).map((r, n) => { const [ic, t] = SPOT[r[0]]; seen[t] = (seen[t] || 0) + 1; return `<button data-spot="${n}">${icon(ic)}${t}${seen[t] > 1 ? ' ' + num(seen[t]) : ''}</button>` }).slice(0, 12);
    P.innerHTML = `<div>${icon('check').replace('<svg', '<svg class="big good"')}<h2>${esc(i.name)}</h2><p>الصورة خلصت واتحفظت</p></div>
      <dl class="facts"><dt>كانت</dt><dd>${num(`${i.w}×${i.h}`)}</dd><dt>بقت</dt><dd>${num(`${i.rw}×${i.rh}`)}</dd><dt>طباعة ${num('300 dpi')}</dt><dd>${cm(i.rw, i.rh)}</dd>
      <dt>حجم الملف</dt><dd>${num((i.bytes / 1048576).toFixed(1) + ' MB')}</dd><dt>خدت</dt><dd>${num(clock(i.took))} دقيقة</dd></dl>
      ${spots.length ? `<div><legend>قرّب على</legend><div class="spots">${spots.join('')}</div></div>` : ''}
      <div class="low"><button class="go" data-do="reveal">${icon('folder')}افتح مكان الصورة</button><button class="soft" data-do="fix">${icon('wand')}صلّح غلطة</button><button class="soft" data-do="touch">${icon('edit')}حسّن حتة</button>${i.edits?.length ? '<button class="soft" data-do="undo">ارجع في آخر تعديل</button>' : ''}<button class="soft" data-do="again">${icon('again')}اعملها بإعدادات تانية</button></div>`;
  } else {
    if (built) P.innerHTML = `<div>${icon('alert').replace('<svg', '<svg class="big bad"')}<h2>${esc(i.name)}</h2><p>ماكملتش</p></div><p>${esc(i.error || '')}</p>
      <div class="low"><button class="go" data-do="retry">${icon('again')}جرّب تاني</button></div>`;
  }
}

/* ---------- the picture: same place and zoom in both panes ---------- */
const S = $('stage'), A = $('pA'), B = $('pB');
let z = 1, x = 0, y = 0, cut = .5, W = 0, H = 0, peeking = false, auto = true;
const done = () => { const i = item(); return !!i && i.state === 'done' && A._ok };
const side = () => done() && prefs.view === 'side' && !inTouch(item());
const room = () => side() ? S.clientWidth / 2 : S.clientWidth;

function canvas(i) {
  $('hello').hidden = !!i; B.hidden = !i; $('zoom').hidden = !i;
  if (i) {
    if (S._id !== i.id) {
      S._id = i.id; W = i.w; H = i.h; auto = true; cut = .5; $('tile').removeAttribute('style');
      B.querySelector('img').src = `/item/${i.id}/source`;
    }
    const src = i.state === 'done' ? `/item/${i.id}/result?v=${Math.round(i.finished)}` : '', a = A.querySelector('img');
    if (A._src !== src) {
      A._src = src; if (A._of !== i.id || !src) A._ok = false; A._of = i.id; // after an edit the old one stays until the new one is loaded
      if (src) {
        a.onload = () => { A._ok = true; canvas(item()) };
        a.onerror = () => toast('الصورة مش في مكانها. ممكن تكون اتنقلت أو اتمسحت.');
        a.src = src;
      } else a.removeAttribute('src');
    }
    $('frame').hidden = !(i.state === 'work' && i.tile);
    if (i.state === 'work' && i.tile) ['left', 'top', 'width', 'height'].forEach((p, n) => { $('tile').style[p] = i.tile[n] * 100 + '%' });
  } else S._id = null;
  const d = done();
  A.hidden = !d || peeking; $('views').hidden = $('peek').hidden = !d; $('knob').hidden = !d || prefs.view !== 'split' || peeking || inTouch(i);
  mark(i, d);
  S.classList.toggle('side', side()); S.classList.toggle('plain', !d || prefs.view === 'single' && !peeking);
  for (const b of $('views').children) b.setAttribute('aria-pressed', b.dataset.view === prefs.view);
  if (i) auto ? fit() : place();
}
function mark(i, d) {
  const on = d && inTouch(i) && !peeking, t = i?.touch, box = on && (t?.box || touching?.box), show = on && t?.state === 'ready' && choice !== '';
  $('mark').hidden = !on; const paint = on && !t && !!touching.fix && state.fix.state === 'ready';
  S.classList.toggle('pick', !!on && !t && !touching.fix); S.classList.toggle('paint', paint); $('paint').hidden = !on || !touching?.fix || t?.state === 'ready'; if (!paint) $('dot').hidden = true;
  $('sel').hidden = !box || t?.state === 'ready' || !!t?.fix && !!touching?.fix; $('try').hidden = !show;
  const put = (e, b) => ['left', 'top', 'width', 'height'].forEach((p, n) => { e.style[p] = b[n] * 100 + '%' });
  if (box) put($('sel'), box);
  if (show) { put($('try'), t.place); const u = `/item/${i.id}/touch${choice}?v=${t.v}`; if ($('try')._u !== u) { $('try')._u = u; $('try').src = u } }
}
function place() {
  for (const e of [A.querySelector('img'), B.querySelector('img'), $('frame'), $('mark')]) Object.assign(e.style, { left: x + 'px', top: y + 'px', width: W * z + 'px', height: H * z + 'px' });
  A.style.clipPath = done() && prefs.view === 'split' && !inTouch(item()) ? `inset(0 0 0 ${cut * 100}%)` : '';
  $('knob').style.left = cut * 100 + '%';
  const i = item(); $('zpct').textContent = Math.round(z * W * devicePixelRatio / (done() ? i.rw : W) * 100) + '%';
}
function fit() {
  auto = true; const w = room(), h = S.clientHeight, m = 36;
  z = Math.min((w - m) / W, (h - m) / H); x = (w - W * z) / 2; y = (h - H * z) / 2; place();
}
function zoomTo(n, px = room() / 2, py = S.clientHeight / 2) {
  auto = false; n = clamp(n, .02, 60); x = px - (px - x) * n / z; y = py - (py - y) * n / z; z = n; place();
}
const full = () => { const i = item(); if (i) zoomTo((done() ? i.rw : W) / W / devicePixelRatio) };
function lookAt([, a, b, c, d]) {
  auto = false; const w = room(), h = S.clientHeight;
  z = Math.min(w / (c * W), h / (d * H)) * .92; x = w / 2 - (a + c / 2) * W * z; y = h / 2 - (b + d / 2) * H * z; place();
}
function peek(v) { if (peeking !== v && (done() || !v)) { peeking = v; canvas(item()) } }

S.addEventListener('wheel', e => {
  if (!item()) return; e.preventDefault();
  const r = S.getBoundingClientRect(); zoomTo(z * Math.exp(-e.deltaY * .0016), (e.clientX - r.left) % room(), e.clientY - r.top);
}, { passive: false });
function drag(el, start, move) {
  el.addEventListener('pointerdown', e => {
    if (e.button || !start(e)) return; el.setPointerCapture(e.pointerId);
    const off = () => { el.removeEventListener('pointermove', move); S.style.cursor = '' };
    el.addEventListener('pointermove', move); el.addEventListener('pointerup', off, { once: true }); el.addEventListener('pointercancel', off, { once: true });
  });
}
let ox, oy, from = null, brush = 44, last = null;
const P2 = $('paint').getContext('2d');
function wipe() { const i = item(), k = Math.min(1, 1536 / Math.max(i.w, i.h)); Object.assign($('paint'), { width: Math.round(i.w * k), height: Math.round(i.h * k) }); if (touching) touching.painted = false }
function stroke(p) {
  const c = $('paint'), k = c.width / (W * z), q = [p[0] * c.width, p[1] * c.height];
  Object.assign(P2, { lineWidth: brush * k, lineCap: 'round', lineJoin: 'round', strokeStyle: '#ff2440' });
  P2.beginPath(); P2.moveTo(...(last || q)); P2.lineTo(...q); P2.stroke(); last = q;
}
S.addEventListener('pointermove', e => {
  const on = S.classList.contains('paint') && !e.shiftKey && !e.target.closest('button'), r = S.getBoundingClientRect();
  $('dot').hidden = !on; if (on) Object.assign($('dot').style, { left: e.clientX - r.left + 'px', top: e.clientY - r.top + 'px', width: brush + 'px', height: brush + 'px' });
});
S.addEventListener('pointerleave', () => { $('dot').hidden = true });
const spot = e => { const r = S.getBoundingClientRect(); return [clamp((e.clientX - r.left - x) / (W * z), 0, 1), clamp((e.clientY - r.top - y) / (H * z), 0, 1)] };
drag(S, e => { if (!item() || e.target.closest('button')) return false; from = last = null; if (S.classList.contains('paint') && !e.shiftKey) { stroke(spot(e)); touching.painted = true; render(); return true } if (S.classList.contains('pick') && !e.shiftKey) { from = spot(e); touching.box = null; canvas(item()); return true } ox = e.clientX - x; oy = e.clientY - y; S.style.cursor = 'grabbing'; return true }, e => {
  if (last) return stroke(spot(e));
  if (from) {
    const i = item(), p = spot(e), w = Math.min(Math.abs(p[0] - from[0]), 880 / i.rw), h = Math.min(Math.abs(p[1] - from[1]), 880 / i.rh); // the server's limit
    if (w * i.rw < 16 || h * i.rh < 16) return;
    touching.box = [p[0] < from[0] ? from[0] - w : from[0], p[1] < from[1] ? from[1] - h : from[1], w, h]; return render();
  }
  auto = false; x = e.clientX - ox; y = e.clientY - oy; place() });
drag($('knob'), () => true, e => { const r = S.getBoundingClientRect(); cut = clamp((e.clientX - r.left) / r.width, 0, 1); place() });
$('knob').onkeydown = e => { const d = { ArrowLeft: -.02, ArrowRight: .02 }[e.key]; if (d) { e.preventDefault(); cut = clamp(cut + d, 0, 1); place() } };
S.ondblclick = e => { if (item() && !e.target.closest('button')) auto ? full() : fit() };
new ResizeObserver(() => { if (item()) auto ? fit() : place() }).observe(S);

/* ---------- buttons ---------- */
const begin = i => { const { scale, mode, detail, format } = prefs; return call(`/item/${i.id}/start?` + new URLSearchParams({ scale, mode, detail, format })) };
const ACTIONS = {
  start: async i => { if (await begin(i)) again = null },
  retry: async i => { if (await begin(i)) again = null },
  stop: (i, b) => { b.disabled = true; if (i.state === 'work') b.textContent = 'بيقف'; return call(`/item/${i.id}/stop`) },
  reveal: i => call(`/item/${i.id}/reveal`), again: i => { again = i.id }, back: () => { again = null },
  touch: i => { touching = { id: i.id, box: null }; if (peeking) peek(false) },
  draw3: async i => { const [x, y, w, h] = touching.box; await call(`/item/${i.id}/touch?` + new URLSearchParams({ x, y, w, h })) },
  fix: i => { touching = { id: i.id, box: null, fix: true, words: '' }; if (peeking) peek(false); wipe() },
  wipe, fetch: () => call('/pack/start'), unfetch: (i, b) => { b.disabled = true; return call('/pack/stop') },
  fix3: async (i, b) => {
    b.disabled = true; touching.blob = await new Promise(ok => $('paint').toBlob(ok));
    if (!await call(`/item/${i.id}/fix?` + new URLSearchParams({ words: touching.words }), touching.blob)) b.disabled = false;
  },
  repaint: i => call(`/item/${i.id}/touch/drop`),
  keep: async (i, b) => { b.disabled = true; if (await call(`/item/${i.id}/touch/keep?n=${choice}`)) touching = null },
  leave: async i => { touching = null; if (i.touch) await call(`/item/${i.id}/touch/drop`) },
  undo: (i, b) => { b.disabled = true; return call(`/item/${i.id}/undo`) },
};
$('panel').addEventListener('click', async e => {
  const b = e.target.closest('button'), i = item(); if (!b || !i) return;
  if (b.dataset.spot) return lookAt(i.regions[b.dataset.spot]);
  if (b.dataset.do) { await ACTIONS[b.dataset.do](i, b); refresh() }
});
$('panel').addEventListener('input', e => { if (e.target.id === 'brush') brush = +e.target.value; if (e.target.id === 'words') touching.words = e.target.value });
$('panel').addEventListener('change', e => { if (e.target.id === 'brush' || e.target.id === 'words') return; if (e.target.name === 'touch') { choice = e.target.value; return render() } prefs[e.target.name] = e.target.value; remember(); render() });
$('list').addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.del) { await call(`/item/${b.dataset.del}/remove`); return refresh() }
  pick(b.dataset.id);
});
const pick = id => { picked = id; again = null; touching = null; fresh = ''; render() };
$('all').onclick = async () => { for (const i of state.items.filter(i => i.state === 'draft')) await begin(i); refresh() };
$('add').onclick = $('pick').onclick = () => $('file').click();
$('file').onchange = e => { const f = [...e.target.files]; e.target.value = ''; add(f) };
$('views').onclick = e => { const b = e.target.closest('button'); if (!b) return; const w = room(); prefs.view = b.dataset.view; remember(); x += (room() - w) / 2; canvas(item()) };
$('zin').onclick = () => zoomTo(z * 1.4); $('zout').onclick = () => zoomTo(z / 1.4); $('zfull').onclick = full; $('fit').onclick = fit;
$('peek').onpointerdown = () => peek(true); addEventListener('pointerup', () => peek(false)); addEventListener('blur', () => peek(false));
$('keys').onclick = () => $('help').showModal();
$('later').onclick = () => { hushed = $('new')._t; if (!state.update) localStorage.version = state.version; news() };
$('now').onclick = async e => { e.target.disabled = true; if (await call('/update')) { leaving = true; clearTimeout(timer); window.close() } else e.target.disabled = false };
$('folder').onclick = () => call('/folder/open');
$('change').onclick = async e => { e.target.disabled = true; await call('/folder/choose'); e.target.disabled = false; refresh() };
$('toast').querySelector('button').onclick = () => { $('toast').hidden = true };

addEventListener('keydown', e => {
  if ($('help').open) return;
  if (e.ctrlKey || e.metaKey) { if (e.code === 'KeyO') { e.preventDefault(); $('file').click() } return }
  const free = !e.target.closest('button,input');
  const step = { ArrowUp: -1, ArrowDown: 1 }[e.key];
  if (step && !e.target.closest('input')) { const n = state.items.findIndex(i => i.id === picked) + step; if (state.items[n]) { e.preventDefault(); pick(state.items[n].id); $('list').querySelector('[aria-current=true]').scrollIntoView({ block: 'nearest' }) } }
  if (!item() || e.target.closest('input[type=text]')) return;
  if (e.code === 'Space' && free) { e.preventDefault(); peek(true) }
  else if (e.code === 'KeyF') fit(); else if (e.key === '1') full(); else if (e.key === '+' || e.key === '=') zoomTo(z * 1.4); else if (e.key === '-') zoomTo(z / 1.4);
});
addEventListener('keyup', e => { if (e.code === 'Space') peek(false) });
let depth = 0;
const files = e => [...e.dataTransfer.types].includes('Files');
addEventListener('dragenter', e => { if (files(e)) { depth++; $('drop').hidden = false } });
addEventListener('dragleave', e => { if (files(e) && --depth <= 0) { depth = 0; $('drop').hidden = true } });
addEventListener('dragover', e => e.preventDefault());
addEventListener('drop', e => { e.preventDefault(); depth = 0; $('drop').hidden = true; add(e.dataTransfer.files) });
addEventListener('paste', e => { if (e.clipboardData.files.length) add(e.clipboardData.files) });
addEventListener('beforeunload', e => { if (state.items.some(i => i.state === 'work' || i.state === 'wait')) e.preventDefault() });
addEventListener('focus', () => { fresh = ''; if (state.items.length) render() });

refresh(); gpu(); setInterval(gpu, 5000);
