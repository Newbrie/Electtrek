// Configuration constants matching backend behavior
const IGNORABLE_SEGMENTS = new Set(['', '.', 'undefined', 'null', 'PDS', 'WALKS', 'STREETS', 'DIVS', 'WARDS']);
const FILE_SUFFIXES = [
    '-PRINT.html', '-MAP.html', '-CAL.html', '-WALKS.html',
    '-STREETS.html', '-ZONES.html', '-PDS.html', '-DIVS.html', '-WARDS.html',
    '.html', '.htm',
];

const GROUP_SEGMENTS = new Set(['WARDS', 'DIVS', 'WALKS', 'STREETS']);
const TYPE_TO_GROUP = {
    ward: 'WARDS',
    division: 'DIVS',
    walk: 'WALKS',
    street: 'STREETS',
};
const GROUP_TO_TYPE = {
    WARDS: 'ward',
    DIVS: 'division',
    WALKS: 'walk',
    STREETS: 'street',
};

const TYPED_CHILD_INDEX = 4; // Index 4 (5th step): ward/division under constituency
const L5_CHILD_INDEX = 5;    // Index 5 (6th step): walk/street under ward/division

const isGroup = p => GROUP_SEGMENTS.has(String(p).toUpperCase());

/**
 * Clean file suffixes, or return null if ignorable/empty.
 */
function cleanPathPart(part) {
    if (!part) return null;
    const trimmed = String(part).trim();

    if (IGNORABLE_SEGMENTS.has(trimmed) || IGNORABLE_SEGMENTS.has(trimmed.toUpperCase())) {
        return null;
    }

    for (const suffix of FILE_SUFFIXES) {
        if (trimmed.endsWith(suffix)) {
            return null;
        }
    }

    return trimmed;
}

/**
 * Like stepify, but keeps WARDS/DIVS/WALKS/STREETS.
 * Drops empties, any .html/.htm/suffix filename and sequential duplicates.
 */
function stepifyTyped(pathStr) {
    if (!pathStr || typeof pathStr !== 'string') return [];
    const out = [];
    for (const raw of pathStr.trim().split('/')) {
        const part = raw.trim();
        if (!part || IGNORABLE_SEGMENTS.has(part)) continue;
        if (/\.html?$/i.test(part) || FILE_SUFFIXES.some(s => part.endsWith(s))) continue;
        if (out.length === 0 || out[out.length - 1] !== part) out.push(part);
    }
    return out;
}

/**
 * Infer target layer type ('street', 'walk', 'division', 'ward') from
 * path segments such as /STREETS/, /WALKS/, /DIVS/, or /WARDS/.
 */
function detectPathType(pathStr) {
    if (!pathStr || typeof pathStr !== 'string') return null;
    const upperParts = new Set(
        pathStr.split('/').map(p => p.trim().toUpperCase()).filter(Boolean)
    );
    for (const [seg, layerType] of [
        ['STREETS', 'street'],
        ['WALKS', 'walk'],
        ['DIVS', 'division'],
        ['WARDS', 'ward'],
    ]) {
        if (upperParts.has(seg)) return layerType;
    }
    return null;
}

/** Remove group headers: use for level counting and display, not for lookups. */
const untypedSteps = parts => parts.filter(p => !isGroup(p));

const ciKey = (obj, key) =>
    obj && typeof obj === 'object'
        ? Object.keys(obj).find(k => k.toUpperCase() === String(key).toUpperCase())
        : undefined;

const normalizeGroup = val => {
    if (!val) return null;
    const upper = String(val).toUpperCase();
    if (GROUP_SEGMENTS.has(upper)) return upper;
    return TYPE_TO_GROUP[String(val).toLowerCase()] || null;
};

/**
 * Insert WARDS/DIVS (index 4) and WALKS/STREETS (index 5) into a step list.
 * Supports optional `leafType` ('ward' | 'division' | 'walk' | 'street' or group name),
 * optional `l4Branch` ('ward' | 'division' or group name), and optional area `tree`
 * to resolve WARDS vs DIVS at index 4 when `l4Branch` isn't passed.
 */
