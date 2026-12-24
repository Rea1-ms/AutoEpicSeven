const assert = require('node:assert/strict');
const test = require('node:test');
const createRuntime = require('../../module/webui/assets/js/runtime.js');

function fakeWindow({permission = 'default', secure = true, electron = false, enabled = false,
    embedded = false, unsupported = false} = {}) {
    const elements = [];
    class Element {
        constructor() { this.children = []; this.attributes = {}; this.style = {}; this.listeners = {}; this.textContent = ''; elements.push(this); }
        get firstChild() { return this.children[0]; }
        closest() { return this.row; }
        setAttribute(key, value) { this.attributes[key] = value; }
        appendChild(child) { this.children.push(child); }
        querySelector(selector) { return this.children.find(child => Object.hasOwn(child.attributes, selector.slice(1, -1))) || null; }
        addEventListener(event, callback) { this.listeners[event] = callback; }
    }
    const header = new Element();
    header.id = 'pywebio-scope-header_title';
    const controls = new Element();
    const listeners = {};
    const sent = [];
    const notifications = [];
    const storage = new Map(enabled ? [['aes-system-notifications-enabled', 'true']] : []);
    function Notification(title, args) { notifications.push({title, args}); }
    Notification.permission = permission;
    Notification.requestPermission = async () => { win.requestCount++; Notification.permission = win.permissionResult; return win.permissionResult; };
    const win = {
        document: {title: 'AES', createElement: () => new Element(),
            querySelectorAll: selector => selector === '[data-aes-idle]' ? elements.filter(el => el.dataset?.aesIdle) : [controls],
            getElementById: id => elements.find(el => el.id === id) || null},
        navigator: {userAgent: electron ? 'Chrome Electron/30.0' : 'Chrome'},
        isSecureContext: secure, Notification: unsupported ? undefined : Notification,
        localStorage: {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)},
        addEventListener: (name, fn) => { listeners[name] = fn; },
        removeEventListener: (name, fn) => { if (listeners[name] === fn) delete listeners[name]; },
        setInterval: (fn, ms) => { if (ms === 1000) win.idleTick = fn; else win.tick = fn; return ms; },
        clearInterval: () => {},
        WebIO: {_state: {CurrentSession: {on_session_close: fn => { win.disconnect = fn; }}}},
        requestCount: 0, permissionResult: 'granted',
    };
    win.parent = electron || embedded ? {postMessage: (message, origin) => sent.push({message, origin})} : win;
    const runtime = createRuntime(win, {electron, chinese: true});
    const ready = (origin = 'null', source = win.parent, supported = true, windowFocused) => listeners.message({
        source, origin, data: {source: 'aes-runtime-host', type: 'ready', notificationSupported: supported, windowFocused},
    });
    return {win, runtime, controls, sent, notifications, ready, listeners};
}
const running = {config_name: 'aes', state: 'running', completed: 2, total: 5, task: 'Mail', task_label: '收取邮件'};
const notice = {id: 7, title: '完成', content: '测试正文'};

test('only a trusted desktop host can change whether the log view is focused', () => {
    const {win, ready} = fakeWindow({electron: true});
    const focus = [];
    win.aesLog = {setHostFocused: focused => focus.push(focused)};
    ready('https://example.com', win.parent, true, false);
    ready('null', {}, true, true);
    ready('null', win.parent, true, false);
    ready('null', win.parent, true, true);
    ready();
    assert.deepEqual(focus, [false, true]);
});

test('real progress updates title and header; waiting restores title and page replacement works', () => {
    const {win, runtime} = fakeWindow();
    runtime.update(running, []);
    assert.equal(win.document.title, '[40%] AES');
    assert.equal(win.document.getElementById('aes-runtime-progress').textContent, '已处理 2/5 项任务 · 收取邮件');
    runtime.update({...running, total: null}, []);
    assert.equal(win.document.title, '[运行中] AES');
    runtime.update({...running, state: 'waiting'}, []);
    assert.equal(win.document.title, 'AES');
    runtime.stop();
});

