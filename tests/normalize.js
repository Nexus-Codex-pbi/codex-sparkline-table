// DOM normaliser, injected into the page. Serialises the host subtree depth-first, one line
// per element: indentation, lower-case tag, attributes sorted by name as name="value", then
// trimmed non-empty text nodes on their own lines.
// The ONLY transformation: decimal literals inside attribute values are rounded to 2 decimal
// places with trailing zeros stripped. Nothing is removed (see tests/README.md).
window.stSerialize = function (hostId = 'host') {
    const round = value => value.replace(/-?\d+\.\d+/g, m => {
        let s = Number(m).toFixed(2).replace(/\.?0+$/, '');
        if (s === '-0') s = '0';
        return s;
    });
    const lines = [];
    const visit = (node, depth) => {
        const pad = '  '.repeat(depth);
        if (node.nodeType === 3) {
            const text = node.textContent.trim();
            if (text) lines.push(`${pad}"${text}"`);
            return;
        }
        if (node.nodeType !== 1) return;
        const attrs = Array.from(node.attributes).sort((a, b) => a.name < b.name ? -1 : a.name > b.name ? 1 : 0)
            .map(a => `${a.name}="${round(a.value)}"`).join(' ');
        lines.push(`${pad}<${node.tagName.toLowerCase()}${attrs ? ' ' + attrs : ''}>`);
        node.childNodes.forEach(child => visit(child, depth + 1));
    };
    visit(document.getElementById(hostId), 0);
    return lines.join('\n') + '\n';
};

// Legacy view (Desktop fix round 2): the registered deltas in tests/registered_deltas.json each name an INVERSE
// transform applied to a clone of the host before it is serialised, so a head render can be compared with main's
// DOM line for line. Each transform is narrow and undoes exactly one registered change; stLegacyView reports which
// transforms changed something, so a transform that fires where it is not registered (or never fires) is visible.
window.stLegacyView = function (transforms, hostId = 'host') {
    const live = document.getElementById(hostId);
    const clone = live.cloneNode(true);
    const fired = {};
    const mark = id => { fired[id] = (fired[id] || 0) + 1; };
    const want = new Set(transforms.map(t => t.id));
    const opts = Object.fromEntries(transforms.map(t => [t.id, t]));
    if (want.has('grid-split')) {
        // main: one <table role="grid" aria-*> holding colgroup, thead, tbody, inside the container; head: a
        // div.st-grid role="grid" with the header table in .st-table-head and the body table in .st-table-body
        clone.querySelectorAll('.st-grid').forEach(grid => {
            const body = grid.querySelector(':scope > .st-table-body > table');
            const head = grid.querySelector(':scope > .st-table-head > table');
            if (!body || !head) return;
            const thead = head.querySelector(':scope > thead');
            if (thead) body.insertBefore(thead, body.querySelector(':scope > tbody'));
            body.removeAttribute('role');
            for (const name of ['role', 'aria-label', 'aria-multiselectable']) {
                if (grid.hasAttribute(name)) body.setAttribute(name, grid.getAttribute(name));
            }
            body.querySelectorAll('tr[role="row"]').forEach(tr => tr.removeAttribute('role'));
            body.querySelectorAll('th[role="columnheader"]').forEach(th => th.removeAttribute('role'));
            // .st-body-message (no-rows) lives in the body box; it is its own delta, kept for that transform
            const message = grid.querySelector(':scope > .st-table-body > .st-body-message');
            grid.replaceWith(body);
            if (message) body.after(message);
            mark('grid-split');
        });
    }
    if (want.has('handle-title')) {
        clone.querySelectorAll('.col-resize-handle').forEach(h => {
            if (!h.hasAttribute('title') && h.hasAttribute('aria-label')) { h.setAttribute('title', h.getAttribute('aria-label')); mark('handle-title'); }
        });
    }
    if (want.has('title-tooltip')) {
        clone.querySelectorAll('.sparkline-table-title[title]').forEach(t => { t.removeAttribute('title'); mark('title-tooltip'); });
    }
    if (want.has('no-rows-message')) {
        clone.querySelectorAll('.st-body-message').forEach(m => { m.remove(); mark('no-rows-message'); });
    }
    if (want.has('missing-fields-message')) {
        const map = opts['missing-fields-message'].text || {};
        clone.querySelectorAll('.empty-state').forEach(e => {
            for (const node of e.childNodes) {
                if (node.nodeType === 3 && Object.prototype.hasOwnProperty.call(map, node.textContent)) {
                    node.textContent = map[node.textContent]; mark('missing-fields-message');
                }
            }
        });
    }
    const holder = document.createElement('div');
    holder.id = '__st_legacy_view';
    holder.style.display = 'none';
    // serialise the clone under the host's own id so the lines match a main render
    clone.id = hostId;
    holder.appendChild(clone);
    document.body.appendChild(holder);
    live.id = '__st_live';
    const text = window.stSerialize(hostId);
    live.id = hostId;
    holder.remove();
    return { dom: text, fired };
};