function pathifyTyped(parts, { tree = null, leafType = null, l4Branch = null, fallback = null } = {}) {
    if (!Array.isArray(parts) || parts.length === 0) return '';

    const clean = parts.filter(p => p && !isGroup(p));
    if (clean.length === 0) return '';

    const resolvedLeaf = normalizeGroup(leafType);
    const l4FromPath = parts
        .map(p => String(p).toUpperCase())
        .find(p => p === 'DIVS' || p === 'WARDS');
    let resolvedL4 = normalizeGroup(l4Branch) || l4FromPath || normalizeGroup(fallback);

    // If tree is supplied and L4 isn't already known, look up WARD vs DIVS at TYPED_CHILD_INDEX
    if (!resolvedL4 && tree && clean.length > TYPED_CHILD_INDEX) {
        let node = tree;
        let i = 0;
        while (i < clean.length && node && ciKey(node, clean[i]) === undefined) i++;
        for (; i < TYPED_CHILD_INDEX && node; i++) {
            const k = ciKey(node, clean[i]);
            node = k === undefined ? null : node[k];
        }
        if (node) {
            const name = clean[TYPED_CHILD_INDEX];
            const hits = ['WARDS', 'DIVS'].filter(g => {
                const gk = ciKey(node, g);
                return gk !== undefined && ciKey(node[gk], name) !== undefined;
            });
            if (hits.length > 1) {
                console.warn(`pathifyTyped: "${name}" is both a ward and a division; using ${hits[0]}`);
            }
            if (hits.length) resolvedL4 = hits[0];
        }
    }

    const out = [clean[0]];
    const lastIdx = clean.length - 1;

    for (let idx = 1; idx < clean.length; idx++) {
        const part = clean[idx];
        let seg = null;

        if (idx === TYPED_CHILD_INDEX) {
            seg = resolvedL4 || (idx === lastIdx ? resolvedLeaf : null);
        } else if (idx === L5_CHILD_INDEX) {
            seg = idx === lastIdx ? resolvedLeaf : null;
        } else if (idx === lastIdx && resolvedLeaf) {
            seg = resolvedLeaf;
        }

        if (seg) out.push(seg);
        out.push(part);
    }

    return out.join('/');
}

window.stepifyTyped = stepifyTyped;
window.detectPathType = detectPathType;
window.untypedSteps = untypedSteps;
window.pathifyTyped = pathifyTyped;