test('standalone tools show a percentage only when their own total is known', () => {
    const {win, runtime, ready, sent} = fakeWindow({electron: true});
    ready();
    const tool = {...running, completed: 0, total: 1, task: 'AutomatonTower', task_label: '欧多马顿塔'};
    const status = () => win.document.getElementById('aes-runtime-progress').textContent;
    runtime.update({...tool, task_detail: {standalone: true, metrics: {floor: [18, null]}}}, []);
    assert.equal(win.document.title, '[运行中] AES');
    assert.equal(status(), '欧多马顿塔 · 第 18 层');
    assert.equal(sent.at(-1).message.progress.total, null);

    runtime.update({...tool, task: 'Episode', task_label: '剧情推进',
        task_detail: {standalone: true, metrics: {stages: [5, null]}}}, []);
    assert.equal(win.document.title, '[运行中] AES');
    assert.equal(status(), '剧情推进 · 已完成 5 个剧情节点');

    runtime.update({...tool, task: 'DimensionalExploration', task_label: '次元探查',
        task_detail: {standalone: true, metrics: {runs: [2, 3]}}}, []);
    assert.equal(win.document.title, '[66%] AES');
    assert.equal(status(), '次元探查 · 已结算 2/3 轮 (66%)');

    const reroll = {...tool, task: 'EquipmentReroll', task_label: '装备副属性刷新',
        task_detail: {standalone: true, metrics: {points: [60, 200]}}};
    runtime.update(reroll, []);
    assert.equal(win.document.title, '[30%] AES');
    assert.equal(status(), '装备副属性刷新 · 已消耗 60/200 点 (30%)');
    assert.equal(sent.at(-1).message.progress.completed, 60);
    assert.equal(sent.at(-1).message.progress.total, 200);
    runtime.update({...reroll, state: 'completed'}, []);
    assert.equal(win.document.title, 'AES');
    assert.match(status(), /60\/200 点 \(30%\)/);
    runtime.stop();
});

test('shop purchase goals appear separately while the batch total stays in the title', () => {
    const {win, runtime} = fakeWindow();
    runtime.update({...running, task: 'SecretShop', task_label: '秘密商店',
        task_detail: {standalone: false, metrics: {covenant: [11, 10], mystic: [1, 2]}}}, []);
    assert.equal(win.document.title, '[40%] AES');
    assert.equal(win.document.getElementById('aes-runtime-progress').textContent,
        '已处理 2/5 项任务 · 秘密商店 · 圣约书签购买 11/10 次 (100%) · 神秘奖牌购买 1/2 次 (50%)');
    runtime.stop();
});

test('fixed task details appear in the desktop web view alongside scheduler progress', () => {
    const {win, runtime, ready, sent} = fakeWindow({electron: true});
    ready();
    const cases = [
        ['Arena', '竞技场', {battles: [5, 10]}, '已结算 5/10 场 (50%)'],
        ['Gacha', '召唤', {summons: [10, 20]}, '已召唤 10/20 抽 (50%)'],
        ['SanctuaryMonthly', '圣域月常', {deposits: [2, 5], purifies_remaining: [39, null]},
            '保管箱已存 2/5 格 (40%) · 还可净化 39 次'],
        ['SanctuaryMonthly', '圣域月常', {deposits: [2, 5], purifies_remaining: [0, null]},
            '保管箱已存 2/5 格 (40%) · 还可净化 0 次'],
    ];
    for (const [task, task_label, metrics, label] of cases) {
        runtime.update({...running, task, task_label, task_detail: {standalone: false, metrics}}, []);
        assert.equal(win.document.title, '[40%] AES');
        assert.equal(win.document.getElementById('aes-runtime-progress').textContent,
            '已处理 2/5 项任务 · ' + task_label + ' · ' + label);
        assert.equal(sent.at(-1).message.progress.completed, 2);
        assert.equal(sent.at(-1).message.progress.total, 5);
    }
    runtime.stop();
});

test('browser stays unregistered until a direct enable click grants permission; duplicate notices display once', async () => {
    const {win, runtime, controls, notifications} = fakeWindow();
    assert.equal(runtime.clientKind(), null);
    runtime.update(running, [notice]);
    assert.equal(win.requestCount, 0);
    assert.equal(notifications.length, 0);
    await controls.querySelector('[data-aes-notification-enable]').listeners.click();
    assert.equal(win.requestCount, 1);
    assert.equal(runtime.clientKind(), 'browser');
    runtime.update(running, [notice, notice]);
    assert.equal(notifications.length, 1);
    win.Notification.permission = 'denied';
    assert.equal(runtime.clientKind(), null);
    runtime.update(running, [{...notice, id: 8}]);
    assert.equal(notifications.length, 1);
    runtime.stop();
});

