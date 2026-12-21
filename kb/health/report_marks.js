'use strict';
// Page script of report.html, inlined verbatim by html.py under a sha256 CSP.
// It only tags proposals in review-marks.json (File System Access API); kb-learn applies the marks.
// No network and no dynamic code. Text goes in only through textContent. Data comes from one JSON block.
var ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,7}-[1-9][0-9]{0,5}$/;
var HASH_RE = /^[0-9a-f]{64}$/;
var STAMP_RE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$/;
var MARKS_NAME = 'review-marks.json';
var MAX_MARKS = 100;
var MAX_BYTES = 64 * 1024;
var DECISIONS = ['accept', 'reject'];
var MARK_KEYS = ['id', 'decision', 'hash', 'marked_at'];

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function sameKeys(value, allowed, required) {
  var keys = Object.keys(value);
  for (var i = 0; i < keys.length; i++) {
    if (allowed.indexOf(keys[i]) < 0) return false;
  }
  for (var j = 0; j < required.length; j++) {
    if (keys.indexOf(required[j]) < 0) return false;
  }
  return true;
}

function byteLength(text) {
  return new TextEncoder().encode(text).length;
}

function emptyState() {
  return { marks: [], doneAt: null };
}

function isSpace(c) {
  return c === ' ' || c === '\n' || c === '\r' || c === '\t';
}

// Checks valid JSON text for what JSON.parse hides: a repeated key at any depth, and a version token that is not exactly 1.
function scanJson(text) {
  var stack = [];
  var i = 0;
  var n = text.length;
  while (i < n) {
    var c = text.charAt(i);
    if (c === '"') {
      var j = i + 1;
      while (j < n && text.charAt(j) !== '"') j += text.charAt(j) === '\\' ? 2 : 1;
      var literal = text.slice(i, j + 1);
      i = j + 1;
      var k = i;
      while (k < n && isSpace(text.charAt(k))) k++;
      if (text.charAt(k) !== ':' || stack.length === 0) continue;
      var key = JSON.parse(literal);
      var top = stack[stack.length - 1];
      if (top.keys[key] === true) return { ok: false, error: 'the marks file repeats a key' };
      top.keys[key] = true;
      i = k + 1;
      if (stack.length === 1 && key === 'version') {
        while (i < n && isSpace(text.charAt(i))) i++;
        var start = i;
        while (i < n && !isSpace(text.charAt(i)) && text.charAt(i) !== ',' && text.charAt(i) !== '}') i++;
        if (text.slice(start, i) !== '1') return { ok: false, error: 'the marks file version is not the integer 1' };
      }
    } else if (c === '{' || c === '[') {
      stack.push({ keys: Object.create(null) });
      i++;
    } else {
      if (c === '}' || c === ']') stack.pop();
      i++;
    }
  }
  return { ok: true };
}

// Bytes in, same refusals as text. Invalid UTF-8 and a leading BOM are refused, as marks.py does.
function parseMarkBytes(buffer) {
  if (!buffer || typeof buffer.byteLength !== 'number') return { ok: false, error: 'the marks file is not readable' };
  if (buffer.byteLength > MAX_BYTES) return { ok: false, error: 'the marks file is larger than 64 KiB' };
  var text;
  try {
    text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(buffer);
  } catch (error) {
    return { ok: false, error: 'the marks file is not valid UTF-8' };
  }
  return parseMarks(text);
}

