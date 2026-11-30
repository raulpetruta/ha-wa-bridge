const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

process.env.WA_DATA_PATH = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-groups-'));

const bridge = require('./index.js');

const GROUPS = {
    '120363012345678901@g.us': { id: '120363012345678901@g.us', subject: 'Family Group' },
    '120363022222222222@g.us': { id: '120363022222222222@g.us', subject: 'Work Team' },
};

function captureLog(fn) {
    const original = console.log;
    const lines = [];
    console.log = (...args) => lines.push(args.map(String).join(' '));
    return Promise.resolve()
        .then(fn)
        .finally(() => {
            console.log = original;
        })
        .then((result) => ({ result, lines }));
}

async function main() {
    bridge.setSocket({
        groupFetchAllParticipating: async () => GROUPS,
    });

    // Numeric ids pass through unchanged.
    let { result } = await captureLog(() => bridge.resolveChatId(null, null, '120363999'));
    assert.strictEqual(result, '120363999@g.us');

    // Full group JIDs pass through unchanged.
    ({ result } = await captureLog(() =>
        bridge.resolveChatId(null, null, '120363012345678901@g.us')));
    assert.strictEqual(result, '120363012345678901@g.us');

    // A name given in the group_id field is looked up as a group name.
    ({ result, lines } = await captureLog(() =>
        bridge.resolveChatId(null, null, 'Family Group')));
    assert.strictEqual(result, '120363012345678901@g.us');
    assert.ok(
        lines.some((line) => line.includes('is not a group ID, looking it up as a group name')),
        `expected a name-lookup log line, got: ${lines.join(' | ')}`,
    );

    // Case-insensitive name lookup still works.
    ({ result } = await captureLog(() => bridge.resolveChatId(null, null, 'work team')));
    assert.strictEqual(result, '120363022222222222@g.us');

    // Unknown names return null and log the get_groups hint.
    ({ result, lines } = await captureLog(() =>
        bridge.resolveChatId(null, null, 'No Such Group')));
    assert.strictEqual(result, null);
    assert.ok(
        lines.some((line) => line.includes('Group "No Such Group" not found. Run wa_bridge.get_groups')),
        `expected the not-found hint, got: ${lines.join(' | ')}`,
    );

    // Explicit group_name still resolves by name.
    ({ result } = await captureLog(() => bridge.resolveChatId(null, 'Family Group')));
    assert.strictEqual(result, '120363012345678901@g.us');

    console.log('group resolution checks passed');
}

main().catch((err) => {
    console.error(err);
    process.exit(1);
});
