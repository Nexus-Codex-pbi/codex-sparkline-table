// Synthetic Power BI host for the Sparkline Table test harness. Runs in the page, next to the compiled
// bundle (window.ReviewVisual.Visual). Adapted from the pbiProgressBarCard harness (feat/abc-classification);
// nothing is imported from it. This file never reaches the .pbiviz package (tests/package_check.sh greps
// the unzipped package for the sentinel below).
const ST_HARNESS_SENTINEL = "ST_HARNESS_SENTINEL_9c31";

(function () {
    const TAGS = {
        '@@undef': undefined, '@@Inf': Infinity, '@@-Inf': -Infinity, '@@NaN': NaN,
        '@@MAX': Number.MAX_VALUE, '@@-MAX': -Number.MAX_VALUE, '@@false': false, '@@true': true,
    };
    // JSON cannot carry undefined / Infinity / NaN / Date: decode tagged strings.
    // '@@date:2026-01-05' -> a Date at UTC midnight (the page runs with timezone UTC).
    // Desktop-shaped dates (fix round 1), built in the page's own time zone: '@@local:2025-01-01' a Date at LOCAL
    // midnight, '@@isolocal:' that Date's ISO string ("2024-12-31T13:30:00.000Z" in UTC+10:30, the shape Desktop
    // delivered), '@@epochlocal:' its epoch milliseconds.
    const decode = value => {
        if (typeof value !== 'string') return value;
        if (Object.prototype.hasOwnProperty.call(TAGS, value)) return TAGS[value];
        if (value.startsWith('@@date:')) return new Date(value.slice(7) + 'T00:00:00Z');
        const local = /^@@(local|isolocal|epochlocal):(\d{4})-(\d{2})-(\d{2})$/.exec(value);
        if (local) {
            const d = new Date(Number(local[2]), Number(local[3]) - 1, Number(local[4]));
            return local[1] === 'local' ? d : local[1] === 'isolocal' ? d.toISOString() : d.getTime();
        }
        return value;
    };
    const has = (r, key) => Object.prototype.hasOwnProperty.call(r, key);

    // fixture.columns: [{key, roles: ['rowCategory'], place: 'category'|'value', type: 'text'|'numeric'|'date',
    //                    format?, name?}], in delivery order within each place.
    // fixture.rows: [{<key>: value, ...}]  (a missing key reads as null)
    // fixture.categoryObjects: {<columnKey>: {<rowIndex>: objects}}  (per-instance fx overrides)
    function buildDataView(fixture, objects) {
        const rows = fixture.rows || [];
        const columns = [];
        const categories = [];
        const values = [];
        for (const col of fixture.columns || []) {
            const roles = {};
            for (const r of col.roles) roles[r] = true;
            const type = col.type === 'date' ? { dateTime: true } : col.type === 'text' ? { text: true } : { numeric: true };
            const source = {
                displayName: col.name || col.key, queryName: `t.${col.key}`, roles, type,
                format: col.format !== undefined ? col.format : (col.type === 'numeric' ? '#,0' : undefined),
                isMeasure: col.place === 'value',
            };
            columns.push(source);
            const data = rows.map(r => decode(has(r, col.key) ? r[col.key] : null));
            if (col.place === 'category') {
                const perRow = (fixture.categoryObjects || {})[col.key];
                const objs = perRow ? rows.map((_, i) => perRow[i]) : undefined;
                categories.push({ source, values: data, identity: rows.map((_, i) => ({ index: i })), objects: objs });
            } else {
                values.push({ source, values: data });
            }
        }
        values.grouped = () => [{ values }];
        const categorical = { values };
        if (categories.length) categorical.categories = categories;
        if (fixture.noValues) delete categorical.values;
        return { metadata: Object.assign({ columns, objects: objects || {} }, fixture.segment ? { segment: {} } : {}), categorical };
    }

    function makeHost(config, receipts) {
        const constant = !!config.constantIdentity;
        // An identity's key is the list of (column, ORIGINAL row index) pairs handed to withCategory, so a
        // composite (row category + bucket) identity is distinguishable from a row-only one, and an
        // identity built from a display index instead of the raw index reads wrong. constantIdentity makes
        // every key the same, for the negative control only.
        const canonOf = o => (o.canon !== undefined ? o.canon : o.getKey());
        const makeIdentity = (parts, measure) => {
            const key = constant ? 'const' : (measure ? `measure:${measure}` : parts.map(p => `${p.q}#${p.i}`).join('&'));
            // `canon` is the identity; getKey() is only its serialised text. equals() compares identities, so a restored
            // id (hostRestores, below) whose getKey() text differs still equals the row's own id, as in Desktop
            // (the bookmark class of Variance Waterfall 25aa359 / Annotated Trend 8fb45c8).
            return {
                parts, canon: key, getKey: () => key,
                equals: o => !!o && canonOf(o) === key,
                includes: o => !!o && canonOf(o) === key,
                hasIdentity: () => true,
                getSelector: () => ({ data: parts.map(p => ({ index: p.i })) }),
                getSelectorsByColumn: () => ({}),
            };
        };
        const makeBuilder = () => {
            const parts = [];
            let measure = null;
            const builder = {
                withTable: () => builder, withSeries: () => builder, withMatrixNode: () => builder,
                withMeasure: (m) => { measure = m; return builder; },
                withCategory: (column, i) => { parts.push({ q: column && column.source ? column.source.queryName : '?', i }); return builder; },
                createSelectionId: () => makeIdentity(parts.slice(), measure),
            };
            return builder;
        };
        const keysOf = id => Array.isArray(id) ? id.map(x => x && x.getKey ? x.getKey() : null) : [id && id.getKey ? id.getKey() : null];
        // fix round 3 (R3f): the host's selection can be preset (config.selectedKeys: what a fresh visual reads from
        // the selection manager) and pushed through the registered callback (inst.onSelect); select() with multi adds
        // to the selection, as the host does, and a plain select() replaces it
        const stub = key => ({ canon: key, getKey: () => key, equals: o => !!o && canonOf(o) === key, includes: o => !!o && canonOf(o) === key });
        let current = (config.selectedKeys || []).map(stub);
        let onSelect = null;
        const selection = {
            select: (id, multi) => {
                receipts.selectCalls.push({ keys: keysOf(id), isArray: Array.isArray(id), multi: !!multi });
                const ids = Array.isArray(id) ? id.slice() : [id];
                current = multi ? current.concat(ids.filter(x => !current.some(c => c.getKey() === x.getKey()))) : ids;
                return Promise.resolve(current);
            },
            clear: () => { receipts.clearCalls++; current = []; return Promise.resolve([]); },
            getSelectionIds: () => current,
            showContextMenu: (id, pos) => { receipts.contextMenus.push({ keys: id && id.getKey ? [id.getKey()] : [], empty: !(id && id.getKey), pos }); return Promise.resolve(); },
            registerOnSelectCallback: cb => { onSelect = cb; }, hasSelection: () => current.length > 0,
            hostSelects: keys => { current = keys.map(stub); if (onSelect) onSelect(current); },
            // a bookmark restore in Desktop: ids rebuilt from the saved selectors, EQUAL to the rows' ids with a
            // different getKey() text; they go to the callback and stay for getSelectionIds() on the next update
            hostRestores: keys => { current = keys.map(k => Object.assign(stub(k), { getKey: () => `restored|${k}` })); if (onSelect) onSelect(current); },
        };
        const hc = !!config.highContrast;
        const page = config.pageBackground || '#ffffff';
        const host = {
            colorPalette: {
                isHighContrast: hc,
                foreground: { value: hc ? (config.hcForeground || '#ffffff') : (config.paletteForeground || '#14141f') },
                background: { value: hc ? (config.hcBackground || '#000000') : page },
                hyperlink: { value: '#ffff00' }, foregroundSelected: { value: '#ffff00' },
                getColor: () => ({ value: '#0078d4' }),
            },
            locale: config.locale || 'en-US', allowInteractions: config.allowInteractions !== false,
            createSelectionIdBuilder: makeBuilder,
            createSelectionManager: () => selection,
            createLocalizationManager: () => ({ getDisplayName: key => (config.strings && config.strings[key] !== undefined) ? config.strings[key] : key }),
            tooltipService: {
                show: args => receipts.tooltipShows.push({
                    items: (args.dataItems || []).map(d => [d.displayName, d.value]),
                    keys: (args.identities || []).map(i => i.getKey()),
                    coordinates: args.coordinates || null,
                }),
                hide: () => { receipts.tooltipHides++; }, move: () => {}, enabled: () => true,
            },
            eventService: {
                renderingStarted: () => { receipts.started++; },
                renderingFinished: () => { receipts.finished++; },
                renderingFailed: (...args) => { receipts.failed.push(args.slice(1).map(v => String(v))); },
            },
            persistProperties: (p) => { receipts.persistCalls++; receipts.persisted.push(JSON.parse(JSON.stringify(p))); },
            applyJsonFilter: () => {}, launchUrl: () => {},
        };
        let resolveLicence;
        receipts.licence = new Promise(resolve => { resolveLicence = resolve; });
        const plans = config.licencePlans || { isLicenseInfoAvailable: true, isLicenseUnsupportedEnv: false, plans: [{ state: 1, spIdentifier: 'review-plan' }] };
        if (config.noLicenseManager) { setTimeout(resolveLicence, 0); return host; }
        const delay = config.licenceDelayMs || 0;
        const later = value => delay ? new Promise(resolve => setTimeout(() => resolve(value), delay)) : Promise.resolve(value);
        host.licenseManager = {
            getAvailableServicePlans: () => {
                receipts.licenceCalls++;
                if (config.licenceReject) return later(null).then(() => Promise.reject(new Error('licence service error'))).finally(() => setTimeout(resolveLicence, 0));
                return later(plans).then(p => { setTimeout(resolveLicence, 0); return p; });
            },
            notifyLicenseRequired: () => { receipts.licenceNotices++; return Promise.resolve(true); },
            notifyFeatureBlocked: () => { receipts.licenceNotices++; return Promise.resolve(true); },
            clearLicenseNotification: () => Promise.resolve(),
        };
        return host;
    }

    const instances = {};
    // config.viewMode (0 View, 1 Edit, 2 InFocusEdit; VisualUpdateOptions.viewMode in powerbi-visuals-api
    // 5.11) is passed only when a case sets it, so every other options object is unchanged.
    const optionsFor = config => Object.assign({
        type: 2, viewport: { width: config.width || 480, height: config.height || 260 },
        dataViews: config.noDataView ? [] : [buildDataView(config.fixture || {}, config.objects)],
    }, config.viewMode !== undefined ? { viewMode: config.viewMode } : {});

    // config: {width, height, pageBackground, highContrast, objects, fixture, constantIdentity, strings, ...}
    function mountVisual(config, hostId = 'host') {
        let root = document.getElementById(hostId);
        if (!root) {
            root = document.createElement('div');
            root.id = hostId;
            document.body.appendChild(root);
        }
        root.style.width = `${config.width || 480}px`;
        root.style.height = `${config.height || 260}px`;
        document.body.style.background = config.pageBackground || '#ffffff';
        const receipts = { failed: [], started: 0, finished: 0, selectCalls: [], clearCalls: 0, tooltipShows: [], tooltipHides: 0, contextMenus: [], persistCalls: 0, persisted: [], licenceCalls: 0, licenceNotices: 0 };
        const host = makeHost(config, receipts);
        const visual = new window.ReviewVisual.Visual({ element: root, host });
        const inst = { root, receipts, visual, config, host };
        // fix round 3 (R3f): the host changes the selection (a bookmark, another visual): the registered callback runs
        inst.onSelect = keys => host.createSelectionManager().hostSelects(keys);
        inst.onRestore = keys => host.createSelectionManager().hostRestores(keys);
        instances[hostId] = inst;
        inst.options = optionsFor(config);
        visual.update(inst.options);
        return true;
    }

    // Re-run update() with changed data / objects / size on a mounted instance.
    function updateVisual(hostId, change = {}) {
        const inst = instances[hostId];
        const config = Object.assign(inst.config, change);
        inst.root.style.width = `${config.width}px`;
        inst.root.style.height = `${config.height}px`;
        inst.options = optionsFor(config);
        inst.visual.update(inst.options);
    }

    const frame = () => new Promise(resolve => requestAnimationFrame(() => resolve()));
    // Settle rule: licence resolved, no running animations, two frames, 150 ms.
    async function settle(hostId = 'host') {
        const inst = instances[hostId];
        await inst.receipts.licence;
        await new Promise(r => setTimeout(r, 20));
        const deadline = Date.now() + 4000;
        while (document.getAnimations().length > 0 && Date.now() < deadline) await new Promise(r => setTimeout(r, 25));
        await frame(); await frame();
        await new Promise(r => setTimeout(r, 150));
        return true;
    }

    window.ST = { buildDataView, mountVisual, updateVisual, settle, instances, decode, sentinel: ST_HARNESS_SENTINEL };
})();
