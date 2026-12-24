const assert = require('node:assert/strict');
const test = require('node:test');
const createLog = require('../../module/webui/assets/js/log.js');

function logPage({hidden = false, limit = 7} = {}) {
    const win = new EventTarget();
    const doc = new EventTarget();
    const rows = [];
    const height = row => row.innerHTML.split('\n').length * 10;
    const totalHeight = items => items.reduce((sum, row) => sum + height(row), 0);
    const body = {
        children: rows,
        get childElementCount() { return rows.length; },
        get firstElementChild() { return rows[0]; },
        appendChild(fragment) { rows.push(...fragment.children); },
        replaceChildren(fragment) { rows.splice(0, rows.length, ...fragment.children); },
    };
    let top = 0;
    const viewport = {
        style: {},
        contains: element => element === body,
        clientHeight: 20,
        get scrollHeight() { return Math.max(this.clientHeight, totalHeight(rows)); },
        get scrollTop() { return top; },
        set scrollTop(value) { top = Math.max(0, Math.min(value, this.scrollHeight - this.clientHeight)); },
    };
    doc.hidden = hidden;
    doc.getElementById = id => ({viewport, log: body})[id];
    doc.createElement = () => ({
        innerHTML: '',
        getBoundingClientRect() { return {top: totalHeight(rows.slice(0, rows.indexOf(this))) - top}; },
        remove() { rows.splice(rows.indexOf(this), 1); },
    });
    doc.createDocumentFragment = () => ({
        children: [],
        appendChild(row) { this.children.push(row); },
    });
    win.document = doc;
    const requests = [];
    win.WebIO = {
        pushData(request, callback) {
            assert.equal(callback, 'request-log');
            requests.push(request);
        },
        _state: {CurrentSession: {on_session_close() {}}},
    };
    const log = createLog(win);
    log.mount('log', 'viewport', 'request-log', limit);
    return {
        log, requests, viewport,
        entries: () => rows.map(row => row.innerHTML),
        hide(value) {
            doc.hidden = value;
            doc.dispatchEvent(new Event('visibilitychange'));
        },
        append(start, entries, follow = true, generation = requests.at(-1).generation) {
            log.append('log', generation, start, entries, follow);
        },
    };
}

test('a hidden tab pauses delivery and resumes at its displayed cursor, rejecting late or duplicate batches', () => {
    const page = logPage({hidden: true});
    assert.deepEqual(page.requests, []);
    page.hide(false);
    const initial = page.requests.at(-1);
    assert.equal(initial.cursor, 0);
    page.append(0, ['first']);
    page.hide(true);
    assert.equal(page.requests.at(-1).cursor, null);
    page.append(1, ['late'], true, initial.generation);
    assert.deepEqual(page.entries(), ['first']);

    page.hide(false);
    const resumed = page.requests.at(-1);
    assert.ok(resumed.generation > initial.generation);
    assert.equal(resumed.cursor, 1);
    const before = page.requests.length;
    page.append(1, ['late'], true, initial.generation);
    page.append(0, ['duplicate']);
    assert.equal(page.requests.length, before);
    page.append(1, ['second']);
    assert.deepEqual(page.entries(), ['first', 'second']);
    assert.equal(page.requests.at(-1).cursor, 2);
});

test('desktop focus and tab visibility must both return before delivery resumes', () => {
    const page = logPage();
    page.log.setHostFocused(false);
    page.hide(true);
    page.log.setHostFocused(true);
    page.log.setHostFocused(true);
    assert.deepEqual(page.requests.map(r => r.cursor), [0, null]);
    page.hide(false);
    assert.deepEqual(page.requests.map(r => r.cursor), [0, null, 0]);
});

test('a resume gap replaces stale rows with the new continuous tail', () => {
    const page = logPage();
    page.append(0, ['0', '1', '2']);
    page.hide(true);
    page.hide(false);
    page.append(100, ['100', '101', '102', '103']);
    assert.deepEqual(page.entries(), ['100', '101', '102', '103']);
    assert.equal(page.viewport.scrollTop, 20);
    assert.equal(page.requests.at(-1).cursor, 104);
});

test('auto-scroll follows the bottom and respects a reader who scrolls up or turns it off', () => {
    const page = logPage();
    page.append(0, ['0', '1', '2', '3']);
    assert.equal(page.viewport.scrollTop, 20);
    page.append(4, ['4'], false);
    assert.equal(page.viewport.scrollTop, 20);
    page.viewport.scrollTop = 10;
    page.append(5, ['5']);
    assert.equal(page.viewport.scrollTop, 10);
    page.viewport.scrollTop = page.viewport.scrollHeight;
    page.append(6, ['6']);
    assert.equal(page.viewport.scrollTop, 50);
});

test('trimming old multi-line records preserves the offset within the retained record', () => {
    const page = logPage();
    page.append(0, ['0\ncontinued', '1', '2', '3', '4', '5', '6']);
    page.viewport.scrollTop = 35; // Five pixels into record 2.
    page.append(7, ['7', '8']);
    assert.deepEqual(page.entries(), ['2', '3', '4', '5', '6', '7', '8']);
    assert.equal(page.viewport.scrollTop, 5);
    assert.equal(page.requests.at(-1).cursor, 9);
});