test('existing browser grant alone does not opt in; remembered opt-in survives reload', () => {
    const first = fakeWindow({permission: 'granted'});
    assert.equal(first.runtime.clientKind(), null);
    const next = fakeWindow({permission: 'granted', enabled: true});
    assert.equal(next.runtime.clientKind(), 'browser');
    first.runtime.stop(); next.runtime.stop();
});

test('denied, insecure, unsupported and ordinary embedded browsers never request permission', async () => {
    for (const options of [{permission: 'denied'}, {secure: false}, {unsupported: true}, {embedded: true}]) {
        const {win, runtime} = fakeWindow(options);
        await runtime.enableNotifications();
        assert.equal(win.requestCount, 0);
        assert.equal(runtime.clientKind(), null);
        runtime.stop();
    }
});

test('untrusted parents cannot enable desktop handling or receive progress and notifications', () => {
    const browser = fakeWindow({embedded: true});
    browser.ready();
    browser.runtime.update(running, [notice]);
    assert.equal(browser.runtime.clientKind(), null);
    assert.equal(browser.sent.length, 0);
    const desktop = fakeWindow({electron: true});
    desktop.ready('https://attacker.example');
    desktop.ready('null', {});
    desktop.runtime.update(running, [notice]);
    assert.equal(desktop.runtime.clientKind(), null);
    assert.equal(desktop.sent.length, 0);
    browser.runtime.stop(); desktop.runtime.stop();
});

test('trusted desktop handshake routes notifications and progress without requesting browser permission', async () => {
    const {win, runtime, ready, sent, notifications} = fakeWindow({electron: true});
    ready();
    assert.equal(runtime.clientKind(), 'electron');
    await runtime.enableNotifications();
    runtime.update(running, [notice, notice]);
    assert.equal(win.requestCount, 0);
    assert.equal(notifications.length, 0);
    assert.equal(sent.filter(item => item.message.type === 'notification').length, 1);
    assert.equal(sent[0].origin, '*');
    win.disconnect();
    assert.equal(runtime.clientKind(), null);
    assert.equal(win.document.title, 'AES');
    assert.equal(sent.at(-1).message.progress.state, 'stopped');
});

test('local development host uses its precise origin and cannot change it later', () => {
    const {runtime, ready, sent} = fakeWindow({electron: true});
    ready('http://localhost:5173');
    runtime.update(running, []);
    assert.equal(sent[0].origin, 'http://localhost:5173');
    ready('http://127.0.0.1:5173');
    runtime.update(running, []);
    assert.equal(sent.at(-1).origin, 'http://localhost:5173');
    runtime.stop();
});

test('unsupported desktop notification capability does not claim a notification recipient', () => {
    const {runtime, ready, sent} = fakeWindow({electron: true});
    ready('null', undefined, false);
    assert.equal(runtime.clientKind(), null);
    runtime.update(running, [notice]);
    assert.equal(sent.filter(item => item.message.type === 'progress').length, 1);
    assert.equal(sent.filter(item => item.message.type === 'notification').length, 0);
    runtime.stop();
});

test('notification delivery errors disable the receiver and are visible to the user', async () => {
    const {win, runtime, controls} = fakeWindow({permission: 'granted', enabled: true});
    function BrokenNotification() { throw new Error('system unavailable'); }
    BrokenNotification.permission = 'granted';
    win.Notification = BrokenNotification;
    runtime.update(running, [notice]);
    assert.equal(runtime.clientKind(), null);
    assert.match(controls.querySelector('[data-aes-notification-status]').textContent, /发送失败/);
    runtime.stop();
});

