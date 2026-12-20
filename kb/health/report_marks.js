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

// Returns {ok: true, state} or {ok: false, error}. An empty file is no marks.
function parseMarks(text) {
  if (typeof text !== 'string') return { ok: false, error: 'the marks file is not text' };
  if (byteLength(text) > MAX_BYTES) return { ok: false, error: 'the marks file is larger than 64 KiB' };
  if (text.trim() === '') return { ok: true, state: emptyState() };
  var data;
  try {
    data = JSON.parse(text);
  } catch (error) {
    return { ok: false, error: 'the marks file is not valid JSON' };
  }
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

function startPage(doc, win) {
  var dataNode = doc.getElementById('marks-data');
  var bar = doc.getElementById('marks-bar');
  if (!dataNode || !bar) return;
  var rows = parseRows(dataNode.textContent);
  var message = doc.getElementById('marks-msg');
  var pick = doc.getElementById('marks-pick');
  var done = doc.getElementById('marks-done');
  var rowBars = doc.querySelectorAll('[data-mark-row]');
  var rowButtons = doc.querySelectorAll('[data-mark-action]');
  var stateNodes = doc.querySelectorAll('[data-mark-state]');
  var handle = null;
  var state = emptyState();
  var busy = false;

  function say(text) {
    message.textContent = text;
  }

  function refresh() {
    var i;
    for (i = 0; i < stateNodes.length; i++) {
      var id = stateNodes[i].getAttribute('data-mark-state');
      stateNodes[i].textContent = Object.prototype.hasOwnProperty.call(rows, id) ? rowState(state, rows[id]) : '';
    }
    for (i = 0; i < rowButtons.length; i++) rowButtons[i].disabled = !handle || busy;
    done.disabled = !handle || busy || state.marks.length < 1;
  }

  function reveal() {
    bar.hidden = false;
    for (var i = 0; i < rowBars.length; i++) rowBars[i].hidden = false;
  }

  if (typeof win.showOpenFilePicker !== 'function') {
    reveal();
    pick.disabled = true;
    say('Marking needs a Chromium browser (Chrome, Edge); use the pane or `kb-learn review accept -- <id>`');
    refresh();
    return;
  }

  reveal();
  refresh();

  async function allowed(target) {
    var options = { mode: 'readwrite' };
    if (typeof target.queryPermission === 'function' && await target.queryPermission(options) === 'granted') return true;
    if (typeof target.requestPermission !== 'function') return false;
    return await target.requestPermission(options) === 'granted';
  }

  async function readFresh() {
    var file = await handle.getFile();
    if (file.size > MAX_BYTES) return { ok: false, error: 'the marks file is larger than 64 KiB' };
    var parsed = parseMarks(await file.text());
    parsed.seen = { lastModified: file.lastModified, size: file.size };
    return parsed;
  }

  async function guarded(work) {
    if (busy) return;
    busy = true;
    refresh();
    try {
      await work();
    } catch (error) {
      if (!error || error.name !== 'AbortError') say('Could not use the marks file: ' + (error && error.name ? error.name : 'error'));
    }
    busy = false;
    refresh();
  }

  async function adopt(chosen) {
    if (!chosen || chosen.name !== MARKS_NAME) {
      say('Refused: the file must be named exactly ' + MARKS_NAME + ', and it lives next to this report.html.');
      return;
    }
    if (!await allowed(chosen)) {
      say('Refused: the browser did not give read and write access to the file.');
      return;
    }
    var previous = handle;
    handle = chosen;
    var read = await readFresh();
    if (!read.ok) {
      handle = previous;
      state = emptyState();
      say('Refused, the file was not changed: ' + read.error + '.');
      return;
    }
    state = read.state;
    say('Using ' + MARKS_NAME + '. Mark proposals, then press Done reviewing.');
  }

  // Read fresh, validate, change, write back. A bad file is never overwritten.
  async function change(make) {
    if (!handle) {
      say('Pick review-marks.json first.');
      return;
    }
    if (!await allowed(handle)) {
      say('Refused: the browser did not give read and write access to the file.');
      return;
    }
    var read = await readFresh();
    if (!read.ok) {
      say('Refused, the file was not changed: ' + read.error + '.');
      return;
    }
    state = read.state;
    var next = make(state);
    if (!next.ok) {
      say('Refused, the file was not changed: ' + next.error + '.');
      return;
    }
    var out = serialise(next.state);
    if (!out.ok) {
      say('Refused, the file was not changed: ' + out.error + '.');
      return;
    }
    var again = await handle.getFile();
    if (!unchanged(read.seen, again)) {
      say('review-marks.json changed; press again');
      return;
    }
    var writable = await handle.createWritable();
    await writable.write(out.text);
    await writable.close();
    state = next.state;
    say('Saved.');
  }

  pick.addEventListener('click', function () {
    guarded(async function () {
      var chosen = await win.showOpenFilePicker({ multiple: false });
      await adopt(chosen[0]);
    });
  });

  done.addEventListener('click', function () {
    guarded(function () {
      return change(function (current) { return withDone(current, new Date()); });
    });
  });

  for (var i = 0; i < rowButtons.length; i++) {
    rowButtons[i].addEventListener('click', function (event) {
      var button = event.currentTarget;
      var id = button.getAttribute('data-mark-id');
      var action = button.getAttribute('data-mark-action');
      if (!Object.prototype.hasOwnProperty.call(rows, id)) return;
      var row = rows[id];
      guarded(function () {
        if (action === 'undo') return change(function (current) { return withoutMark(current, row.id); });
        if (action !== 'accept' && action !== 'reject') return Promise.resolve();
        return change(function (current) { return withMark(current, row.id, action, row.hash, new Date()); });
      });
    });
  }
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { parseMarks: parseMarks, withMark: withMark, withoutMark: withoutMark, withDone: withDone, serialise: serialise, unchanged: unchanged, rowState: rowState, parseRows: parseRows, emptyState: emptyState };
}
if (typeof document !== 'undefined' && typeof window !== 'undefined') {
  startPage(document, window);
}
