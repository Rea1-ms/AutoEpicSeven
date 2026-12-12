/* Progress and system notifications survive PyWebIO page changes. */
(function (root, createRuntime) {
    if (typeof module === 'object' && module.exports) {
        module.exports = createRuntime;
    } else {
        if (root.aesRuntime) root.aesRuntime.stop();
        root.aesRuntime = createRuntime(root, runtimeOptions);
    }
}(typeof window === 'undefined' ? null : window, function (win, options) {
    'use strict';
    const doc = win.document;
    const originalTitle = doc.title;
    const text = (zh, en) => options.chinese ? zh : en;
    const storageKey = 'aes-system-notifications-enabled';
    let enabled = false;
    let closed = false;
    let permissionPending = false;
    let notificationFailed = false;
    let hostOrigin = null;
    let hostSeen = 0;
    let hostSupported = false;
    let lastUpdate = Date.now();
    let currentProgress = null;
    const seenNotifications = new Set();
    const desktop = Boolean(options.electron && /Electron\//.test(win.navigator.userAgent)
        && win.parent !== win);
    try { enabled = win.localStorage.getItem(storageKey) === 'true'; } catch (_) { /* private mode */ }

    function browserAvailable() {
        return win.parent === win && win.isSecureContext && typeof win.Notification === 'function';
    }

    function hostAlive() {
        return desktop && hostOrigin !== null && Date.now() - hostSeen < 10000;
    }

    function clientKind() {
        if (closed || notificationFailed) return null;
        if (desktop) return hostAlive() && hostSupported ? 'electron' : null;
        return enabled && browserAvailable() && win.Notification.permission === 'granted' ? 'browser' : null;
    }

    function sendHost(message) {
        if (!hostAlive()) return;
        // Production Electron loads its trusted renderer from file://. That
        // opaque origin cannot be a postMessage targetOrigin. Only this already
        // validated parent receives the wildcard reply; ordinary embedded pages
        // never pass desktop/source/origin checks and never receive any data.
        const target = hostOrigin === 'null' || hostOrigin === 'file://' ? '*' : hostOrigin;
        win.parent.postMessage(Object.assign({source: 'aes-runtime'}, message), target);
    }

    function trustedHostOrigin(origin) {
        if (origin === 'null' || origin === 'file://') return true;
        try {
            const url = new URL(origin);
            return (url.protocol === 'http:' || url.protocol === 'https:')
                && ['localhost', '127.0.0.1'].includes(url.hostname);
        } catch (_) { return false; }
    }

    function onHostMessage(event) {
        const data = event.data;
        if (!desktop || event.source !== win.parent || !trustedHostOrigin(event.origin)
            || !data || data.source !== 'aes-runtime-host' || data.type !== 'ready'
            || typeof data.notificationSupported !== 'boolean') return;
        if (hostOrigin !== null && hostOrigin !== event.origin) return;
        hostOrigin = event.origin;
        hostSeen = Date.now();
        hostSupported = data.notificationSupported;
        if (typeof data.windowFocused === 'boolean') win.aesLog?.setHostFocused(data.windowFocused);
        if (currentProgress && !closed) sendProgress(currentProgress);
        renderControls();
    }

    function notificationStatus() {
        if (closed) return text('连接已断开，恢复连接后继续接收通知。', 'Disconnected; notifications resume after reconnecting.');
        if (desktop) {
            if (!hostAlive()) return text('正在连接桌面通知。', 'Connecting to desktop notifications.');
            return hostSupported ? text('桌面系统通知已就绪。', 'Desktop system notifications are ready.')
                : text('当前系统不支持桌面通知。', 'Desktop notifications are unavailable on this system.');
        }
        if (win.parent !== win) return text('请在独立浏览器窗口中启用通知。', 'Open this page in its own browser window to enable notifications.');
        if (!win.isSecureContext) return text('浏览器通知需要安全连接或本机地址。', 'Browser notifications require a secure connection or localhost.');
        if (typeof win.Notification !== 'function') return text('此浏览器不支持系统通知。', 'This browser does not support system notifications.');
        if (notificationFailed) return text('系统通知发送失败，请检查浏览器设置后重新启用。', 'Notification delivery failed; check browser settings and enable it again.');
        if (win.Notification.permission === 'denied') return text('通知权限已被拒绝，请在浏览器网站设置中允许。', 'Notifications are blocked; allow them in browser site settings.');
        if (clientKind() === 'browser') return text('浏览器系统通知已启用，请保持网页打开。', 'Browser system notifications are enabled; keep this page open.');
        return text('点击启用后，浏览器才会请求通知权限。', 'Enable notifications to request browser permission.');
    }

    function renderControls() {
        doc.querySelectorAll('[data-aes-notification-control]').forEach(container => {
            let status = container.querySelector('[data-aes-notification-status]');
            if (!status) {
                status = doc.createElement('div');
                status.setAttribute('data-aes-notification-status', '');
                container.appendChild(status);
                if (!desktop) {
                    const button = doc.createElement('button');
                    button.setAttribute('type', 'button');
                    button.className = 'btn btn-secondary btn-sm';
                    button.setAttribute('data-aes-notification-enable', '');
                    button.textContent = text('启用系统通知', 'Enable system notifications');
                    button.addEventListener('click', enableNotifications);
                    container.appendChild(button);
                }
            }
            status.textContent = notificationStatus();
            const button = container.querySelector('[data-aes-notification-enable]');
            if (button) button.disabled = closed || permissionPending || !browserAvailable()
                || win.Notification.permission === 'denied' || clientKind() === 'browser';
        });
    }

    async function enableNotifications() {
        if (desktop || closed || permissionPending || !browserAvailable()
            || win.Notification.permission === 'denied') return;
        permissionPending = true;
        try {
            // This function is attached directly to the DOM click handler. A
            // server-side button callback would lose the browser user gesture.
            const permission = win.Notification.permission === 'granted' ? 'granted'
                : await win.Notification.requestPermission();
            enabled = permission === 'granted';
            notificationFailed = false;
            try { win.localStorage.setItem(storageKey, String(enabled)); } catch (_) { /* private mode */ }
        } catch (_) {
            notificationFailed = true;
        } finally {
            permissionPending = false;
            renderControls();
        }
    }

    function reportedCounts(progress) {
        if (!progress.task_detail?.standalone) return [progress.completed, progress.total];
        const metrics = Object.values(progress.task_detail.metrics);
        if (metrics.length !== 1 || !metrics[0][1]) return [0, null];
        const [current, total] = metrics[0];
        return [Math.min(current, total), total];
    }

    function sendProgress(progress) {
        const [completed, total] = reportedCounts(progress);
        sendHost({type: 'progress', progress: {
            config_name: progress.config_name, state: progress.state,
            completed, total, task: progress.task,
        }});
    }

    const metricText = {
        battles: count => text(`已结算 ${count} 场`, `${count} battles settled`),
        summons: count => text(`已召唤 ${count} 抽`, `${count} summons`),
        deposits: count => text(`保管箱已存 ${count} 格`, `${count} deposit slots filled`),
        purifies_remaining: count => text(`还可净化 ${count} 次`, `${count} purifications remaining`),
        floor: count => text(`第 ${count} 层`, `Floor ${count}`),
        stages: count => text(`已完成 ${count} 个剧情节点`, `${count} story nodes completed`),
        runs: count => text(`已结算 ${count} 轮`, `${count} runs settled`),
        points: count => text(`已消耗 ${count} 点`, `${count} points spent`),
        refreshes: count => text(`已刷新 ${count} 次`, `${count} refreshes`),
        covenant: count => text(`圣约书签购买 ${count} 次`, `${count} Covenant Bookmark purchases`),
        mystic: count => text(`神秘奖牌购买 ${count} 次`, `${count} Mystic Medal purchases`),
    };

    function percentOf(current, total) {
        return Math.floor(100 * Math.min(current, total) / total);
    }

    const idleModes = {
        smart: text('智能挂机', 'Smart'),
        accelerated: text('加速挂机', 'Accelerated'),
        normal: text('普通', 'Normal'),
    };
    const idleStates = {
        starting: text('准备中', 'Starting'),
        running: text('运行中', 'Running'),
        forging: text('锻造中', 'Forging'),
        yielding: text('正在让出', 'Yielding'),
        paused: text('让出调度', 'Paused'),
        retry: text('等待重试', 'Retry pending'),
        waiting: text('等待中', 'Waiting'),
    };

    function clock(seconds, now) {
        const d = new Date(seconds * 1000);
        const time = d.toTimeString().slice(0, 8);
        return d.toDateString() === now.toDateString() ? time : `${d.getMonth() + 1}/${d.getDate()} ${time}`;
    }

    function countdown(seconds) {
        const minutes = Math.floor(seconds / 60);
        return String(minutes).padStart(2, '0') + ':' + String(seconds % 60).padStart(2, '0');
    }

    let openTip = null;
    const indicators = new WeakMap();

    function closeTip() {
        if (!openTip) return;
        const {panel} = openTip;
        openTip = null;
        delete panel.dataset.open;
        if (panel.isConnected) panel.hidePopover?.();
    }

    function placeTip() {
        if (!openTip) return;
        const {panel, row} = openTip;
        if (!panel.isConnected || !row.isConnected) return closeTip();
        const rect = row.getBoundingClientRect();
        const gap = 8;
        const width = panel.offsetWidth;
        const height = panel.offsetHeight;
        let x = rect.right + gap;
        let y = rect.top + (rect.height - height) / 2;
        if (x + width + gap > win.innerWidth) {
            x = Math.max(gap, Math.min(rect.left, win.innerWidth - width - gap));
            y = rect.bottom + height + gap * 2 <= win.innerHeight ? rect.bottom + gap : rect.top - height - gap;
        }
        panel.style.left = Math.round(x) + 'px';
        panel.style.top = Math.max(gap, Math.round(Math.min(y, win.innerHeight - height - gap))) + 'px';
    }

    function attachTip(panel) {
        const row = panel.closest('[id^="pywebio-scope-overview-task_"]');
        const title = row?.querySelector('p');
        if (!title) return;
        const dot = doc.createElement('button');
        dot.type = 'button';
        dot.className = 'aes-idle-dot';
        dot.setAttribute('aria-label', panel.dataset.label + text('详情', ' details'));
        panel.id = 'aes-tip-' + panel.dataset.aesIdle;
        dot.setAttribute('aria-describedby', panel.id);
        title.appendChild(dot);
        indicators.set(panel, dot);
        const show = () => {
            if (closed || panel.hidden || openTip?.panel === panel) return;
            closeTip();
            openTip = {row, panel};
            panel.dataset.open = '';
            // Native popovers stay above the scrolling task list.
            panel.showPopover?.();
            placeTip();
        };
        const hide = () => { if (openTip?.panel === panel) closeTip(); };
        row.addEventListener('pointerenter', event => {
            if (event.pointerType !== 'touch') show();
        });
        row.addEventListener('pointerleave', hide);
        dot.addEventListener('focus', show);
        dot.addEventListener('click', show);
        dot.addEventListener('blur', hide);
        if (row.matches(':hover')) show();
    }

    function onTipKey(event) {
        if (event.key === 'Escape') closeTip();
    }

    function onTipScroll(event) {
        if (openTip && event.target.contains?.(openTip.row)) closeTip();
    }

    function renderIdle(progress) {
        const now = new Date();
        const tasks = progress?.task_detail?.idle_tasks;
        doc.querySelectorAll('[data-aes-idle]').forEach(panel => {
            const key = panel.dataset.aesIdle;
            const item = tasks?.[key];
            if (!item || progress.config_name !== panel.dataset.config
                || !['running', 'waiting'].includes(progress.state)) {
                if (openTip?.panel === panel) closeTip();
                panel.hidden = true;
                const dot = indicators.get(panel);
                if (dot) dot.hidden = true;
                return;
            }
            if (!panel.firstChild) {
                for (const name of ['name', 'state', 'check', 'countdown', 'details']) {
                    const field = doc.createElement('span');
                    field.className = 'aes-idle-' + name;
                    panel.appendChild(field);
                }
            }
            const [name, state, check, remaining, details] = panel.children;
            const set = (field, value) => {
                if (field.textContent !== value) field.textContent = value;
            };
            const mode = idleModes[item.mode];
            set(name, [panel.dataset.label, mode].filter(Boolean).join(' · '));
            let status = idleStates[item.state] || idleStates.waiting;
            if (item.state === 'waiting' && item.mode === 'normal') {
                status = text('等满仓提示', 'Awaiting badge');
            }
            const due = Number.isFinite(item.check_at);
            const seconds = due ? Math.ceil(item.check_at - now.getTime() / 1000) : 0;
            if (due && seconds <= 0 && item.state === 'waiting') status = text('等待空闲', 'Queued');
            set(state, status);
            const action = item.state === 'retry' ? text('重试', 'Retry') : text('复查', 'Check');
            const regular = Number(panel.dataset.regular);
            const first = due && Number.isFinite(regular) && item.check_at < regular;
            const regularTime = text('常规 ', 'Regular ') + (first ? clock(regular, now) : '');
            set(check, first ? regularTime : due ? action + ' ' + clock(item.check_at, now) : '');
            const timer = seconds > 0 ? countdown(seconds) : text('已到点', 'Due');
            set(remaining, due ? (first ? action + ' ' : '') + timer : '');
            const parts = [];
            if (Array.isArray(item.storage)) {
                parts.push(text('上次库存 ', 'Last stock ') + item.storage.join('/'));
            }
            if (Number.isFinite(item.full_at)) {
                parts.push(text('预计满仓 ', 'Est. full ') + clock(item.full_at, now));
            }
            set(details, parts.join(' · '));
            panel.dataset.state = item.state;
            panel.hidden = false;
            const dot = indicators.get(panel);
            if (dot) dot.hidden = false;
            else attachTip(panel);
        });
        placeTip();
    }

    function renderProgress(progress) {
        renderIdle(progress);
        const active = progress.state === 'running';
        const [current, total] = reportedCounts(progress);
        const known = Number.isFinite(total) && total > 0 && Number.isFinite(current) && current >= 0;
        const percent = known ? percentOf(current, total) : null;
        const running = text('运行中', 'Running');
        doc.title = active ? (known ? `[${percent}%] ` : `[${running}] `) + originalTitle : originalTitle;
        const parent = doc.getElementById('pywebio-scope-header_title');
        if (parent) {
            let status = doc.getElementById('aes-runtime-progress');
            if (!status) {
                status = doc.createElement('div');
                status.id = 'aes-runtime-progress';
                status.style.cssText = 'font-size:.75rem;text-align:center;opacity:.8;max-width:32rem';
                status.setAttribute('role', 'status');
                parent.appendChild(status);
            }
            const helper = Object.values(progress.task_detail?.idle_tasks || {})
                .find(item => ['starting', 'running', 'forging', 'yielding'].includes(item.state));
            const waiting = helper ? idleStates[helper.state] : text('等待调度', 'Waiting');
            const stateText = {waiting, error: text('执行中断', 'Interrupted'),
                stopped: progress.task_detail?.standalone ? text('已停止', 'Stopped') : '',
                completed: text('本轮执行结束', 'Current run finished')}[progress.state] || '';
            const details = [];
            if (active || progress.task_detail?.standalone) {
                for (const [key, [value, limit]] of Object.entries(progress.task_detail?.metrics ?? {})) {
                    if (!Object.hasOwn(metricText, key)) continue;
                    const count = limit > 0 ? `${value}/${limit}` : value;
                    const percentLabel = limit > 0 ? ` (${percentOf(value, limit)}%)` : '';
                    details.push(metricText[key](count) + percentLabel);
                }
            }
            const standalone = progress.task_detail?.standalone;
            const batchCount = known
                ? text(`已处理 ${Math.min(current, total)}/${total} 项任务`, `${Math.min(current, total)}/${total} tasks processed`)
                : running;
            const showTask = active || standalone;
            const statusText = active ? (standalone ? '' : batchCount) : stateText;
            status.textContent = [statusText, showTask ? progress.task_label : '', ...details]
                .filter(Boolean).join(' · ') || (active ? running : '');
            status.hidden = !status.textContent;
        }
    }

    function notify(notification) {
        if (!notification || !['string', 'number'].includes(typeof notification.id)
            || seenNotifications.has(notification.id)) return;
        const kind = clientKind();
        if (!kind) return;
        seenNotifications.add(notification.id);
        if (seenNotifications.size > 200) seenNotifications.delete(seenNotifications.values().next().value);
        if (kind === 'electron') {
            sendHost({type: 'notification', notification});
        } else {
            try {
                new win.Notification(notification.title || 'AES', {
                    body: notification.content || '', tag: `aes-${notification.id}`,
                });
            } catch (_) {
                notificationFailed = true;
                renderControls();
            }
        }
    }

    function update(progress, notifications) {
        if (closed) return;
        lastUpdate = Date.now();
        currentProgress = progress;
        renderProgress(progress);
        sendProgress(progress);
        (notifications || []).forEach(notify);
        renderControls();
    }

    function clearProgress() {
        currentProgress = {config_name: '', state: 'stopped', completed: 0, total: null, task: ''};
        renderProgress(currentProgress);
        sendProgress(currentProgress);
    }

    function stop() {
        if (closed) return;
        clearProgress();
        closed = true;
        closeTip();
        win.removeEventListener('keydown', onTipKey);
        win.removeEventListener('resize', placeTip);
        win.removeEventListener('scroll', onTipScroll, true);
        win.clearInterval(idleTimer);
        win.clearInterval(watchdog);
        win.removeEventListener('message', onHostMessage);
        win.removeEventListener('pagehide', stop);
        renderControls();
    }

    win.addEventListener('keydown', onTipKey);
    win.addEventListener('resize', placeTip);
    win.addEventListener('scroll', onTipScroll, true);
    win.addEventListener('message', onHostMessage);
    win.addEventListener('pagehide', stop);
    if (win.WebIO && win.WebIO._state && win.WebIO._state.CurrentSession) {
        win.WebIO._state.CurrentSession.on_session_close(stop);
    }
    // The current snapshot also serves a newly mounted overview after navigation.
    const idleTimer = win.setInterval(() => {
        if (currentProgress?.task_detail?.idle_tasks) renderIdle(currentProgress);
    }, 1000);
    const watchdog = win.setInterval(() => {
        if (Date.now() - lastUpdate > 15000) clearProgress();
        renderControls();
    }, 3000);
    renderControls();
    return {clientKind, update, stop, enableNotifications};
}));