test('idle details stay outside the layout and open on row hover or keyboard focus', () => {
    const {win, runtime, listeners} = fakeWindow();
    const panel = win.document.createElement('div');
    const title = win.document.createElement('p');
    const row = win.document.createElement('div');
    panel.dataset = {aesIdle: 'forge', label: '铁匠铺', config: 'aes'};
    panel.row = row;
    panel.isConnected = row.isConnected = true;
    panel.offsetWidth = 270;
    panel.offsetHeight = 95;
    win.innerWidth = 790;
    win.innerHeight = 480;
    row.getBoundingClientRect = () => ({left: 20, right: 260, top: 410, bottom: 458, height: 48});
    row.matches = () => false;
    row.querySelector = () => title;
    const progress = {...running, task_detail: {idle_tasks: {forge: {mode: 'smart', state: 'waiting'}}}};
    runtime.update(progress, []);
    win.idleTick();
    assert.equal(title.children.length, 1);
    const dot = title.firstChild;
    assert.equal(dot.attributes['aria-describedby'], panel.id);
    assert.equal(panel.dataset.open, undefined);
    row.listeners.pointerenter({pointerType: 'mouse'});
    assert.equal(panel.dataset.open, '');
    assert.equal(panel.style.left, '268px');
    assert.equal(panel.style.top, '377px');
    win.innerWidth = 360;
    listeners.resize();
    assert.equal(panel.style.top, '307px');
    row.listeners.pointerleave();
    assert.equal(panel.dataset.open, undefined);
    dot.listeners.focus();
    assert.equal(panel.dataset.open, '');
    listeners.keydown({key: 'Escape'});
    assert.equal(panel.dataset.open, undefined);
    dot.listeners.click();
    assert.equal(panel.dataset.open, '');
    runtime.update(running, []);
    assert.equal(panel.dataset.open, undefined);
    assert.equal(dot.hidden, true);
    runtime.stop();
});

test('idle rows show the last confirmed inventory and an independent countdown in both clients', () => {
    for (const electron of [false, true]) {
        const {win, runtime, ready, sent} = fakeWindow({electron});
        if (electron) ready();
        const panel = win.document.createElement('div');
        panel.dataset = {aesIdle: 'idle_artena_forge', label: '铁匠铺', config: 'aes'};
        const future = Date.now() / 1000 + 90;
        const snapshot = {mode: 'smart', state: 'waiting', check_at: future, storage: [59, 245]};
        const show = (item, overrides = {}) => runtime.update({
            ...running, state: 'waiting', task: '', completed: 0, total: null, ...overrides,
            task_detail: {idle_tasks: {idle_artena_forge: item}},
        }, []);
        show(snapshot);
        const [name, state, check, timer, details] = panel.children;
        assert.equal(panel.hidden, false);
        assert.equal(name.textContent, '铁匠铺 · 智能挂机');
        assert.equal(state.textContent, '等待中');
        assert.match(check.textContent, /^复查 /);
        assert.equal(timer.textContent, '01:30');
        assert.equal(details.textContent, '上次库存 59/245');
        panel.dataset.regular = String(future + 3600);
        show(snapshot);
        assert.match(check.textContent, /^常规 /);
        assert.equal(timer.textContent, '复查 01:30');
        delete panel.dataset.regular;
        const fullAt = future + 30;
        show({...snapshot, full_at: fullAt}, running);
        assert.ok(details.textContent.includes('预计满仓 ' + new Date(fullAt * 1000).toTimeString().slice(0, 8)));
        assert.notEqual(details.textContent.slice(-8), check.textContent.slice(-8));
        assert.equal(win.document.title, '[40%] AES');
        if (electron) assert.deepEqual([sent.at(-1).message.progress.completed, sent.at(-1).message.progress.total], [2, 5]);
        show({...snapshot, check_at: 1});
        assert.equal(timer.textContent, '已到点');
        assert.equal(state.textContent, '等待空闲');
        show({...snapshot, state: 'paused'}, running);
        assert.equal(state.textContent, '让出调度');
        show({mode: 'accelerated', state: 'forging'});
        assert.equal(win.document.getElementById('aes-runtime-progress').textContent, '锻造中');
        assert.equal(state.textContent, '锻造中');
        assert.equal(timer.textContent + check.textContent + details.textContent, '');
        show({mode: 'normal', state: 'waiting'});
        assert.equal(state.textContent, '等满仓提示');
        show(snapshot, {config_name: 'another'});
        assert.equal(panel.hidden, true);
        show(snapshot, {state: 'stopped'});
        assert.equal(panel.hidden, true);
        show(snapshot);
        const replacement = win.document.createElement('div');
        replacement.dataset = panel.dataset;
        win.idleTick();
        assert.equal(replacement.children[0].textContent, name.textContent);
        runtime.update(running, []);
        assert.equal(panel.hidden, true);
        assert.equal(replacement.hidden, true);
        runtime.stop();
    }
});