// Returns {ok: true, state} or {ok: false, error}. An empty file is no marks.
function parseMarks(text) {
  if (typeof text !== 'string') return { ok: false, error: 'the marks file is not text' };
  if (byteLength(text) > MAX_BYTES) return { ok: false, error: 'the marks file is larger than 64 KiB' };
  if (text.charCodeAt(0) === 0xFEFF) return { ok: false, error: 'the marks file starts with a byte order mark' };
  if (/^[ \t\n\r\v\f]*$/.test(text)) return { ok: true, state: emptyState() };
  var data;
  try {
    data = JSON.parse(text);
  } catch (error) {
    return { ok: false, error: 'the marks file is not valid JSON' };
  }
  var scan = scanJson(text);
  if (!scan.ok) return scan;
  if (!isPlainObject(data)) return { ok: false, error: 'the marks file is not a JSON object' };
  if (!sameKeys(data, ['version', 'marks', 'done_at'], ['version', 'marks'])) return { ok: false, error: 'the marks file has the wrong keys' };
  if (data.version !== 1) return { ok: false, error: 'the marks file version is not 1' };
  if (!Array.isArray(data.marks)) return { ok: false, error: 'marks is not a list' };
  if (data.marks.length > MAX_MARKS) return { ok: false, error: 'the marks file has more than 100 marks' };
  var doneAt = null;
  if (Object.prototype.hasOwnProperty.call(data, 'done_at')) {
    if (typeof data.done_at !== 'string' || !STAMP_RE.test(data.done_at)) return { ok: false, error: 'done_at is malformed' };
    doneAt = data.done_at;
  }
  var seen = {};
  var marks = [];
  for (var i = 0; i < data.marks.length; i++) {
    var raw = data.marks[i];
    if (!isPlainObject(raw) || Object.keys(raw).length !== MARK_KEYS.length || !sameKeys(raw, MARK_KEYS, MARK_KEYS)) return { ok: false, error: 'a mark has the wrong keys' };
    if (typeof raw.id !== 'string' || !ID_RE.test(raw.id)) return { ok: false, error: 'a mark id is malformed' };
    if (typeof raw.decision !== 'string' || DECISIONS.indexOf(raw.decision) < 0) return { ok: false, error: 'a mark decision is not accept or reject' };
    if (typeof raw.hash !== 'string' || !HASH_RE.test(raw.hash)) return { ok: false, error: 'a mark hash is malformed' };
    if (typeof raw.marked_at !== 'string' || !STAMP_RE.test(raw.marked_at)) return { ok: false, error: 'marked_at is malformed' };
    if (Object.prototype.hasOwnProperty.call(seen, raw.id)) return { ok: false, error: 'a mark id is duplicated' };
    seen[raw.id] = true;
    marks.push({ id: raw.id, decision: raw.decision, hash: raw.hash, marked_at: raw.marked_at });
  }
  return { ok: true, state: { marks: marks, doneAt: doneAt } };
}

// True when the file now has the lastModified and size it had when it was read and validated.
function unchanged(seen, file) {
  return !!seen && !!file && seen.lastModified === file.lastModified && seen.size === file.size;
}

function stamp(date) {
  return date.toISOString().replace(/\.[0-9]{3}Z$/, 'Z');
}

// A mark replaces any earlier mark of the same id. done_at is kept.
function withMark(state, id, decision, hash, now) {
  if (!ID_RE.test(id) || DECISIONS.indexOf(decision) < 0 || !HASH_RE.test(hash)) return { ok: false, error: 'the proposal id, decision or hash is malformed' };
  var marks = state.marks.filter(function (mark) { return mark.id !== id; });
  marks.push({ id: id, decision: decision, hash: hash, marked_at: stamp(now) });
  if (marks.length > MAX_MARKS) return { ok: false, error: 'the marks file would hold more than 100 marks' };
  return { ok: true, state: { marks: marks, doneAt: state.doneAt } };
}

// Undo removes the mark and keeps done_at.
function withoutMark(state, id) {
  var marks = state.marks.filter(function (mark) { return mark.id !== id; });
  return { ok: true, state: { marks: marks, doneAt: state.doneAt } };
}

// Done sets done_at to now and keeps the marks. It needs at least one mark.
function withDone(state, now) {
  if (state.marks.length < 1) return { ok: false, error: 'there is no mark to finish' };
  return { ok: true, state: { marks: state.marks, doneAt: stamp(now) } };
}

// Key order: version, marks, done_at (left out when absent).
function serialise(state) {
  var out = {
    version: 1,
    marks: state.marks.map(function (mark) {
      return { id: mark.id, decision: mark.decision, hash: mark.hash, marked_at: mark.marked_at };
    })
  };
  if (state.doneAt) out.done_at = state.doneAt;
  var text = JSON.stringify(out, null, 2) + '\n';
  if (byteLength(text) > MAX_BYTES) return { ok: false, error: 'the marks file would be larger than 64 KiB' };
  return { ok: true, text: text };
}

// One of: none, approved: waiting for Done, rejected: waiting for Done, approved: applying..., rejected: applying...
// A mark whose hash differs from the row's hash is stale and counts as no mark.
function rowState(state, row) {
  for (var i = 0; i < state.marks.length; i++) {
    var mark = state.marks[i];
    if (mark.id !== row.id) continue;
    if (mark.hash !== row.hash) return '';
    var word = mark.decision === 'accept' ? 'approved' : 'rejected';
    return word + ': ' + (state.doneAt ? 'applying\u2026' : 'waiting for Done');
  }
  return '';
}

function parseRows(text) {
  var rows = {};
  var data;
  try {
    data = JSON.parse(text);
  } catch (error) {
    return rows;
  }
  if (!Array.isArray(data)) return rows;
  for (var i = 0; i < data.length; i++) {
    var item = data[i];
    if (!isPlainObject(item) || item.eligible !== true) continue;
    if (typeof item.id !== 'string' || !ID_RE.test(item.id) || typeof item.hash !== 'string' || !HASH_RE.test(item.hash)) continue;
    if (Object.prototype.hasOwnProperty.call(rows, item.id)) continue;
    rows[item.id] = { id: item.id, hash: item.hash };
  }
  return rows;
}

