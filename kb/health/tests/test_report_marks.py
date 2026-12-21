"""Tests for kb/health/report_marks.js: pure logic and the page behaviour over a fake DOM, run with node."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "learn"))
from health import html  # noqa: E402

H1, H2 = "a" * 64, "b" * 64
STAMP = "2026-01-02T03:04:05Z"
NOW = "2026-03-04T05:06:07Z"

PRELUDE = r"""
const logic = require(process.argv[2]);
const now = new Date('2026-03-04T05:06:07.891Z');
const H1 = 'a'.repeat(64), H2 = 'b'.repeat(64);
const STAMP = '2026-01-02T03:04:05Z';
const results = {};
const out = (key, value) => { results[key] = value; };
const settle = async () => { for (let i = 0; i < 30; i++) await new Promise((r) => setImmediate(r)); };
const bytesOf = (t) => { const b = new TextEncoder().encode(t); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength); };
const marksJson = (marks, extra) => JSON.stringify(Object.assign({version: 1, marks}, extra || {}));
const mk = (id, decision, hash) => ({id, decision, hash: hash || H1, marked_at: STAMP});

class El {
  constructor(attrs, hidden) {
    this.attrs = attrs || {};
    this.hidden = !!hidden;
    this.disabled = false;
    this.checked = false;
    this.textContent = '';
    this.value = this.attrs.value;
    this.id = this.attrs.id;
    this.name = this.attrs.name;
    this.tagName = (this.attrs.tag || 'DIV').toUpperCase();
    this.listeners = {};
    this.classes = new Set(this.attrs.cls || []);
    const set = this.classes;
    this.classList = {add: (c) => set.add(c), remove: (c) => set.delete(c), contains: (c) => set.has(c)};
    this.clicks = 0;
    this.dataset = {};
    this.scrolled = [];
    this.style = {props: {}, setProperty(k, v) { this.props[k] = v; }};
    this.rect = this.attrs.rect || {top: 0, height: 0};
  }
  scrollIntoView(o) { this.scrolled.push(o); }
  setAttribute(name, value) { this.attrs[name] = value; }
  getBoundingClientRect() { return this.rect; }
  getAttribute(name) { return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  emit(type, extra) {
    const event = Object.assign({currentTarget: this, target: this, type, prevented: 0, preventDefault() { this.prevented++; }}, extra || {});
    (this.listeners[type] || []).forEach((fn) => fn(event));
    return event;
  }
  click() { this.clicks++; this.emit('click'); }
  tick(value) { this.checked = value; this.emit('change'); }
}

function makeDoc(opts) {
  opts = opts || {};
  const ids = {};
  const all = [];
  const add = (el, key) => { all.push(el); if (key) ids[key] = el; return el; };
  const doc = new El({});
  doc.documentElement = new El({});
  doc.body = new El({});
  doc.body.appendChild = (n) => { n.parentNode = doc.body; };
  doc.body.removeChild = (n) => { n.parentNode = null; };
  doc.anchors = [];
  add(new El({}), 'page-msg');
  doc.createElement = (tag) => { const a = new El({tag}); a.parentNode = null; doc.anchors.push(a); return a; };
  const rowsData = opts.rows || [{id: 'm1-1', hash: H1, eligible: true}, {id: 'm1-2', hash: H1, eligible: true}, {id: 'm1-3', hash: H1, eligible: false}];
  add(new El({}), 'marks-data').textContent = JSON.stringify(rowsData);
  if (opts.noBar) {} else {
    ['marks-bar', 'marks-fallback'].forEach((k) => add(new El({}, true), k));
    ['marks-msg', 'marks-diagnosis'].forEach((k) => add(new El({}), k));
    ['marks-pick', 'marks-done', 'marks-download'].forEach((k) => add(new El({tag: 'button'}), k));
    add(new El({tag: 'input', type: 'file'}), 'marks-load');
  }
  add(new El({}, true), 'proposal-empty');
  add(new El({}, true), 'proposal-list');
  add(new El({}, true), 'proposal-filter');
  add(new El({}, true), 'focus-nav');
  ['focus-prev', 'focus-next', 'focus-unmarked', 'focus-list'].forEach((k) => add(new El({tag: 'button', id: k}), k));
  add(new El({tag: 'progress'}), 'focus-progress');
  add(new El({}), 'focus-text');
  const tabs = ['health', 'usage', 'kb', 'reviewer', 'proposals'].map((n) => add(new El({tag: 'input', id: 'tab-' + n, name: 'tab'}), 'tab-' + n));
  let activeTab = null;
  tabs.forEach((t) => Object.defineProperty(t, 'checked', {get: () => activeTab === t, set: (v) => { if (v) activeTab = t; }}));
  const rowEls = [], boxes = [], states = [], lis = [], arts = [], picks = [], filters = [];
  const sources = ['session', 'monitor', 'other'];
  sources.forEach((src, k) => {
    const liAttrs = {tag: 'li', 'data-proposal-index': String(k), 'data-source': src};
    if (k < 2) liAttrs['data-mark-id'] = 'm1-' + (k + 1);
    lis.push(add(new El(liAttrs)));
    arts.push(add(new El({tag: 'article', 'data-proposal-index': String(k), 'data-source': src})));
    picks.push(add(new El({tag: 'input', name: 'proposal-pick', value: String(k)})));
  });
  ['all', 'session', 'monitor'].forEach((v) => { const f = add(new El({tag: 'input', name: 'proposal-filter', value: v})); f.checked = v === 'all'; filters.push(f); });
  ['m1-1', 'm1-2', 'm9-9'].forEach((id) => {
    rowEls.push(add(new El({'data-mark-row': id}, true)));
    ['accept', 'reject'].forEach((d) => boxes.push(add(new El({tag: 'input', 'data-mark-id': id, 'data-mark-decision': d}))));
    ['accept', 'reject'].forEach((d) => boxes.push(add(new El({tag: 'input', 'data-mark-id': id, 'data-mark-decision': d, where: 'list'}))));
    states.push(add(new El({'data-mark-state': id})));
  });
  const lists = {
    '[data-mark-row]': rowEls, 'input[type=checkbox][data-mark-id]': boxes, '[data-mark-state]': states,
    'li[data-proposal-index]': lis, 'article[data-proposal-index]': arts, 'input[name=proposal-pick]': picks,
    'input[name=proposal-filter]': filters, 'input[name=tab]': tabs, 'li[data-mark-id]': lis.filter((l) => l.attrs['data-mark-id']),
  };
  const detail = add(new El({rect: {top: 300, height: 0}}));
  const footer = ids['marks-bar'];
  if (footer) footer.rect = {top: 0, height: 60};
  const details = add(new El({}));
  details.scrollTop = 50;
  ids.details = details;
  doc.querySelector = (sel) => (sel === '.master-detail' ? detail : (sel === '.proposal-details' ? details : null));
  doc.querySelectorAll = (sel) => { if (!lists[sel]) throw new Error('unexpected selector ' + sel); return lists[sel]; };
  doc.getElementById = (id) => ids[id] || null;
  const win = {
    innerHeight: opts.innerHeight || 900,
    innerWidth: opts.innerWidth || 1600,
    scrollY: 0,
    location: {hash: opts.hash || '', protocol: 'file:'},
    navigator: {userAgent: opts.ua || 'Mozilla/5.0 Chrome/120.0 Safari/537.36'},
    history: {calls: [], replaceState(a, b, c) { this.calls.push(c); }},
    addEventListener() {},
    setTimeout: (fn) => 0,
    scrolls: [],
    scrollTo(x, y) { this.scrolls.push([x, y]); },
    Blob: class { constructor(parts) { this.parts = parts; } },
    URL: {made: [], revoked: [], createObjectURL(b) { this.made.push(b); return 'blob:x'; }, revokeObjectURL(u) { this.revoked.push(u); }},
  };
  if (typeof opts.narrow === 'boolean') win.matchMedia = (query) => { win.queries.push(query); return {matches: opts.narrow, media: query}; };
  win.queries = [];
  if (opts.picker) win.showOpenFilePicker = opts.picker;
  if (opts.observer) win.ResizeObserver = class { constructor(fn) { this.fn = fn; opts.observer.push(this); } observe(n) { this.node = n; } };
  const everything = all.concat([doc, doc.documentElement, doc.body]);
  tabs.forEach((t) => { if (opts.tab === t.id) t.checked = true; });
  return {doc, win, detail, ids, boxes, states, rowEls, lis, arts, picks, filters, tabs, all: everything};
}

function makeHandle(name, text, hooks) {
  hooks = hooks || {};
  const h = {name, text, lastModified: 1, writes: [], getCalls: 0, perm: 'granted', reqPerm: null, log: [], aborts: 0, raw: null};
  h.getFile = async () => {
    h.getCalls++;
    if (hooks.onGet) hooks.onGet(h);
    const buf = h.raw ? h.raw.buffer.slice(h.raw.byteOffset, h.raw.byteOffset + h.raw.byteLength) : bytesOf(h.text);
    return {size: buf.byteLength, lastModified: h.lastModified, arrayBuffer: async () => buf, name};
  };
  h.createWritable = async () => {
    if (hooks.failWrite) throw Object.assign(new Error('x'), {name: 'NotAllowedError'});
    let pending = '';
    return {
      write: async (t) => { h.log.push('write'); if (hooks.failWriteCall) throw Object.assign(new Error('x'), {name: 'QuotaExceededError'}); pending = t; },
      close: async () => { h.text = pending; h.lastModified++; h.writes.push(pending); },
      abort: async () => { h.aborts++; },
    };
  };
  h.queryPermission = async () => h.perm;
  h.requestPermission = async () => { h.log.push('request'); return h.reqPerm || h.perm; };
  return h;
}

function start(opts) {
  const page = makeDoc(opts);
  logic.startPage(page.doc, page.win);
  page.box = (id, d) => page.boxes.find((b) => b.attrs['data-mark-id'] === id && b.attrs['data-mark-decision'] === d && !b.attrs.where);
  page.listBox = (id, d) => page.boxes.find((b) => b.attrs['data-mark-id'] === id && b.attrs['data-mark-decision'] === d && b.attrs.where === 'list');
  page.msg = () => page.ids['marks-msg'].textContent;
  page.selected = () => page.arts.map((a, i) => a.classList.contains('selected') ? i : -1).filter((i) => i >= 0);
  page.key = (key, extra) => page.doc.emit('keydown', Object.assign({key, target: page.doc.body}, extra || {}));
  page.text = () => page.ids['focus-text'].textContent;
  return page;
}
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ReportMarksTestCase(unittest.TestCase):
    def run_js(self, body):
        with tempfile.TemporaryDirectory() as directory:
            driver = os.path.join(directory, "driver.js")
            with open(driver, "w") as handle:
                handle.write(PRELUDE + "\n(async () => {\n" + body + "\nprocess.stdout.write(JSON.stringify(results));\n})().catch((e) => { process.stderr.write(String(e.stack)); process.exit(1); });\n")
            logic = os.path.join(directory, "logic.js")
            shutil.copyfile(html.SCRIPT_PATH, logic)
            done = subprocess.run(["node", driver, logic], capture_output=True, text=True, timeout=60)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)