// WARDS / DIVS are grouping segments in the typed area tree: they are shown as
// headers but have no map of their own, so they never get an "All" map button.
// WARDS / DIVS are grouping segments in the typed area tree: they are shown as
// headers but have no map of their own, so they never get an "All" map button.
// WARDS / DIVS / WALKS / PDS are grouping segments in the typed area tree:
// they are shown as headers but have no map of their own.
const TYPE_GROUPS = GROUP_SEGMENTS;
window.renderTreeSelector = function (tree, options = {}) {
    const {
        containerId,
        emptyMessage = 'No items available',
        accordionId,
        allLabel = name => `All of ${name}`,
        createButton,
        rootPath,               // real keys descended through to reach `tree`
        showLeafValues = false  // render scalar/array leaves (e.g. task tags) too
    } = options;

    const container = document.getElementById(containerId);
    if (!container) return;

    container.innerHTML = '';

    if (!tree || typeof tree !== 'object' ||
        Object.keys(tree).length === 0) {
        container.innerHTML =
            `<div class="small text-muted p-2">${emptyMessage}</div>`;
        return;
    }

    const isPlainObj = v => v !== null && typeof v === 'object' && !Array.isArray(v);
    const escapeHtml = s => String(s).replace(/[&<>"']/g, c => (
        { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    ));

    const acc = document.createElement('div');
    acc.className = 'accordion';
    acc.id = accordionId;

    let idCounter = 0;

    function renderLevel(node, parentElement, path = [], depth = 0) {
        if (!node || typeof node !== 'object') return;

        // Arrays of leaves become [name, null] entries so they render as buttons
        const entries = Array.isArray(node)
            ? node.map(v => [String(v), null])
            : Object.entries(node);

        entries.forEach(([name, children]) => {
            const currentPath = [...path, name];
            const isGroup = TYPE_GROUPS.has(name.toUpperCase());

            const hasChildren = showLeafValues
                ? (isPlainObj(children) && Object.keys(children).length > 0) ||
                  (Array.isArray(children) && children.length > 0)
                : isPlainObj(children) &&
                  Object.keys(children).length > 0 &&
                  Object.values(children).some(
                      val => typeof val === 'object' && val !== null
                  );

            const uniqueId = `${accordionId}-${idCounter++}`;

            // ---- Top level: Bootstrap accordion items ----
            if (depth === 0) {
                const item = document.createElement('div');
                item.className = 'accordion-item border-0 mb-1';

                item.innerHTML = `
                    <h2 class="accordion-header">
                        <button class="accordion-button collapsed py-2 shadow-none"
                                type="button"
                                data-bs-toggle="collapse"
                                data-bs-target="#${uniqueId}"
                                aria-expanded="false">
                            ${escapeHtml(name.replace(/_/g, ' '))}
                        </button>
                    </h2>
                    <div id="${uniqueId}" class="accordion-collapse collapse">
                        <div class="accordion-body p-0"></div>
                    </div>
                `;

                const body = item.querySelector('.accordion-body');

                if (!isGroup) {
                    createButton(
                        body, name, allLabel(name),
                        'fw-semibold', currentPath
                    );
                }

                if (hasChildren) {
                    renderLevel(children, body, currentPath, depth + 1);
                }

                parentElement.appendChild(item);
                return;
            }

            // ---- Nested levels ----
            const wrapper = document.createElement('div');
            wrapper.className = 'border-0';

            if (hasChildren) {
                const header = document.createElement('button');
                header.type = 'button';
                header.className =
                    'btn btn-sm w-100 text-start py-2 shadow-none';
                header.style.paddingLeft = `${1 + depth * 1.25}rem`;
                header.setAttribute('data-bs-toggle', 'collapse');
                header.setAttribute('data-bs-target', `#${uniqueId}`);
                header.setAttribute('aria-expanded', 'false');
                header.textContent = `▸ ${name.replace(/_/g, ' ')}`;

                const collapse = document.createElement('div');
                collapse.id = uniqueId;
                collapse.className = 'collapse';

                const list = document.createElement('div');
                list.className = 'list-group list-group-flush';

                if (!isGroup) {
                    createButton(
                        list, name, allLabel(name), '', currentPath
                    );
                }

                renderLevel(children, list, currentPath, depth + 1);

                collapse.appendChild(list);
                wrapper.appendChild(header);
                wrapper.appendChild(collapse);
            } else if (!isGroup) {
                // Leaf: show "L1 – Door knocking" when the value is a description
                const label = showLeafValues && typeof children === 'string' && children
                    ? `${name} – ${children}`
                    : name;

                createButton(wrapper, name, label, '', currentPath);
            }

            parentElement.appendChild(wrapper);
        });
    }

    // Start path: use the keys the caller actually descended through, so the
    // path and the tree can never drift apart. Fall back to the old
    // mapfile-based guess only if no rootPath was supplied.
    let startPath;
    if (Array.isArray(rootPath)) {
        startPath = [...rootPath];
    } else {
        startPath = typeof stepifyTyped === 'function'
            ? stepifyTyped(window.mapfile || '')
            : [];
        startPath.pop();
    }

    renderLevel(tree, acc, startPath);
    container.appendChild(acc);
};

function createMapButton(parentElement, nodeName, labelText, className, nodePath) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `btn btn-sm w-100 text-start py-1 px-3 ${className || ''}`;
    btn.textContent = labelText.replace(/_/g, ' ').toLowerCase().replace(/\b\w/g, c => c.toUpperCase());
    btn.onclick = async (e) => {
        e.preventDefault();
        e.stopPropagation();

        // nodePath may be an array (from renderTreeSelector) or a string
        const targetPath = Array.isArray(nodePath) ? nodePath.join('/') : String(nodePath);
        const leafNodeName = targetPath.split('/').pop();
        const prettyName = leafNodeName.replace(/_/g, ' ');
        const mapFilename = `${leafNodeName}-MAP.html`;
        const fetchPath = `${targetPath}/${mapFilename}`;

        const notLoaded = () => showDataNotLoaded(prettyName);

        try {
            const response = await fetch(`/transfer/${fetchPath}`, {
                method: 'GET',
                headers: { 'X-Requested-With': 'XMLHttpRequest' }
            });
            if (!response.ok) return notLoaded();

            const data = await response.json();
            if (!data.success || !data.map_url) return notLoaded();

            const mapIframe = document.getElementById('iframe1') || document.querySelector('iframe');
            if (mapIframe) mapIframe.src = data.map_url;

            window.currentNodePath = targetPath;
            window.mapfile = fetchPath;

            const displayElement = document.getElementById('display-path');
            if (displayElement) displayElement.innerText = prettyName;
        } catch (error) {
            console.error("❌ Error setting node path on backend:", error);
            notLoaded();
        }
    };

    parentElement.appendChild(btn);
}