function has(map, key) {
  return Object.prototype.hasOwnProperty.call(map, key);
}

// ticks: {id: 'accept' | 'reject' | null}. null is an explicit untick. Returns a new map.
function applyTick(ticks, id, decision) {
  var out = {};
  Object.keys(ticks).forEach(function (key) { out[key] = ticks[key]; });
  out[id] = decision === 'accept' || decision === 'reject' ? decision : null;
  return out;
}

// Before any file is read an untick only forgets the tick: it must not delete a mark the user never saw in the file.
function dropTick(ticks, id) {
  var out = {};
  Object.keys(ticks).forEach(function (key) { if (key !== id) out[key] = ticks[key]; });
  return out;
}

// Ticks win over the marks of the file for the same id; a null tick removes the mark. Ids not in rows are ignored.
function mergeTicks(state, ticks, rows, now) {
  var current = { marks: state.marks, doneAt: state.doneAt };
  var ids = Object.keys(ticks);
  for (var i = 0; i < ids.length; i++) {
    var id = ids[i];
    if (!has(rows, id)) continue;
    var step = ticks[id] ? withMark(current, id, ticks[id], rows[id].hash, now) : withoutMark(current, id);
    if (!step.ok) return step;
    current = step.state;
  }
  return { ok: true, state: current };
}

// True when the file marks, changed by the ticks, leave at least one mark.
function canDone(state, ticks) {
  var count = 0;
  state.marks.forEach(function (mark) { if (!has(ticks, mark.id)) count++; });
  Object.keys(ticks).forEach(function (id) { if (ticks[id]) count++; });
  return count > 0;
}

var TEXT_TYPES = ['text', 'search', 'email', 'url', 'tel', 'password', 'number', 'date', 'datetime-local', 'month', 'week', 'time'];
var NARROW_QUERY = '(max-width: 59.99rem)';
var TAB_NAMES = ['health', 'usage', 'kb', 'reviewer', 'proposals'];