class LogicTests(ReportMarksTestCase):
    def test_validation_refuses_bad_files(self):
        # Given
        many = "[" + ",".join('{"id":"m1-%d","decision":"accept","hash":"%s","marked_at":"%s"}' % (n, H1, STAMP) for n in range(1, 102)) + "]"
        body = r"""
        const good = {id: 'm1-1', decision: 'accept', hash: H1, marked_at: STAMP};
        const bad = ['x'.repeat(64 * 1024 + 1), 'not json', '[]', JSON.stringify({version: 2, marks: []}),
          JSON.stringify({version: 1, marks: [], extra: 1}), JSON.stringify({version: 1, marks: [Object.assign({extra: 1}, good)]}),
          marksJson([good, good]), marksJson([Object.assign({}, good, {decision: 'maybe'})]), marksJson([Object.assign({}, good, {id: 'bad id'})]),
          marksJson([Object.assign({}, good, {hash: 'A'.repeat(64)})]), marksJson([good], {done_at: '2026-01-02 03:04:05'}),
          '{"version":1,"marks":MANY}'.replace('MANY', %s),
          '\uFEFF' + marksJson([]), '{"version":1,"version":1,"marks":[]}', '{"version":1,"marks":[{"id":"m1-1","id":"m1-2","decision":"accept","hash":"' + H1 + '","marked_at":"' + STAMP + '"}]}',
          '{"version":1.0,"marks":[]}', '{"version":1e0,"marks":[]}', '{"version": 1.0 ,"marks":[]}'];
        out('bad', bad.map((t) => logic.parseMarks(t).ok));
        out('good', ['', '  \n', marksJson([]), marksJson([good], {done_at: STAMP}), '{"version" : 1 , "marks":[] }'].map((t) => logic.parseMarks(t).ok));
        const enc = new TextEncoder();
        out('bytes', [logic.parseMarkBytes(new Uint8Array([0x7b, 0xff, 0x7d]).buffer).ok, logic.parseMarkBytes(new Uint8Array([0xef, 0xbb, 0xbf, 0x7b, 0x7d]).buffer).ok,
          logic.parseMarkBytes(bytesOf(marksJson([]))).ok]);
        """ % json.dumps(many)
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual([False] * 18, results["bad"])
        self.assertEqual([True] * 5, results["good"])
        self.assertEqual([False, False, True], results["bytes"])

    def test_ticks_merge_over_a_file_and_win(self):
        # Given
        body = r"""
        const rows = {'m1-1': {id: 'm1-1', hash: H1}, 'm1-2': {id: 'm1-2', hash: H2}, 'm1-3': {id: 'm1-3', hash: H1}};
        const file = logic.parseMarks(marksJson([mk('m1-1', 'accept'), mk('m1-3', 'reject')], {done_at: STAMP})).state;
        let ticks = logic.applyTick({}, 'm1-1', 'reject');
        ticks = logic.applyTick(ticks, 'm1-2', 'accept');
        ticks = logic.applyTick(ticks, 'm1-3', null);
        ticks = logic.applyTick(ticks, 'zz-9', 'accept');
        const merged = logic.mergeTicks(file, ticks, rows, now);
        out('merged', merged.state.marks.map((m) => [m.id, m.decision, m.hash === H1 ? 'h1' : 'h2', m.marked_at]));
        out('doneAt', merged.state.doneAt);
        out('frozen', logic.applyTick({}, 'm1-1', 'accept') !== undefined && JSON.stringify(ticks));
        out('roundTrip', logic.parseMarks(logic.serialise(merged.state).text).state.marks.length);
        const many = {};
        const bigRows = {};
        for (let n = 1; n <= 101; n++) { many['m1-' + n] = 'accept'; bigRows['m1-' + n] = {id: 'm1-' + n, hash: H1}; }
        out('over', logic.mergeTicks(logic.emptyState(), many, bigRows, now).ok);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual([["m1-1", "reject", "h1", NOW], ["m1-2", "accept", "h2", NOW]], results["merged"])
        self.assertEqual(STAMP, results["doneAt"])
        self.assertEqual(2, results["roundTrip"])
        self.assertFalse(results["over"])

    def test_done_needs_a_mark(self):
        # Given
        body = r"""
        const one = logic.parseMarks(marksJson([mk('m1-1', 'accept')])).state;
        const empty = logic.emptyState();
        out('can', [logic.canDone(empty, {}), logic.canDone(one, {}), logic.canDone(one, {'m1-1': null}),
          logic.canDone(empty, {'m1-1': 'reject'}), logic.canDone(one, {'m1-1': null, 'm1-2': 'accept'})]);
        out('withDone', [logic.withDone(empty, now).ok, logic.withDone(one, now).state.doneAt]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual([False, True, False, True, True], results["can"])
        self.assertEqual([False, NOW], results["withDone"])

    def test_serialise_key_order_and_row_states(self):
        # Given
        body = r"""
        const waiting = logic.parseMarks(marksJson([mk('m1-1', 'accept')])).state;
        const applying = logic.parseMarks(marksJson([mk('m1-1', 'reject')], {done_at: STAMP})).state;
        const row = {id: 'm1-1', hash: H1};
        out('keys', Object.keys(JSON.parse(logic.serialise(applying).text)));
        out('markKeys', Object.keys(JSON.parse(logic.serialise(applying).text).marks[0]));
        out('states', [logic.rowState(logic.emptyState(), row), logic.rowState(waiting, row), logic.rowState(applying, row), logic.rowState(waiting, {id: 'm1-1', hash: H2})]);
        out('unchanged', [logic.unchanged({lastModified: 1, size: 2}, {lastModified: 1, size: 2}), logic.unchanged({lastModified: 1, size: 2}, {lastModified: 2, size: 2}), logic.unchanged(null, {})]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["version", "marks", "done_at"], results["keys"])
        self.assertEqual(["id", "decision", "hash", "marked_at"], results["markKeys"])
        self.assertEqual(["", "approved: waiting for Done", "rejected: applying\u2026", ""], results["states"])
        self.assertEqual([True, False, False], results["unchanged"])

    def test_tabs_and_keys(self):
        # Given
        body = r"""
        out('hash', ['#tab=kb', 'usage', '#nope', '', null, '#proposals', '#tab=nope', '#tab='].map(logic.tabFromHash));
        const k = (key, extra) => logic.keyToTab(Object.assign({key}, extra || {}));
        out('keys', [k('1'), k('5'), k('6'), k('a'), k('2', {ctrlKey: true}), k('2', {metaKey: true}), k('2', {altKey: true}),
          k('3', {target: {tagName: 'INPUT', type: 'text'}}), k('3', {target: {tagName: 'TEXTAREA'}}), k('3', {target: {tagName: 'DIV', isContentEditable: true}}),
          k('4', {target: {tagName: 'INPUT', name: 'tab'}}), k('4', {target: {tagName: 'BODY'}}),
          k('1', {target: {tagName: 'INPUT', type: 'checkbox'}}), k('2', {target: {tagName: 'INPUT', type: 'radio'}}), k('3', {target: {tagName: 'BUTTON'}}),
          k('4', {target: {tagName: 'INPUT', type: 'file'}}), k('5', {target: {tagName: 'INPUT', type: 'search'}}), k('5', {target: {tagName: 'INPUT', type: 'number'}}),
          k('5', {target: {tagName: 'SELECT'}})]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["kb", "usage", None, None, None, "proposals", None, None], results["hash"])
        self.assertEqual(["health", "proposals", None, None, None, None, None, None, None, None, "reviewer", "reviewer", "health", "usage", "kb", "reviewer", None, None, None], results["keys"])

    def test_browser_name_and_diagnosis(self):
        # Given
        body = r"""
        out('names', [
          'Mozilla/5.0 (X11) Chrome/120.0 Safari/537.36', 'Mozilla/5.0 Chrome/120 Edg/120', 'Mozilla/5.0 Gecko/20100101 Firefox/121.0',
          'Mozilla/5.0 Version/17 Safari/605.1', 'curl', undefined].map(logic.browserName));
        out('line', logic.pickerDiagnosis({protocol: 'file:', userAgent: 'Mozilla/5.0 Firefox/121.0'}));
        out('badProtocol', logic.pickerDiagnosis({protocol: '<b>x', userAgent: ''}));
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["Chrome", "Edge", "Firefox", "Safari", "other", "other"], results["names"])
        self.assertEqual("Firefox, file:, file picker missing", results["line"])
        self.assertEqual("other, other:, file picker missing", results["badProtocol"])


class FocusTests(ReportMarksTestCase):
    def test_navigation_wraps_and_the_progress_text_counts_the_filter(self):
        # Given
        body = r"""
        const page = start({picker: async () => []});
        const bar = page.ids['focus-progress'];
        out('start', [page.selected(), page.text(), bar.max, bar.value]);
        page.ids['focus-next'].click();
        out('next', [page.selected(), page.text(), bar.value, page.picks.map((p) => p.checked)]);
        page.ids['focus-next'].click();
        page.ids['focus-next'].click();
        out('wrapNext', page.selected());
        page.ids['focus-prev'].click();
        out('wrapPrev', page.selected());
        page.ids.details.scrollTop = 70;
        page.ids['focus-prev'].click();
        out('scrollReset', page.ids.details.scrollTop);
        page.filters[1].checked = true; page.filters[0].checked = false; page.filters[1].emit('change');
        out('filtered', [page.selected(), page.text(), bar.max]);
        page.filters[2].checked = true; page.filters[1].checked = false; page.filters[2].emit('change');
        out('goesToFirstVisible', [page.selected(), page.text()]);
        page.lis.forEach((l) => { l.attrs['data-source'] = 'other'; });
        page.filters[1].checked = true; page.filters[2].checked = false; page.filters[1].emit('change');
        out('empty', [page.selected(), page.text(), page.ids['proposal-empty'].hidden]);
        page.ids['focus-next'].click();
        page.key('j');
        page.ids['focus-unmarked'].click();
        out('emptyNav', page.selected());
        out('disabled', page.all.filter((e) => e.disabled === true).length);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual([[0], "1 of 3 \u00b7 2 markable \u00b7 0 marked", 3, 1], results["start"])
        self.assertEqual([[1], "2 of 3 \u00b7 2 markable \u00b7 0 marked", 2, [False, True, False]], results["next"])
        self.assertEqual([0], results["wrapNext"])
        self.assertEqual([2], results["wrapPrev"])
        self.assertEqual(0, results["scrollReset"])
        self.assertEqual([[0], "1 of 1 \u00b7 1 markable \u00b7 0 marked", 1], results["filtered"])
        self.assertEqual([[1], "1 of 1 \u00b7 1 markable \u00b7 0 marked"], results["goesToFirstVisible"])
        self.assertEqual([[], "No proposals", False], results["empty"])
        self.assertEqual([], results["emptyNav"])
        self.assertEqual(0, results["disabled"])

    def test_next_unmarked_skips_marked_and_unmarkable_rows_and_wraps(self):
        # Given
        body = r"""
        const page = start({picker: async () => []});
        page.box('m1-1', 'accept').tick(true);
        out('marked', page.text());
        page.ids['focus-unmarked'].click();
        out('first', [page.selected(), page.text()]);
        page.box('m1-2', 'reject').tick(true);
        out('bothMarked', page.text());
        page.ids['focus-unmarked'].click();
        out('none', [page.selected(), page.text()]);
        page.listBox('m1-1', 'accept').tick(false);
        page.ids['focus-unmarked'].click();
        out('wrapped', [page.selected(), page.text()]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual("1 of 3 \u00b7 2 markable \u00b7 1 marked", results["marked"])
        self.assertEqual([[1], "2 of 3 \u00b7 2 markable \u00b7 1 marked"], results["first"])
        self.assertEqual("2 of 3 \u00b7 2 markable \u00b7 2 marked", results["bothMarked"])
        self.assertEqual([[1], "2 of 3 \u00b7 2 markable \u00b7 2 marked \u00b7 nothing left to mark here"], results["none"])
        self.assertEqual([[0], "1 of 3 \u00b7 2 markable \u00b7 1 marked"], results["wrapped"])

    def test_keys_navigate_toggle_and_keep_out_of_the_way(self):
        # Given
        body = r"""
        const page = start({tab: 'tab-proposals', picker: async () => []});
        const ev = (key, extra) => page.key(key, extra);
        out('j', [ev('j').prevented, page.selected()]);
        out('right', [ev('ArrowRight').prevented, page.selected()]);
        out('k', [ev('K').prevented, page.selected()]);
        out('left', [ev('ArrowLeft').prevented, page.selected()]);
        out('n', [ev('n').prevented, page.selected()]);
        out('l', [ev('l').prevented, page.detail.classList.contains('drawer-open'), page.ids['focus-list'].attrs['aria-expanded']]);
        ev('L');
        out('lAgain', [page.detail.classList.contains('drawer-open'), page.ids['focus-list'].attrs['aria-expanded']]);
        page.picks[0].emit('click');
        ev('a');
        out('a', [page.box('m1-1', 'accept').checked, page.lis[0].dataset.mark, page.msg()]);
        ev('r');
        out('r', [page.box('m1-1', 'accept').checked, page.box('m1-1', 'reject').checked, page.lis[0].dataset.mark]);
        ev('r');
        out('rOff', [page.box('m1-1', 'reject').checked, page.lis[0].dataset.mark]);
        const before = page.selected();
        const ignored = [
          ev('j', {ctrlKey: true}), ev('j', {metaKey: true}), ev('j', {altKey: true}), ev('j', {shiftKey: true}),
          ev('j', {target: {tagName: 'INPUT', type: 'text'}}), ev('a', {target: {tagName: 'TEXTAREA'}}), ev('n', {target: {tagName: 'SELECT'}}),
          ev('l', {target: {tagName: 'DIV', isContentEditable: true}}), ev('j', {isComposing: true}), ev('x'), ev('a', {repeat: true}),
          ev('ArrowRight', {target: {tagName: 'INPUT', type: 'radio', name: 'tab'}}), ev('ArrowLeft', {target: {tagName: 'INPUT', type: 'radio', name: 'proposal-pick'}}),
        ].map((e) => e.prevented);
        out('ignored', [ignored, page.selected().join() === before.join(), page.box('m1-1', 'accept').checked]);
        ev('j', {repeat: true});
        out('repeatNext', page.selected());
        ev('3');
        out('numbers', [page.tabs.filter((t) => t.checked).map((t) => t.id)]);
        page.tabs[0].checked = true;
        const off = [ev('j').prevented, ev('a').prevented, page.selected()];
        out('otherTab', off);
        page.tabs[4].checked = true;
        page.picks[2].emit('click');
        ev('a');
        out('notMarkable', [page.selected(), page.lis.map((l) => l.dataset.mark), page.msg()]);
        out('disabled', page.all.filter((e) => e.disabled === true).length);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual([1, [1]], results["j"])
        self.assertEqual([1, [2]], results["right"])
        self.assertEqual([1, [1]], results["k"])
        self.assertEqual([1, [0]], results["left"])
        self.assertEqual([1, [1]], results["n"])
        self.assertEqual([1, True, "true"], results["l"])
        self.assertEqual([False, "false"], results["lAgain"])
        self.assertEqual([True, "accept", "1 marked, not saved yet. Pick review-marks.json to save."], results["a"])
        self.assertEqual([False, True, "reject"], results["r"])
        self.assertEqual([False, ""], results["rOff"])
        self.assertEqual([[0] * 13, True, False], results["ignored"])
        self.assertEqual([1], results["repeatNext"])
        self.assertEqual([["tab-kb"]], results["numbers"])
        self.assertEqual([0, 0, [1]], results["otherTab"])
        self.assertEqual([[2], ["", "", None], "0 marked, not saved yet. Pick review-marks.json to save."], results["notMarkable"])
        self.assertEqual(0, results["disabled"])

    def test_a_key_tick_asks_for_write_access_before_anything_else(self):
        # Given
        body = r"""
        const handle = makeHandle('review-marks.json', marksJson([]));
        handle.perm = 'prompt';
        handle.reqPerm = 'denied';
        const page = start({tab: 'tab-proposals', picker: async () => [handle]});
        page.ids['marks-pick'].click();
        await settle();
        handle.reqPerm = 'granted';
        handle.log.length = 0;
        page.key('a');
        out('sync', handle.log.slice());
        await settle();
        out('log', handle.log.slice());
        out('written', JSON.parse(handle.text).marks.map((m) => m.id + ':' + m.decision));
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["request"], results["sync"])
        self.assertEqual(["request", "write"], results["log"])
        self.assertEqual(["m1-1:accept"], results["written"])

    def test_the_drawer_toggles_and_a_row_click_closes_it_only_on_a_narrow_window(self):
        # Given
        body = r"""
        const wide = start({picker: async () => []});
        const open = (page) => page.detail.classList.contains('drawer-open');
        out('closed', open(wide));
        wide.ids['focus-list'].click();
        out('opened', [open(wide), wide.ids['focus-list'].attrs['aria-expanded']]);
        wide.picks[1].checked = true; wide.picks[1].emit('click');
        out('wideRow', [open(wide), wide.selected()]);
        wide.picks[1].emit('click');
        out('sameRow', [open(wide), wide.selected()]);
        wide.ids['focus-list'].click();
        out('closedAgain', [open(wide), wide.ids['focus-list'].attrs['aria-expanded']]);
        const narrow = start({innerWidth: 700, picker: async () => []});
        narrow.ids['focus-list'].click();
        narrow.picks[2].checked = true; narrow.picks[2].emit('click');
        out('narrowRow', [open(narrow), narrow.selected(), narrow.ids['focus-list'].attrs['aria-expanded']]);
        narrow.ids['focus-list'].click();
        narrow.picks[2].emit('click');
        out('narrowSame', open(narrow));
        out('ticksKeepSelection', (() => { narrow.listBox('m1-1', 'accept').tick(true); return narrow.selected(); })());
        const bigFont = start({innerWidth: 1100, narrow: true, picker: async () => []});
        bigFont.ids['focus-list'].click();
        bigFont.picks[1].checked = true; bigFont.picks[1].emit('click');
        out('mediaNarrow', [open(bigFont), bigFont.selected(), bigFont.win.queries]);
        const smallFont = start({innerWidth: 500, narrow: false, picker: async () => []});
        smallFont.ids['focus-list'].click();
        smallFont.picks[1].checked = true; smallFont.picks[1].emit('click');
        out('mediaWide', [open(smallFont), smallFont.selected()]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertFalse(results["closed"])
        self.assertEqual([True, "true"], results["opened"])
        self.assertEqual([True, [1]], results["wideRow"])
        self.assertEqual([True, [1]], results["sameRow"])
        self.assertEqual([False, "false"], results["closedAgain"])
        self.assertEqual([False, [2], "false"], results["narrowRow"])
        self.assertFalse(results["narrowSame"])
        self.assertEqual([2], results["ticksKeepSelection"])
        self.assertEqual([False, [1], ["(max-width: 59.99rem)"]], results["mediaNarrow"])
        self.assertEqual([True, [1]], results["mediaWide"])

    def test_a_missing_focus_bar_does_not_break_the_page(self):
        # Given
        body = r"""
        const page = makeDoc({tab: 'tab-proposals', picker: async () => []});
        ['focus-prev', 'focus-next', 'focus-unmarked', 'focus-list', 'focus-progress', 'focus-text'].forEach((k) => { delete page.ids[k]; });
        page.doc.querySelector = (sel) => (sel === '.proposal-details' ? page.ids.details : null);
        logic.startPage(page.doc, page.win);
        page.doc.emit('keydown', {key: 'l', target: page.doc.body});
        page.doc.emit('keydown', {key: 'j', target: page.doc.body});
        out('js', page.doc.documentElement.classList.contains('js'));
        out('selected', page.arts.map((a) => a.classList.contains('selected')));
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertTrue(results["js"])
        self.assertEqual([False, True, False], results["selected"])

    def test_key_actions_pure(self):
        # Given
        body = r"""
        const k = (key, extra) => logic.keyToAction(Object.assign({key}, extra || {}));
        out('actions', ['j', 'J', 'ArrowRight', 'k', 'ArrowLeft', 'a', 'R', 'n', 'l', 'x', 'constructor', '1', 'Enter'].map((key) => k(key)));
        out('radioArrows', [k('ArrowRight', {target: {tagName: 'INPUT', type: 'radio', name: 'tab'}}), k('ArrowLeft', {target: {tagName: 'INPUT', type: 'radio', name: 'proposal-filter'}}), k('ArrowRight', {target: {tagName: 'INPUT', type: 'radio', name: 'proposal-pick'}}), k('j', {target: {tagName: 'INPUT', type: 'radio'}}), k('k', {target: {tagName: 'INPUT', type: 'radio'}}), k('ArrowRight', {target: {tagName: 'BUTTON'}}), k('ArrowLeft', {target: {tagName: 'INPUT', type: 'checkbox'}})]);
        out('guards', [k('j', {ctrlKey: true}), k('j', {shiftKey: true}), k('j', {target: {tagName: 'INPUT', type: 'search'}}), k('j', {target: {tagName: 'INPUT', type: 'checkbox'}}), k('j', {target: {tagName: 'INPUT', type: 'radio'}}), k('j', {target: {tagName: 'BUTTON'}}), logic.keyToAction(null), logic.keyToAction({})]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["next", "next", "next", "prev", "prev", "accept", "reject", "unmarked", "list", None, None, None, None], results["actions"])
        self.assertEqual([None, None, None, "next", "next", "next", None, None], results["guards"])
        self.assertEqual([None, None, None, "next", "prev", "next", "prev"], results["radioArrows"])


class PageTests(ReportMarksTestCase):
    def test_start_enables_and_unhides_everything(self):
        # Given
        body = r"""
        const page = start({picker: async () => []});
        out('disabled', page.all.filter((e) => e.disabled === true).length);
        out('js', page.doc.documentElement.classList.contains('js'));
        out('hidden', ['marks-bar', 'proposal-list', 'proposal-filter', 'focus-nav'].map((k) => page.ids[k].hidden));
        out('rows', page.rowEls.map((r) => r.hidden));
        out('fallback', page.ids['marks-fallback'].hidden);
        out('pick', page.ids['marks-pick'].hidden);
        const bare = start({noBar: true, picker: async () => []});
        out('noBar', [bare.doc.documentElement.classList.contains('js'), bare.rowEls.map((r) => r.hidden), bare.ids['proposal-list'].hidden]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(0, results["disabled"])
        self.assertTrue(results["js"])
        self.assertEqual([False] * 4, results["hidden"])
        self.assertEqual([False] * 3, results["rows"])
        self.assertTrue(results["fallback"])
        self.assertFalse(results["pick"])
        self.assertEqual([True, [False] * 3, False], results["noBar"])

    def test_marks_bar_unhides_after_wiring(self):
        # Given
        body = r"""
        const page = makeDoc({picker: async () => []});
        const seen = [];
        page.ids['marks-pick'].addEventListener = function () { seen.push(page.ids['marks-bar'].hidden); };
        logic.startPage(page.doc, page.win);
        out('duringWiring', seen);
        out('after', page.ids['marks-bar'].hidden);
        const fb = makeDoc({});
        logic.startPage(fb.doc, fb.win);
        out('fallback', fb.ids['marks-bar'].hidden);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual([True], results["duringWiring"])
        self.assertFalse(results["after"])
        self.assertFalse(results["fallback"])

    def test_unicode_whitespace_file_is_refused_and_never_written(self):
        # Given
        body = r"""
        out('texts', ['\u00a0', '\u2028', '\u3000', ' \t\n\r\v\f'].map((t) => logic.parseMarks(t).ok));
        const handle = makeHandle('review-marks.json', '\u3000');
        const page = start({picker: async () => [handle]});
        page.ids['marks-pick'].emit('click');
        await settle();
        out('writes', handle.writes.length);
        out('msg', page.ids['marks-msg'].textContent);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual([False, False, False, True], results["texts"])
        self.assertEqual(0, results["writes"])
        self.assertIn("Refused", results["msg"])

    def test_a_throw_leaves_the_page_visible_with_a_message(self):
        # Given
        body = r"""
        const page = makeDoc({picker: async () => []});
        page.doc.querySelectorAll = (sel) => { if (sel === 'input[name=tab]') throw new Error('boom'); return []; };
        logic.startPage(page.doc, page.win);
        out('msg', page.ids['marks-msg'].textContent);
        out('bar', page.ids['marks-bar'].hidden);
        out('js', page.doc.documentElement.classList.contains('js'));
        out('page', [page.ids['page-msg'].textContent, page.ids['page-msg'].classList.contains('error')]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertIn("failed", results["msg"])
        self.assertTrue(results["bar"])
        self.assertFalse(results["js"])
        self.assertIn("failed", results["page"][0])
        self.assertTrue(results["page"][1])

    def test_tabs_hash_and_master_detail(self):
        # Given
        body = r"""
        const page = start({hash: '#tab=kb', picker: async () => []});
        out('checked', page.tabs.filter((t) => t.checked).map((t) => t.id));
        out('scroll', page.win.scrolls);
        const legacy = start({hash: '#usage', picker: async () => []});
        out('legacy', [legacy.tabs.filter((t) => t.checked).map((t) => t.id), legacy.win.scrolls]);
        const plain = start({picker: async () => []});
        out('noScroll', plain.win.scrolls);
        page.tabs[3].checked = true;
        page.tabs[3].emit('change');
        out('replace', page.win.history.calls);
        out('firstSelected', page.arts.map((a) => a.classList.contains('selected')));
        page.picks[1].checked = true; page.picks[1].emit('click');
        out('picked', page.arts.map((a) => a.classList.contains('selected')));
        page.filters[1].checked = true; page.filters[0].checked = false; page.filters[1].emit('change');
        out('filtered', [page.lis.map((l) => l.hidden), page.arts.map((a) => a.classList.contains('selected'))]);
        page.filters[0].checked = true; page.filters[1].checked = false; page.filters[0].emit('change');
        out('all', page.lis.map((l) => l.hidden));
        page.doc.emit('keydown', {key: '2', target: page.doc.body, ctrlKey: false, metaKey: false, altKey: false});
        out('key', page.tabs.filter((t) => t.checked).map((t) => t.id));
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["tab-kb"], results["checked"])
        self.assertEqual([], results["scroll"])
        self.assertEqual([["tab-usage"], [[0, 0]]], results["legacy"])
        self.assertEqual([], results["noScroll"])
        self.assertEqual(["#tab=reviewer"], results["replace"])
        self.assertEqual([True, False, False], results["firstSelected"])
        self.assertEqual([False, True, False], results["picked"])
        self.assertEqual([[False, True, True], [True, False, False]], results["filtered"])
        self.assertEqual([False] * 3, results["all"])
        self.assertEqual(["tab-usage"], results["key"])

    def test_a_row_box_and_the_detail_box_stay_in_sync_and_exclude_each_other(self):
        # Given
        body = r"""
        const page = start({picker: async () => []});
        const state = () => ['accept', 'reject'].map((d) => [page.box('m1-1', d).checked, page.listBox('m1-1', d).checked]);
        page.listBox('m1-1', 'accept').tick(true);
        out('listAccept', [state(), page.lis[0].dataset.mark, page.states[0].textContent]);
        page.box('m1-1', 'reject').tick(true);
        out('detailReject', [state(), page.lis[0].dataset.mark]);
        page.listBox('m1-1', 'reject').tick(false);
        out('listUntick', [state(), page.lis[0].dataset.mark, page.lis[1].dataset.mark]);
        out('disabled', page.all.filter((e) => e.disabled === true).length);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual([[[True, True], [False, False]], "accept", "approved: waiting for Done"], results["listAccept"])
        self.assertEqual([[[False, False], [True, True]], "reject"], results["detailReject"])
        self.assertEqual([[[False, False], [False, False]], "", ""], results["listUntick"])
        self.assertEqual(0, results["disabled"])

    def test_row_mark_follows_marks_loaded_from_the_file_and_stale_hashes_count_as_none(self):
        # Given
        body = r"""
        const text = marksJson([mk('m1-1', 'accept'), mk('m1-2', 'reject', H2)]);
        const handle = makeHandle('review-marks.json', text);
        const page = start({picker: async () => [handle]});
        out('before', page.lis.map((l) => l.dataset.mark));
        page.ids['marks-pick'].emit('click');
        await settle();
        out('after', [page.lis.map((l) => l.dataset.mark), page.listBox('m1-1', 'accept').checked, page.box('m1-1', 'accept').checked]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["", "", None], results["before"])
        self.assertEqual([["accept", "", None], True, True], results["after"])

    def test_empty_filter_shows_the_empty_note_and_selection_scrolls_the_row(self):
        # Given
        body = r"""
        const page = start({picker: async () => []});
        out('start', [page.ids['proposal-empty'].hidden, page.lis[0].scrolled.slice()]);
        page.ids['focus-list'].click();
        out('opened', page.lis[0].scrolled.slice());
        page.picks[1].checked = true; page.picks[1].emit('click');
        out('picked', page.lis[1].scrolled.slice());
        page.lis.forEach((l) => { l.attrs['data-source'] = 'other'; });
        page.filters[1].checked = true; page.filters[0].checked = false; page.filters[1].emit('change');
        out('none', [page.lis.map((l) => l.hidden), page.ids['proposal-empty'].hidden]);
        page.filters[0].checked = true; page.filters[1].checked = false; page.filters[0].emit('change');
        out('again', page.ids['proposal-empty'].hidden);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual([True, []], results["start"])
        self.assertEqual([{"block": "nearest"}], results["opened"])
        self.assertEqual([{"block": "nearest"}], results["picked"])
        self.assertEqual([[True, True, True], False], results["none"])
        self.assertTrue(results["again"])

    def test_details_scroll_resets_only_when_the_selection_changes(self):
        # Given
        body = r"""
        const page = start({picker: async () => []});
        const d = page.ids.details;
        out('start', d.scrollTop);
        d.scrollTop = 80;
        page.picks[0].checked = true; page.picks[0].emit('click');
        out('same', d.scrollTop);
        page.picks[1].checked = true; page.picks[1].emit('click');
        out('changed', d.scrollTop);
        d.scrollTop = 80;
        page.filters[0].emit('change');
        out('refilter', d.scrollTop);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(0, results["start"])
        self.assertEqual(80, results["same"])
        self.assertEqual(0, results["changed"])
        self.assertEqual(80, results["refilter"])

    def test_master_detail_height_fills_the_window_and_is_clamped(self):
        # Given
        body = r"""
        const page = start({tab: 'tab-proposals', picker: async () => []});
        const px = (p) => p.doc.documentElement.style.props['--md-h'];
        out('start', px(page));
        const small = start({tab: 'tab-proposals', innerHeight: 400, picker: async () => []});
        out('clamped', px(small));
        const other = start({picker: async () => []});
        out('otherTab', px(other) === undefined);
        const bare = start({tab: 'tab-proposals', noBar: true, picker: async () => []});
        out('noFooter', px(bare));
        const missing = makeDoc({tab: 'tab-proposals'});
        missing.doc.querySelector = () => null;
        logic.startPage(missing.doc, missing.win);
        out('noBox', missing.doc.documentElement.style.props['--md-h'] === undefined);
        page.tabs[1].checked = true;
        page.tabs[4].checked = true;
        page.win.innerHeight = 1000;
        page.tabs[4].emit('change');
        out('onChange', px(page));
        const gapped = start({tab: 'tab-proposals', picker: async () => []});
        gapped.ids['marks-bar'].rect = {top: 400, height: 60};
        gapped.detail.rect = {top: 300, bottom: 340, height: 40};
        gapped.win.innerHeight = 900;
        gapped.tabs[4].emit('change');
        out('gapped', px(gapped));
        const overlap = start({tab: 'tab-proposals', picker: async () => []});
        overlap.ids['marks-bar'].rect = {top: 300, height: 60};
        overlap.detail.rect = {top: 300, bottom: 800, height: 500};
        overlap.tabs[4].emit('change');
        out('overlap', px(overlap));
        const say = start({tab: 'tab-proposals', picker: async () => []});
        say.ids['marks-bar'].rect = {top: 0, height: 100};
        say.box('m1-1', 'accept').tick(true);
        out('onSay', px(say));
        const watchers = [];
        const watched = start({tab: 'tab-proposals', observer: watchers, picker: async () => []});
        const before = px(watched);
        watched.ids['marks-bar'].rect = {top: 0, height: 32};
        watchers[0].fn();
        out('observed', [before, watchers.length === 1 && watchers[0].node === watched.ids['marks-bar'], px(watched)]);
        const nopick = start({tab: 'tab-proposals'});
        out('fallback', px(nopick));
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual("540px", results["start"])
        self.assertEqual("240px", results["clamped"])
        self.assertTrue(results["otherTab"])
        self.assertEqual("596px", results["noFooter"])
        self.assertTrue(results["noBox"])
        self.assertEqual("640px", results["onChange"])
        self.assertEqual("480px", results["gapped"])
        self.assertEqual("540px", results["overlap"])
        self.assertEqual("500px", results["onSay"])
        self.assertEqual(["540px", True, "568px"], results["observed"])
        self.assertEqual("540px", results["fallback"])

    def test_ticking_before_a_pick_updates_memory_and_message(self):
        # Given
        body = r"""
        let picked = 0;
        const page = start({picker: async () => { picked++; return []; }});
        page.box('m1-1', 'accept').tick(true);
        out('one', [page.msg(), page.states[0].textContent, page.box('m1-1', 'accept').checked]);
        page.box('m1-1', 'reject').tick(true);
        out('exclusive', [page.box('m1-1', 'accept').checked, page.box('m1-1', 'reject').checked, page.states[0].textContent]);
        page.box('m1-2', 'accept').tick(true);
        out('two', page.msg());
        page.box('m1-1', 'reject').tick(false);
        out('untick', [page.box('m1-1', 'reject').checked, page.states[0].textContent, page.msg()]);
        page.box('m9-9', 'accept').tick(true);
        out('unknown', [page.box('m9-9', 'accept').checked, page.msg()]);
        out('picked', picked);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["1 marked, not saved yet. Pick review-marks.json to save.", "approved: waiting for Done", True], results["one"])
        self.assertEqual([False, True, "rejected: waiting for Done"], results["exclusive"])
        self.assertTrue(results["two"].startswith("2 marked, not saved yet"))
        self.assertEqual([False, "", "1 marked, not saved yet. Pick review-marks.json to save."], results["untick"])
        self.assertEqual([False, "1 marked, not saved yet. Pick review-marks.json to save."], results["unknown"])
        self.assertEqual(0, results["picked"])

    def test_pick_refuses_bad_files_and_writes_nothing(self):
        # Given
        body = r"""
        const cases = [
          ['wrong.json', marksJson([])],
          ['review-marks.json', 'x'.repeat(64 * 1024 + 1)],
          ['review-marks.json', 'not json'],
          ['review-marks.json', JSON.stringify({version: 2, marks: []})],
        ];
        const seen = [];
        for (const [name, text] of cases) {
          const handle = makeHandle(name, text);
          const page = start({picker: async () => [handle]});
          page.box('m1-1', 'accept').tick(true);
          page.ids['marks-pick'].click();
          await settle();
          seen.push([handle.writes.length, handle.text === text, page.box('m1-1', 'accept').checked, page.msg()]);
        }
        out('seen', seen);
        """
        # When
        results = self.run_js(body)
        # Then
        for writes, untouched, ticked, message in results["seen"]:
            self.assertEqual(0, writes)
            self.assertTrue(untouched)
            self.assertTrue(ticked)
            self.assertIn("Refused", message)

    def test_pick_merges_ticks_over_the_file_and_writes(self):
        # Given
        body = r"""
        const handle = makeHandle('review-marks.json', marksJson([mk('m1-1', 'accept'), mk('m1-2', 'reject')]));
        let calls = 0;
        const page = start({picker: (options) => { calls++; out('sync', calls); return Promise.resolve([handle]); }});
        page.box('m1-1', 'reject').tick(true);
        page.box('m1-2', 'reject').tick(true);
        page.box('m1-2', 'reject').tick(false);
        page.ids['marks-pick'].click();
        out('syncAtClick', calls);
        await settle();
        out('written', handle.writes.length && JSON.parse(handle.writes[0]));
        out('view', [page.box('m1-1', 'reject').checked, page.box('m1-2', 'reject').checked, page.states[0].textContent, page.states[1].textContent, page.msg()]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(1, results["syncAtClick"])
        written = results["written"]
        self.assertEqual(1, written["version"])
        self.assertEqual([("m1-2", "reject", H1), ("m1-1", "reject", H1)], [(m["id"], m["decision"], m["hash"]) for m in written["marks"]])
        self.assertNotIn("done_at", written)
        self.assertEqual([True, True, "rejected: waiting for Done", "rejected: waiting for Done", "Saved. 2 marked."], results["view"])

    def test_after_a_pick_every_tick_writes_and_a_changed_file_is_reread(self):
        # Given
        body = r"""
        const handle = makeHandle('review-marks.json', marksJson([mk('m1-2', 'accept')]));
        const page = start({picker: async () => [handle]});
        page.ids['marks-pick'].click();
        await settle();
        out('afterPick', handle.writes.length);
        page.box('m1-1', 'accept').tick(true);
        await settle();
        out('afterTick', JSON.parse(handle.text).marks.map((m) => m.id));
        handle.text = marksJson([mk('m1-2', 'accept'), mk('m1-1', 'accept')], {done_at: STAMP});
        handle.lastModified = 50;
        page.box('m1-1', 'reject').tick(true);
        await settle();
        const final = JSON.parse(handle.text);
        out('reread', [final.marks.map((m) => m.id + ':' + m.decision), final.done_at]);
        out('reads', handle.getCalls);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(0, results["afterPick"])
        self.assertEqual(["m1-2", "m1-1"], results["afterTick"])
        self.assertEqual([["m1-2:accept", "m1-1:reject"], "2026-01-02T03:04:05Z"], results["reread"])

    def test_a_file_changing_during_the_write_is_read_again_and_a_bad_one_refused(self):
        # Given
        body = r"""
        let flips = 0;
        const handle = makeHandle('review-marks.json', marksJson([]), {onGet: (h) => {
          if (h.getCalls === 3) { h.text = marksJson([mk('m1-2', 'reject')]); h.lastModified += 10; }
          if (h.getCalls === 6) { h.text = 'garbage'; h.lastModified += 10; }
        }});
        const page = start({picker: async () => [handle]});
        page.ids['marks-pick'].click();
        await settle();
        page.box('m1-1', 'accept').tick(true);
        await settle();
        out('merged', JSON.parse(handle.text).marks.map((m) => m.id));
        page.box('m1-1', 'reject').tick(true);
        await settle();
        out('refused', [handle.text, page.msg(), page.box('m1-1', 'reject').checked]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["m1-2", "m1-1"], results["merged"])
        self.assertEqual("garbage", results["refused"][0])
        self.assertTrue(results["refused"][1].startswith("not saved:"))
        self.assertTrue(results["refused"][2])

    def test_a_failed_write_keeps_the_tick_and_retries(self):
        # Given
        body = r"""
        const hooks = {failWrite: false};
        const handle = makeHandle('review-marks.json', marksJson([]), hooks);
        const page = start({picker: async () => [handle]});
        page.ids['marks-pick'].click();
        await settle();
        hooks.failWrite = true;
        page.box('m1-1', 'accept').tick(true);
        await settle();
        out('failed', [page.msg(), page.box('m1-1', 'accept').checked, handle.writes.length]);
        hooks.failWrite = false;
        page.box('m1-2', 'accept').tick(true);
        await settle();
        out('retried', JSON.parse(handle.text).marks.map((m) => m.id));
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["not saved: NotAllowedError", True, 0], results["failed"])
        self.assertEqual(["m1-1", "m1-2"], results["retried"])

    def test_done_without_marks_writes_nothing_and_without_a_file_opens_the_picker_first(self):
        # Given
        body = r"""
        const handle = makeHandle('review-marks.json', marksJson([]));
        let calls = 0;
        const page = start({picker: () => { calls++; return Promise.resolve([handle]); }});
        page.ids['marks-done'].click();
        await settle();
        out('empty', [calls, handle.writes.length, page.msg()]);
        page.box('m1-1', 'accept').tick(true);
        page.ids['marks-done'].click();
        out('syncCalls', calls);
        await settle();
        out('written', JSON.parse(handle.text));
        const filled = makeHandle('review-marks.json', marksJson([mk('m1-1', 'accept')]));
        const page2 = start({picker: () => Promise.resolve([filled])});
        page2.ids['marks-pick'].click();
        await settle();
        page2.ids['marks-done'].click();
        await settle();
        out('fromFile', JSON.parse(filled.text).done_at);
        const bare = makeHandle('review-marks.json', marksJson([]));
        const page3 = start({picker: () => Promise.resolve([bare])});
        page3.ids['marks-pick'].click();
        await settle();
        page3.ids['marks-done'].click();
        await settle();
        out('afterPickEmpty', [bare.writes.length, page3.msg()]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(1, results["empty"][0])
        self.assertEqual(0, results["empty"][1])
        self.assertIn("at least one", results["empty"][2])
        self.assertEqual(1, results["syncCalls"])
        self.assertEqual(["m1-1"], [m["id"] for m in results["written"]["marks"]])
        self.assertRegex(results["written"]["done_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertRegex(results["fromFile"], r"^\d{4}-")
        self.assertEqual(0, results["afterPickEmpty"][0])
        self.assertIn("at least one", results["afterPickEmpty"][1])

    def test_write_access_denied_at_pick_keeps_the_handle_and_a_later_tick_asks_first(self):
        # Given
        body = r"""
        const handle = makeHandle('review-marks.json', marksJson([mk('m1-2', 'accept')]));
        handle.perm = 'prompt';
        handle.reqPerm = 'denied';
        const page = start({picker: async () => [handle]});
        page.box('m1-1', 'accept').tick(true);
        page.ids['marks-pick'].click();
        await settle();
        out('picked', [handle.writes.length, page.msg(), page.states[1].textContent, page.box('m1-1', 'accept').checked]);
        handle.reqPerm = 'granted';
        handle.log.length = 0;
        page.box('m1-1', 'reject').tick(true);
        out('syncLog', handle.log.slice());
        await settle();
        out('log', handle.log.slice());
        out('written', JSON.parse(handle.text).marks.map((m) => m.id + ':' + m.decision));
        handle.log.length = 0;
        page.box('m1-2', 'reject').tick(true);
        await settle();
        out('afterGrant', [handle.log, JSON.parse(handle.text).marks.map((m) => m.id + ':' + m.decision)]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(0, results["picked"][0])
        self.assertIn("Write access not granted yet", results["picked"][1])
        self.assertEqual("approved: waiting for Done", results["picked"][2])
        self.assertTrue(results["picked"][3])
        self.assertEqual(["request"], results["syncLog"])
        self.assertEqual(["request", "write"], results["log"])
        self.assertEqual(["m1-2:accept", "m1-1:reject"], results["written"])
        self.assertEqual(["write"], results["afterGrant"][0])
        self.assertEqual(["m1-1:reject", "m1-2:reject"], sorted(results["afterGrant"][1]))

    def test_a_denied_later_request_keeps_the_ticks(self):
        # Given
        body = r"""
        const handle = makeHandle('review-marks.json', marksJson([]));
        handle.perm = 'prompt';
        handle.reqPerm = 'denied';
        const page = start({picker: async () => [handle]});
        page.ids['marks-pick'].click();
        await settle();
        page.box('m1-1', 'accept').tick(true);
        await settle();
        out('denied', [handle.writes.length, page.msg(), page.box('m1-1', 'accept').checked]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(0, results["denied"][0])
        self.assertIn("not saved", results["denied"][1])
        self.assertTrue(results["denied"][2])

    def test_done_asks_for_write_access_first_and_with_marks_only_in_the_file_writes_done_at(self):
        # Given
        body = r"""
        const handle = makeHandle('review-marks.json', marksJson([mk('m1-1', 'accept')]));
        handle.perm = 'prompt';
        handle.reqPerm = 'denied';
        const page = start({picker: async () => [handle]});
        page.ids['marks-done'].click();
        await settle();
        out('deniedAtPick', [handle.writes.length, page.msg()]);
        handle.reqPerm = 'granted';
        handle.log.length = 0;
        page.ids['marks-done'].click();
        out('syncLog', handle.log.slice());
        await settle();
        out('written', JSON.parse(handle.text));
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(0, results["deniedAtPick"][0])
        self.assertIn("Write access not granted yet", results["deniedAtPick"][1])
        self.assertEqual(["request"], results["syncLog"])
        self.assertEqual(["m1-1"], [m["id"] for m in results["written"]["marks"]])
        self.assertRegex(results["written"]["done_at"], r"^\d{4}-")

    def test_files_that_marks_py_refuses_are_refused_and_never_written(self):
        # Given
        body = r"""
        const good = '{"id":"m1-1","decision":"accept","hash":"' + H1 + '","marked_at":"' + STAMP + '"}';
        const cases = {
          bom: new TextEncoder().encode('\uFEFF' + marksJson([])),
          badUtf8: new Uint8Array([0x7b, 0x22, 0xff, 0x22, 0x7d]),
          duplicateKey: new TextEncoder().encode('{"version":1,"marks":[],"marks":[]}'),
          duplicateDeep: new TextEncoder().encode('{"version":1,"marks":[' + good.replace('"id":"m1-1",', '"id":"m1-1","id":"m1-2",') + ']}'),
          version10: new TextEncoder().encode('{"version":1.0,"marks":[]}'),
        };
        const seen = {};
        for (const key of Object.keys(cases)) {
          const handle = makeHandle('review-marks.json', '');
          handle.raw = cases[key];
          const page = start({picker: async () => [handle]});
          page.box('m1-1', 'accept').tick(true);
          page.ids['marks-pick'].click();
          await settle();
          page.ids['marks-done'].click();
          await settle();
          seen[key] = [handle.writes.length, page.msg(), page.box('m1-1', 'accept').checked];
        }
        const load = start({ua: 'Mozilla/5.0 Gecko/20100101 Firefox/121.0'});
        load.ids['marks-load'].files = [{name: 'review-marks.json', size: 9, arrayBuffer: async () => bytesOf('{"version":1.0,"marks":[]}')}];
        load.ids['marks-load'].emit('change');
        await settle();
        seen.load = [0, load.msg(), true];
        out('seen', seen);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual({"bom", "badUtf8", "duplicateKey", "duplicateDeep", "version10", "load"}, set(results["seen"]))
        for writes, message, ticked in results["seen"].values():
            self.assertEqual(0, writes)
            self.assertIn("Refused", message)
            self.assertTrue(ticked)

    def test_a_failed_write_aborts_the_writable_and_keeps_the_tick(self):
        # Given
        body = r"""
        const handle = makeHandle('review-marks.json', marksJson([]), {failWriteCall: true});
        const page = start({picker: async () => [handle]});
        page.ids['marks-pick'].click();
        await settle();
        page.box('m1-1', 'accept').tick(true);
        await settle();
        out('failed', [page.msg(), page.box('m1-1', 'accept').checked, handle.writes.length, handle.aborts, handle.text]);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["not saved: QuotaExceededError", True, 0, 1, '{"version":1,"marks":[]}'], results["failed"])

    def test_unticking_before_a_pick_keeps_a_mark_that_is_only_in_the_file(self):
        # Given
        body = r"""
        const handle = makeHandle('review-marks.json', marksJson([mk('m1-2', 'accept')]));
        const page = start({picker: async () => [handle]});
        page.box('m1-2', 'reject').tick(true);
        page.box('m1-2', 'reject').tick(false);
        page.box('m1-1', 'accept').tick(true);
        page.ids['marks-pick'].click();
        await settle();
        out('afterPick', JSON.parse(handle.text).marks.map((m) => m.id + ':' + m.decision));
        page.box('m1-2', 'accept').tick(false);
        await settle();
        out('afterUntick', JSON.parse(handle.text).marks.map((m) => m.id + ':' + m.decision));
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["m1-2:accept", "m1-1:accept"], results["afterPick"])
        self.assertEqual(["m1-1:accept"], results["afterUntick"])

    def test_keys_one_to_five_work_on_a_checkbox_and_not_in_a_text_field(self):
        # Given
        body = r"""
        const page = start({picker: async () => []});
        const press = (target) => page.doc.emit('keydown', {key: '3', target, ctrlKey: false, metaKey: false, altKey: false});
        press(Object.assign(page.box('m1-1', 'accept'), {type: 'checkbox'}));
        out('checkbox', page.tabs.filter((t) => t.checked).map((t) => t.id));
        press(Object.assign(new El({tag: 'input', name: 'proposal-pick'}), {type: 'radio'}));
        page.tabs[0].checked = true;
        press(new El({tag: 'input'}));
        out('typeUnset', page.tabs.filter((t) => t.checked).map((t) => t.id));
        press(Object.assign(new El({tag: 'input'}), {type: 'text'}));
        out('text', page.tabs.filter((t) => t.checked).map((t) => t.id));
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual(["tab-kb"], results["checkbox"])
        self.assertEqual(["tab-health"], results["typeUnset"])
        self.assertEqual(["tab-health"], results["text"])

    def test_no_picker_browser_shows_the_fallback_and_download_builds_the_json(self):
        # Given
        body = r"""
        const page = start({ua: 'Mozilla/5.0 Gecko/20100101 Firefox/121.0'});
        out('shown', [page.ids['marks-pick'].hidden, page.ids['marks-fallback'].hidden, page.ids['marks-diagnosis'].textContent]);
        out('disabled', page.all.filter((e) => e.disabled === true).length);
        const load = page.ids['marks-load'];
        load.files = [{name: 'other.json', size: 5, arrayBuffer: async () => bytesOf(marksJson([]))}];
        load.emit('change');
        await settle();
        out('wrongName', page.msg());
        load.files = [{name: 'review-marks.json', size: 5, arrayBuffer: async () => bytesOf('not json')}];
        load.emit('change');
        await settle();
        out('badJson', page.msg());
        const text = marksJson([mk('m1-1', 'accept'), mk('m1-2', 'reject')]);
        load.files = [{name: 'review-marks.json', size: text.length, arrayBuffer: async () => bytesOf(text)}];
        load.emit('change');
        await settle();
        page.box('m1-1', 'reject').tick(true);
        out('beforeDownload', page.msg());
        page.ids['marks-download'].click();
        const blob = page.win.URL.made[0];
        const body = JSON.parse(blob.parts[0]);
        out('download', [body.marks.map((m) => m.id + ':' + m.decision), 'done_at' in body, page.doc.anchors[0].download, page.doc.anchors[0].clicks, page.doc.anchors[0].href]);
        page.ids['marks-done'].click();
        out('done', page.msg());
        page.ids['marks-download'].click();
        out('withDone', JSON.parse(page.win.URL.made[1].parts[0]).done_at);
        """
        # When
        results = self.run_js(body)
        # Then
        self.assertEqual([True, False, "Firefox, file:, file picker missing"], results["shown"])
        self.assertEqual(0, results["disabled"])
        self.assertIn("Refused", results["wrongName"])
        self.assertIn("Refused", results["badJson"])
        self.assertEqual([["m1-2:reject", "m1-1:reject"], False, "review-marks.json", 1, "blob:x"], results["download"])
        self.assertIn("Download", results["done"])
        self.assertRegex(results["withDone"], r"^\d{4}-")


if __name__ == "__main__":
    unittest.main()
