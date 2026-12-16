(function (root, createLog) {
    if (typeof module === 'object' && module.exports) {
        module.exports = createLog;
    } else {
        root.aesLog?.stop();
        root.aesLog = createLog(root);
    }
}(typeof window === 'undefined' ? null : window, function (win) {
    'use strict';
    const doc = win.document;
    let view;
    let hostFocused = true;

    function requestBatch() {
        win.WebIO.pushData({id: view.id, generation: view.generation,
            cursor: view.active ? view.cursor : null}, view.callbackId);
    }

    function syncVisibility() {
        if (!view) return;
        if (!doc.getElementById(view.id)) {
            view = null;
            return;
        }
        const active = !doc.hidden && hostFocused;
        if (active === view.active) return;
        view.active = active;
        view.generation += 1;
        requestBatch();
    }

    function mount(id, scope, callbackId, maxEntries) {
        const viewport = doc.getElementById(scope);
        const body = doc.getElementById(id);
        if (!viewport || !body || !viewport.contains(body)) return;
        // Trimming restores the position explicitly when the reader is above the bottom.
        viewport.style.overflowAnchor = 'none';
        view = {id, scope, callbackId, maxEntries, cursor: 0, generation: 0, active: false};
        syncVisibility();
    }

    function append(id, generation, start, entries, keepBottom) {
        if (!view || view.id !== id || view.generation !== generation || !view.active
            || doc.hidden || !hostFocused || start < view.cursor || entries.length === 0) return;
        const body = doc.getElementById(id);
        if (!body) return;
        const viewport = doc.getElementById(view.scope);
        const oldTop = viewport.scrollTop;
        const follow = keepBottom && viewport.scrollHeight - viewport.clientHeight - oldTop <= 2;
        // A gap means earlier records were skipped on resume or have expired.
        // Keep the displayed sequence continuous across both cases.
        const gap = start > view.cursor;
        const oldCount = body.childElementCount;
        const discard = gap ? oldCount : Math.max(0, oldCount + entries.length - view.maxEntries);
        let removedHeight = 0;
        if (!follow && !gap && discard && oldTop > 0) {
            removedHeight = body.children[discard].getBoundingClientRect().top
                - body.firstElementChild.getBoundingClientRect().top;
        }

        const batch = doc.createDocumentFragment();
        for (const html of entries) {
            const row = doc.createElement('div');
            row.innerHTML = html;
            batch.appendChild(row);
        }
        if (gap) {
            body.replaceChildren(batch);
        } else {
            for (let i = 0; i < discard; i += 1) body.firstElementChild.remove();
            body.appendChild(batch);
        }
        if (follow) viewport.scrollTop = viewport.scrollHeight;
        else if (gap || removedHeight) viewport.scrollTop = Math.max(0, gap ? 0 : oldTop - removedHeight);
        view.cursor = start + entries.length;
        requestBatch();
    }

    function setHostFocused(focused) {
        if (focused === hostFocused) return;
        hostFocused = focused;
        syncVisibility();
    }

    function stop() {
        doc.removeEventListener('visibilitychange', syncVisibility);
        win.removeEventListener('pagehide', stop);
        view = null;
    }

    doc.addEventListener('visibilitychange', syncVisibility);
    win.addEventListener('pagehide', stop);
    win.WebIO._state.CurrentSession.on_session_close(stop);
    return {mount, append, setHostFocused, stop};
}));