function tabFromHash(hash) {
  var name = typeof hash === 'string' ? hash.replace(/^#(tab=)?/, '') : '';
  return TAB_NAMES.indexOf(name) >= 0 ? name : null;
}

// True when the key goes to a field the user types in. A checkbox, radio or button is not one.
function inField(target) {
  if (!target) return false;
  var tag = String(target.tagName || '').toUpperCase();
  if (tag === 'INPUT' && target.name === 'tab') return false;
  var type = String(target.type || 'text').toLowerCase();
  return (tag === 'INPUT' && TEXT_TYPES.indexOf(type) >= 0) || tag === 'TEXTAREA' || tag === 'SELECT' || !!target.isContentEditable;
}

function plainKey(event) {
  return !!event && typeof event.key === 'string' && !event.ctrlKey && !event.metaKey && !event.altKey && !event.isComposing && !inField(event.target);
}

// event: {key, ctrlKey, metaKey, altKey, target}. Typing in a text field never switches tab.
function keyToTab(event) {
  if (!plainKey(event) || !/^[1-5]$/.test(event.key)) return null;
  return TAB_NAMES[Number(event.key) - 1];
}

var KEY_ACTIONS = { j: 'next', arrowright: 'next', k: 'prev', arrowleft: 'prev', a: 'accept', r: 'reject', n: 'unmarked', l: 'list' };

// True when the window is narrow in the sense of the CSS overlay rule (same media query, so a bigger browser font moves both).
function isNarrow(win) {
  if (typeof win.matchMedia === 'function') return !!win.matchMedia(NARROW_QUERY).matches;
  return win.innerWidth < 960;
}

// The Proposals-tab keys. No modifier, not in a text field, and a held key repeats only for next and previous.
// A focused radio keeps both arrows (the group moves as a unit); J and K still work there.
function keyToAction(event) {
  if (!plainKey(event) || event.shiftKey) return null;
  var name = event.key.toLowerCase();
  var target = event.target;
  if ((name === 'arrowleft' || name === 'arrowright') && target && String(target.type || '').toLowerCase() === 'radio') return null;
  var action = has(KEY_ACTIONS, name) ? KEY_ACTIONS[name] : null;
  if (event.repeat && action !== 'next' && action !== 'prev') return null;
  return action;
}

function browserName(userAgent) {
  var ua = typeof userAgent === 'string' ? userAgent : '';
  if (/Edg(e|A|iOS)?\//.test(ua)) return 'Edge';
  if (/Firefox\//.test(ua)) return 'Firefox';
  if (/OPR\//.test(ua)) return 'other';
  if (/Chromium\//.test(ua)) return 'Chromium';
  if (/Chrome\//.test(ua)) return 'Chrome';
  if (/Safari\//.test(ua)) return 'Safari';
  return 'other';
}

// One line. env: {protocol, userAgent}.
function pickerDiagnosis(env) {
  var protocol = typeof env.protocol === 'string' && /^[a-z][a-z0-9+.-]{0,15}:$/.test(env.protocol) ? env.protocol : 'other:';
  return browserName(env.userAgent) + ', ' + protocol + ', file picker missing';
}

function reasonOf(error) {
  return error && typeof error.name === 'string' && /^[A-Za-z]{1,40}$/.test(error.name) ? error.name : 'error';
}

function startPage(doc, win) {
  doc.documentElement.classList.add('js');
  var messageNode = doc.getElementById('marks-msg');
  var size = makeSizer(doc, win);
  // A new message can change the footer height, so the focus view is sized again.
  function say(text) {
    if (messageNode) messageNode.textContent = text;
    size();
  }
  try {
    startAll(doc, win, say, size);
  } catch (error) {
    var text = 'The page script failed (' + reasonOf(error) + '). Use the commands under each proposal.';
    doc.documentElement.classList.remove('js');
    var pageNode = doc.getElementById('page-msg');
    if (pageNode) {
      pageNode.classList.add('error');
      pageNode.textContent = text;
    }
    say(text);
  }
}

function startAll(doc, win, say, size) {
  function unhide(nodes) {
    for (var i = 0; i < nodes.length; i++) nodes[i].hidden = false;
  }
  var early = [doc.getElementById('proposal-list'), doc.getElementById('proposal-filter'), doc.getElementById('focus-nav')];
  for (var e = 0; e < early.length; e++) if (early[e]) early[e].hidden = false;
  unhide(doc.querySelectorAll('[data-mark-row]'));
  startTabs(doc, win, size);
  var view = startProposals(doc, win, size);
  startMarks(doc, win, say, size, view);
  doc.addEventListener('keydown', function (event) {
    var tab = doc.getElementById('tab-proposals');
    var action = tab && tab.checked ? keyToAction(event) : null;
    if (!action) return;
    if (typeof event.preventDefault === 'function') event.preventDefault();
    if (action === 'next') view.go(1);
    else if (action === 'prev') view.go(-1);
    else if (action === 'unmarked') view.unmarked();
    else if (action === 'list') view.drawer();
    else if (view.toggle) view.toggle(action);
  });
  size();
  var barNode = doc.getElementById('marks-bar');
  if (barNode && typeof win.ResizeObserver === 'function') {
    new win.ResizeObserver(function () { size(); }).observe(barNode);
  }
  if (typeof win.addEventListener === 'function') {
    win.addEventListener('resize', size);
    win.addEventListener('load', size);
  }
}

// The focus view fills the window below its top edge and above the sticky footer. Does nothing when it cannot measure.
function makeSizer(doc, win) {
  return function sizeMasterDetail() {
    var tab = doc.getElementById('tab-proposals');
    var box = typeof doc.querySelector === 'function' ? doc.querySelector('.master-detail') : null;
    if (!tab || !tab.checked || !box || typeof box.getBoundingClientRect !== 'function' || typeof win.innerHeight !== 'number') return;
    var footer = doc.getElementById('marks-bar');
    var footerHeight = footer && !footer.hidden && typeof footer.getBoundingClientRect === 'function' ? footer.getBoundingClientRect().height : 0;
    var boxRect = box.getBoundingClientRect();
    var top = boxRect.top + (win.scrollY || 0);
    var gap = 4;
    if (footerHeight > 0) {
      var boxBottom = typeof boxRect.bottom === 'number' ? boxRect.bottom : boxRect.top + boxRect.height;
      var footerTop = footer.getBoundingClientRect().top;
      if (typeof boxBottom === 'number' && typeof footerTop === 'number' && boxBottom === boxBottom && footerTop === footerTop) gap = Math.max(0, footerTop - boxBottom);
    }
    var height = Math.max(240, Math.floor(win.innerHeight - top - footerHeight - gap));
    doc.documentElement.style.setProperty('--md-h', height + 'px');
  };
}

function startTabs(doc, win, size) {
  var radios = doc.querySelectorAll('input[name=tab]');
  function show(name) {
    var radio = doc.getElementById('tab-' + name);
    if (radio) radio.checked = true;
    size();
  }
  var startHash = win.location && win.location.hash;
  var initial = tabFromHash(startHash);
  if (initial) {
    show(initial);
    // The form #tab=<name> matches no id, so the browser does not scroll. A legacy bare #<name> matches a section id and does.
    if (typeof startHash === 'string' && startHash.indexOf('#tab=') !== 0 && typeof win.scrollTo === 'function') {
      try { win.scrollTo(0, 0); } catch (error) { /* the tab bar may stay out of view */ }
    }
  }
  for (var i = 0; i < radios.length; i++) {
    radios[i].addEventListener('change', function (event) {
      var id = event.currentTarget.id || '';
      var name = id.indexOf('tab-') === 0 ? id.slice(4) : '';
      if (!tabFromHash(name)) return;
      size();
      try {
        win.history.replaceState(null, '', '#tab=' + name);
      } catch (error) {
        try { win.location.hash = 'tab=' + name; } catch (inner) { return; }
      }
    });
  }
  doc.addEventListener('keydown', function (event) {
    var name = keyToTab(event);
    if (!name) return;
    show(name);
    var radio = doc.getElementById('tab-' + name);
    if (radio && typeof radio.dispatchEvent === 'function' && typeof win.Event === 'function') radio.dispatchEvent(new win.Event('change', { bubbles: true }));
  });
  if (typeof win.addEventListener === 'function') {
    win.addEventListener('hashchange', function () {
      var name = tabFromHash(win.location.hash);
      if (name) show(name);
    });
  }
}

// One proposal at a time. Returns what the keys and startMarks use: go, unmarked, drawer, update and markId.
function startProposals(doc, win, size) {
  var box = doc.querySelector('.master-detail');
  var details = doc.querySelector('.proposal-details');
  var items = doc.querySelectorAll('li[data-proposal-index]');
  var articles = doc.querySelectorAll('article[data-proposal-index]');
  var picks = doc.querySelectorAll('input[name=proposal-pick]');
  var filters = doc.querySelectorAll('input[name=proposal-filter]');
  var empty = doc.getElementById('proposal-empty');
  var progress = doc.getElementById('focus-progress');
  var text = doc.getElementById('focus-text');
  var listButton = doc.getElementById('focus-list');
  var selected = null;
  var view = {};

  function indexOf(item) { return item.getAttribute('data-proposal-index'); }

  function visible() { return Array.prototype.filter.call(items, function (item) { return !item.hidden; }); }

  function position(list) {
    for (var i = 0; i < list.length; i++) if (indexOf(list[i]) === selected) return i;
    return -1;
  }

  view.update = function (note) {
    var list = visible();
    var at = position(list) + 1;
    var markable = 0;
    var marked = 0;
    for (var i = 0; i < list.length; i++) {
      if (!list[i].getAttribute('data-mark-id')) continue;
      markable++;
      if (list[i].dataset && list[i].dataset.mark) marked++;
    }
    if (progress) {
      progress.max = Math.max(list.length, 1);
      progress.value = at;
    }
    if (text) text.textContent = list.length ? at + ' of ' + list.length + ' \u00b7 ' + markable + ' markable \u00b7 ' + marked + ' marked' + (note ? ' \u00b7 ' + note : '') : 'No proposals';
    size();
  };

  view.markId = function () {
    var list = visible();
    var at = position(list);
    return at < 0 ? null : list[at].getAttribute('data-mark-id');
  };

  function reveal() {
    if (!box || !box.classList.contains('drawer-open')) return;
    for (var i = 0; i < items.length; i++) {
      if (indexOf(items[i]) === selected && typeof items[i].scrollIntoView === 'function') items[i].scrollIntoView({ block: 'nearest' });
    }
  }

  function select(index) {
    if (index !== selected && details) details.scrollTop = 0;
    selected = index;
    var i;
    for (i = 0; i < articles.length; i++) {
      if (articles[i].getAttribute('data-proposal-index') === index) articles[i].classList.add('selected');
      else articles[i].classList.remove('selected');
    }
    for (i = 0; i < picks.length; i++) picks[i].checked = picks[i].value === index;
    reveal();
    view.update();
  }

  // Wraps at both ends, so no button is ever dead.
  view.go = function (step) {
    var list = visible();
    if (list.length) select(indexOf(list[(position(list) + step + list.length) % list.length]));
  };

  view.unmarked = function () {
    var list = visible();
    var at = position(list);
    for (var i = 1; i <= list.length; i++) {
      var item = list[(at + i) % list.length];
      if (!item.getAttribute('data-mark-id') || (item.dataset && item.dataset.mark)) continue;
      select(indexOf(item));
      return;
    }
    view.update('nothing left to mark here');
  };

  view.drawer = function (open) {
    if (!box) return;
    if (open === undefined) open = !box.classList.contains('drawer-open');
    if (open) box.classList.add('drawer-open');
    else box.classList.remove('drawer-open');
    if (listButton) listButton.setAttribute('aria-expanded', open ? 'true' : 'false');
    reveal();
  };

  function applyFilter() {
    var value = 'all';
    for (var i = 0; i < filters.length; i++) if (filters[i].checked) value = filters[i].value;
    var keep = false;
    for (var j = 0; j < items.length; j++) {
      items[j].hidden = !(value === 'all' || items[j].getAttribute('data-source') === value);
      if (!items[j].hidden && indexOf(items[j]) === selected) keep = true;
    }
    var list = visible();
    if (!keep) select(list.length ? indexOf(list[0]) : null);
    else view.update();
    if (empty) empty.hidden = list.length > 0;
  }

  function wire(id, work) {
    var node = doc.getElementById(id);
    if (node) node.addEventListener('click', work);
  }
  wire('focus-prev', function () { view.go(-1); });
  wire('focus-next', function () { view.go(1); });
  wire('focus-unmarked', view.unmarked);
  wire('focus-list', function () { view.drawer(); });
  // A click on a list row, also on the shown one. A narrow window closes the drawer, which covers the proposal there.
  for (var p = 0; p < picks.length; p++) {
    picks[p].addEventListener('click', function (event) {
      select(event.currentTarget.value);
      if (isNarrow(win)) view.drawer(false);
    });
  }
  for (var f = 0; f < filters.length; f++) filters[f].addEventListener('change', applyFilter);
  applyFilter();
  return view;
}

function startMarks(doc, win, say, size, focus) {
  var dataNode = doc.getElementById('marks-data');
  var bar = doc.getElementById('marks-bar');
  if (!dataNode || !bar) return;
  var rows = parseRows(dataNode.textContent);
  var pick = doc.getElementById('marks-pick');
  var done = doc.getElementById('marks-done');
  var fallback = doc.getElementById('marks-fallback');
  var boxes = doc.querySelectorAll('input[type=checkbox][data-mark-id]');
  var stateNodes = doc.querySelectorAll('[data-mark-state]');
  var markItems = doc.querySelectorAll('li[data-mark-id]');
  var hasPicker = typeof win.showOpenFilePicker === 'function';
  var handle = null;
  var writeGranted = false;
  var fileSeen = false;
  var state = emptyState();
  var ticks = {};
  var queue = Promise.resolve();

  function view() {
    var merged = mergeTicks(state, ticks, rows, new Date());
    return merged.ok ? merged.state : state;
  }

  function decisionOf(current, id) {
    for (var i = 0; i < current.marks.length; i++) {
      if (current.marks[i].id === id) return current.marks[i].hash === rows[id].hash ? current.marks[i].decision : null;
    }
    return null;
  }

  function refresh() {
    var current = view();
    var i;
    for (i = 0; i < boxes.length; i++) {
      var id = boxes[i].getAttribute('data-mark-id');
      boxes[i].checked = has(rows, id) && decisionOf(current, id) === boxes[i].getAttribute('data-mark-decision');
    }
    for (i = 0; i < markItems.length; i++) {
      var itemId = markItems[i].getAttribute('data-mark-id');
      if (markItems[i].dataset) markItems[i].dataset.mark = has(rows, itemId) ? decisionOf(current, itemId) || '' : '';
    }
    for (i = 0; i < stateNodes.length; i++) {
      var rowId = stateNodes[i].getAttribute('data-mark-state');
      stateNodes[i].textContent = has(rows, rowId) ? rowState(current, rows[rowId]) : '';
    }
    focus.update();
    return current;
  }

  function enqueue(work) {
    queue = queue.then(work, work).catch(function (error) { say('not saved: ' + reasonOf(error)); });
    return queue;
  }

  async function grantNow(target) {
    var options = { mode: 'readwrite' };
    try {
      if (typeof target.queryPermission === 'function' && await target.queryPermission(options) === 'granted') return true;
      if (typeof target.requestPermission === 'function') return await target.requestPermission(options) === 'granted';
    } catch (error) { /* not granted */ }
    return false;
  }

  // Called first in a click or change handler, while the user activation lasts. The promise never rejects.
  function askWrite() {
    if (!handle || writeGranted || typeof handle.requestPermission !== 'function') return null;
    try {
      return handle.requestPermission({ mode: 'readwrite' }).then(function (answer) { return answer === 'granted'; }, function () { return false; });
    } catch (error) {
      return null;
    }
  }

  async function ensureWrite(asked) {
    if (writeGranted) return true;
    var ok = asked ? await asked : false;
    if (!ok && typeof handle.queryPermission === 'function') {
      try { ok = await handle.queryPermission({ mode: 'readwrite' }) === 'granted'; } catch (error) { ok = false; }
    }
    writeGranted = ok;
    return ok;
  }

  async function readFile(file) {
    if (file.size > MAX_BYTES) return { ok: false, error: 'the marks file is larger than 64 KiB' };
    var parsed = parseMarkBytes(await file.arrayBuffer());
    parsed.seen = { lastModified: file.lastModified, size: file.size };
    return parsed;
  }

  // Re-read just before the write; when the file changed meanwhile, read it again. Never writes over a bad file.
  async function save(finish, asked) {
    if (!handle) return;
    if (!await ensureWrite(asked)) {
      say('not saved: the browser did not give write access to the file. Your ticks are kept.');
      return;
    }
    var snapshot = ticks;
    for (var attempt = 0; attempt < 3; attempt++) {
      var read = await readFile(await handle.getFile());
      if (!read.ok) {
        say('not saved: ' + read.error + '. The file was not changed.');
        return;
      }
      var merged = mergeTicks(read.state, snapshot, rows, new Date());
      if (merged.ok && finish && merged.state.marks.length < 1) {
        say('Nothing is marked yet: tick at least one Approve or Reject, then press Done. Nothing was written.');
        return;
      }
      if (merged.ok && finish) merged = withDone(merged.state, new Date());
      if (!merged.ok) {
        say('not saved: ' + merged.error);
        return;
      }
      var out = serialise(merged.state);
      if (!out.ok) {
        say('not saved: ' + out.error);
        return;
      }
      if (!unchanged(read.seen, await handle.getFile())) continue;
      var writable = await handle.createWritable();
      try {
        await writable.write(out.text);
        await writable.close();
      } catch (error) {
        try {
          if (typeof writable.abort === 'function') await writable.abort();
        } catch (inner) { /* the write already failed */ }
        throw error;
      }
      state = merged.state;
      var rest = {};
      Object.keys(ticks).forEach(function (id) { if (!has(snapshot, id) || ticks[id] !== snapshot[id]) rest[id] = ticks[id]; });
      ticks = rest;
      var count = refresh().marks.length;
      say(finish ? 'Done: ' + count + ' marked. kb-learn applies them next.' : 'Saved. ' + count + ' marked.');
      return;
    }
    say('not saved: review-marks.json keeps changing, tick again');
  }

  // Validate a candidate file (name, size, content). Returns {ok, state} or {ok: false, error}.
  async function check(file, name) {
    if (name !== MARKS_NAME) return { ok: false, error: 'the file must be named exactly ' + MARKS_NAME };
    return await readFile(file);
  }

  async function adopt(chosen) {
    var read = await check(await chosen.getFile(), chosen.name);
    if (!read.ok) {
      say('Refused, nothing was written: ' + read.error + '.');
      return false;
    }
    handle = chosen;
    fileSeen = true;
    state = read.state;
    writeGranted = await grantNow(chosen);
    refresh();
    return true;
  }

  // The picker call is the first thing in the click handler, so it still has the click's user activation.
  function pickThen(afterPick) {
    var opened = win.showOpenFilePicker({ multiple: false });
    return enqueue(async function () {
      var chosen;
      try {
        chosen = await opened;
      } catch (error) {
        say(reasonOf(error) === 'AbortError' ? 'No file picked.' : 'Could not open the picker: ' + reasonOf(error));
        return;
      }
      if (!chosen || !chosen[0] || !await adopt(chosen[0])) return;
      if (!writeGranted) {
        say('Read ' + MARKS_NAME + '. Write access not granted yet: tick a box or press Done to grant it.');
        return;
      }
      if (afterPick === 'done' || Object.keys(ticks).length > 0) await save(afterPick === 'done');
      else say('Using ' + MARKS_NAME + '. ' + state.marks.length + ' marked.');
    });
  }

  function finishNeeds() {
    if (canDone(state, ticks)) return true;
    say('Tick at least one Approve or Reject first.');
    return false;
  }

  function onTick(box, asked) {
    var id = box.getAttribute('data-mark-id');
    var decision = box.getAttribute('data-mark-decision');
    if (!has(rows, id)) {
      box.checked = false;
      return;
    }
    var before = decisionOf(view(), id);
    var next = box.checked ? decision : (before === decision ? null : before);
    if (next === before) {
      refresh();
      return;
    }
    var candidate = next === null && !fileSeen ? dropTick(ticks, id) : applyTick(ticks, id, next);
    var test = mergeTicks(state, candidate, rows, new Date());
    if (!test.ok) {
      refresh();
      say('Not marked: ' + test.error + '.');
      return;
    }
    ticks = candidate;
    var count = refresh().marks.length;
    if (!handle && hasPicker) say(count + ' marked, not saved yet. Pick ' + MARKS_NAME + ' to save.');
    else if (!handle) say(count + ' marked. Load ' + MARKS_NAME + ' if it exists, then Download and save it over the path below.');
    else enqueue(function () { return save(false, asked); });
  }

  // The permission request comes first, while the click or key still has the user activation.
  function tickBox(box) {
    var asked = askWrite();
    onTick(box, asked);
  }

  for (var b = 0; b < boxes.length; b++) boxes[b].addEventListener('change', function (event) { tickBox(event.currentTarget); });

  // The A and R keys: flip that box of the shown proposal. Nothing happens when it is not markable.
  focus.toggle = function (decision) {
    var id = focus.markId();
    if (!id || !has(rows, id)) return;
    for (var i = 0; i < boxes.length; i++) {
      if (boxes[i].getAttribute('data-mark-id') !== id || boxes[i].getAttribute('data-mark-decision') !== decision) continue;
      boxes[i].checked = !boxes[i].checked;
      tickBox(boxes[i]);
      return;
    }
  };

  refresh();
  if (hasPicker) {
    if (fallback) fallback.hidden = true;
    pick.hidden = false;
    pick.addEventListener('click', function () { pickThen('pick'); });
    done.addEventListener('click', function () {
      if (!handle) {
        pickThen('done');
        return;
      }
      var asked = askWrite();
      if (finishNeeds()) enqueue(function () { return save(true, asked); });
    });
    bar.hidden = false;
    say('Pick ' + MARKS_NAME + ' to save your ticks, or tick now and pick later.');
    return;
  }

  // No picker: Load reads the file, ticks win over it, Download hands the result back. Nothing is written here.
  pick.hidden = true;
  if (fallback) fallback.hidden = false;
  size();
  var diagnosis = doc.getElementById('marks-diagnosis');
  if (diagnosis) diagnosis.textContent = pickerDiagnosis({ protocol: win.location && win.location.protocol, userAgent: win.navigator && win.navigator.userAgent });
  var load = doc.getElementById('marks-load');
  var download = doc.getElementById('marks-download');
  if (load) {
    load.addEventListener('change', function () {
      var file = load.files && load.files[0];
      if (!file) return;
      enqueue(async function () {
        var read = await check(file, file.name);
        if (!read.ok) {
          say('Refused: ' + read.error + '.');
          return;
        }
        state = read.state;
        fileSeen = true;
        say('Loaded ' + MARKS_NAME + ': ' + refresh().marks.length + ' marked. Your ticks win over it.');
      });
    });
  }
  done.addEventListener('click', function () {
    if (!finishNeeds()) return;
    var merged = mergeTicks(state, ticks, rows, new Date());
    var finished = merged.ok ? withDone(merged.state, new Date()) : merged;
    if (!finished.ok) {
      say('Not done: ' + finished.error + '.');
      return;
    }
    state = finished.state;
    ticks = {};
    refresh();
    say('Done is set in this page only. Press Download and save the file over the path shown below.');
  });
  if (download) {
    download.addEventListener('click', function () {
      var merged = mergeTicks(state, ticks, rows, new Date());
      var out = merged.ok ? serialise(merged.state) : merged;
      if (!out.ok) {
        say('Not downloaded: ' + out.error + '.');
        return;
      }
      var url = win.URL.createObjectURL(new win.Blob([out.text], { type: 'application/json' }));
      var link = doc.createElement('a');
      link.href = url;
      link.download = MARKS_NAME;
      if (doc.body) doc.body.appendChild(link);
      link.click();
      if (link.parentNode) link.parentNode.removeChild(link);
      win.setTimeout(function () { win.URL.revokeObjectURL(url); }, 10000);
      say('Downloaded ' + MARKS_NAME + '. Save it over the path shown below.');
    });
  }
  bar.hidden = false;
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { parseMarks: parseMarks, parseMarkBytes: parseMarkBytes, withMark: withMark, withoutMark: withoutMark, withDone: withDone, serialise: serialise, unchanged: unchanged, rowState: rowState, parseRows: parseRows, emptyState: emptyState, startPage: startPage, applyTick: applyTick, mergeTicks: mergeTicks, canDone: canDone, tabFromHash: tabFromHash, keyToTab: keyToTab, keyToAction: keyToAction, browserName: browserName, pickerDiagnosis: pickerDiagnosis };
}
if (typeof document !== 'undefined' && typeof window !== 'undefined') {
  startPage(document, window);
}
