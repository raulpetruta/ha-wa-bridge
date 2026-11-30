const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

process.env.WA_DATA_PATH = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-reconnect-'));

const bridge = require('./index.js');

const expected = [3000, 6000, 12000, 24000, 48000, 60000, 60000, 60000];
expected.forEach((delay, attempt) => {
    assert.strictEqual(bridge.reconnectDelay(attempt), delay, `attempt ${attempt}`);
});

console.log('reconnect delay checks passed');
