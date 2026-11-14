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