function showDataNotLoaded(areaName) {
    alert(
        `No map is available for ${areaName}.\n\n` +
        `The elector data for this area hasn't been loaded yet. ` +
        `Please import the elector data for ${areaName} and try again.`
    );
}




function createAreaButton(list, AreaCode, displayName, indentClass = '', nodePath) {
  // Typed Geo_index path is the unique id; fall back to the bare name if none is supplied
  const code = Array.isArray(nodePath) ? nodePath.join('/') : (nodePath || AreaCode);

  const button = document.createElement('button');
  button.type = 'button';
  button.className = `list-group-item list-group-item-action small ${indentClass}`;
  button.textContent = displayName;
  button.dataset.code = code;

  if (window.selectedArea === code) button.classList.add('active');

  button.addEventListener('click', () => {
    list.closest('.accordion')
        ?.querySelectorAll('.list-group-item')
        .forEach(b => b.classList.remove('active'));
    window.selectedArea = code;
    button.classList.add('active');
    syncAreaSelect();
  });

  list.appendChild(button);
}


function createTaskButton(list, taskCode, displayName, indentClass = '') {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = `list-group-item list-group-item-action small ${indentClass}`;
  button.textContent = displayName;
  button.dataset.code = taskCode;

  if (window.selectedTask === taskCode) button.classList.add('active');

  button.addEventListener('click', () => {
    list.closest('.accordion')
        ?.querySelectorAll('.list-group-item')
        .forEach(b => b.classList.remove('active'));
    window.selectedTask = taskCode;
    button.classList.add('active');
    syncTaskSelect();
  });

  list.appendChild(button);
}




  function getTagsJson(electionTags) {
    const task_tags = {};
    const outcome_tags = {};

    Object.entries(electionTags || {}).forEach(([tag, description]) => {
        if (tag.startsWith("L")) {
            task_tags[tag] = description;
        } else if (tag.startsWith("M")) {
            outcome_tags[tag] = description;
        }
    });

    console.log("___Dash Task Tags", task_tags);
    console.log( "Outcome Tags:", outcome_tags);
    return { task_tags, outcome_tags };
}


/* ---------- Sync Helpers for Single Select ---------- */
window.selectedArea = null;
window.selectedTask = null;

