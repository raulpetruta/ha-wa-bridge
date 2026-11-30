const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

process.env.WA_DATA_PATH = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-notready-'));

const bridge = require('./index.js');

const ws = { sent: [], send(raw) { this.sent.push(JSON.parse(raw)); } };

// Commands that would silently drop now get a command_error reply.
for (const command of ['send_message', 'broadcast', 'send_poll', 'send_event']) {
    ws.sent = [];
    bridge.replyNotReady(ws, { type: command });
    assert.strictEqual(ws.sent.length, 1, command);
    assert.strictEqual(ws.sent[0].type, 'command_error');
    assert.strictEqual(ws.sent[0].command, command);
    assert.strictEqual(ws.sent[0].error, 'Bridge is not connected to WhatsApp.');
}

// get_groups keeps its dedicated response shape.
ws.sent = [];
bridge.replyNotReady(ws, { type: 'get_groups' });
assert.deepStrictEqual(ws.sent[0], {
    type: 'get_groups_response',
    data: [],
    error: 'Bridge is not connected to WhatsApp.',
});

// Unknown types still get no reply.
ws.sent = [];
bridge.replyNotReady(ws, { type: 'something_else' });
assert.strictEqual(ws.sent.length, 0);

console.log('not-ready reply checks passed');