function syncTaskSelect() {
  const sel = document.getElementById('activitySelect');
  if (!sel) return;

  const code = window.selectedTask;
  if (!code) {
    sel.replaceChildren();
    return;
}

  const label = code; // Replace with the task's descriptive label
  sel.replaceChildren(new Option(label, code, true, true));
  sel.value = code;
}

function syncAreaSelect() {
  const sel = document.getElementById('areaSelect');
  if (!sel) return;

  const code = window.selectedArea;
  if (!code) {
    sel.replaceChildren();
    return;
  }

  const lastName = code.split('/').pop().replace(/_/g, ' ');   // visible label only
  const opt = new Option(lastName, code, true, true);          // value stays the full path
  opt.title = code.replace(/_/g, ' ');                         // optional: full path on hover
  sel.replaceChildren(opt);
  sel.value = code;
}

window.initAccordionFromOptions = function(tree, config = {}) {
    const containerId  = config.containerId  || 'children-list';
    const accordionId  = config.accordionId  || 'election-accordion';
    const emptyMessage = config.emptyMessage || 'No sub-divisions available';
    const createButton = config.createButton || window.createMapButton;

    const renderEmpty = (msg = emptyMessage) =>
        window.renderTreeSelector?.({}, { containerId, accordionId, emptyMessage: msg, createButton });

    console.log('initAccordion called:', Object.keys(tree || {}), 'mapfile=', window.mapfile,
                JSON.stringify(tree)?.slice(0, 200));

    if (!tree || typeof tree !== 'object' || Object.keys(tree).length === 0) {
        renderEmpty();
        return;
    }

    const topKeys = Object.keys(tree);
    const mapfile = window.mapfile;
    let fullSteps = [];

    if (mapfile && typeof stepifyTyped === 'function') {
        fullSteps = stepifyTyped(mapfile);
    }

    // The tree's own top-level key(s) define its root; find where that sits in mapfile
    const rootIdx = fullSteps.findIndex(s =>
        topKeys.some(k => k.toUpperCase() === s.toUpperCase()));

    let currentTree = tree;
    let rootPath = [];

    if (rootIdx >= 0) {
        // Tree is wrapped at an ancestor: descend its root once
        rootPath = fullSteps.slice(0, rootIdx);
        const rootKey = topKeys.find(k => k.toUpperCase() === fullSteps[rootIdx].toUpperCase());
        if (tree[rootKey] && typeof tree[rootKey] === 'object') {
            currentTree = tree[rootKey];
            rootPath.push(rootKey);
        }
    } else {
        // 🎯 FALLBACK: Mismatch detected (e.g., switched elections to a new county/region)
        console.warn('⚠️ Tree root does not match mapfile. Falling back to new tree root:', topKeys);

        if (topKeys.length > 0) {
            const fallbackKey = topKeys[0];
            currentTree = (tree[fallbackKey] && typeof tree[fallbackKey] === 'object') ? tree[fallbackKey] : tree;
            rootPath = [fallbackKey];

            // Optionally update window.mapfile or currentNodePath to prevent lingering mismatches
            window.currentNodePath = fallbackKey;
        } else {
            renderEmpty('Loading areas…');
            return;
        }
    }

    console.log('mapfile:', mapfile, '→ rootPath:', rootPath,
                '| top-level items:', Object.keys(currentTree));

    const displayElement = document.getElementById('display-path');
    if (displayElement && rootPath.length > 0) {
        displayElement.innerText = rootPath[rootPath.length - 1].replace(/_/g, ' ');
    }

    if (typeof window.renderTreeSelector !== "function") {
        console.warn("⚠️ initAccordionFromOptions: window.renderTreeSelector is not available.");
        return;
    }

    window.renderTreeSelector(currentTree, {
        containerId,
        accordionId,
        emptyMessage,
        allLabel: (name) => name.replace(/_/g, ' '),
        createButton,
        rootPath
    });

    console.log(`✅ Initialized accordion for #${containerId} rooted at /${rootPath.join('/')}`);
};
