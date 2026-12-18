const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

process.env.WA_DATA_PATH = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-retry-'));

const bridge = require('./index.js');

const sentMsg = (id, remoteJid = '40749999999@s.whatsapp.net') => ({
    key: { id, remoteJid, fromMe: true },
    message: { conversation: `body-${id}` },
});

async function main() {
    // Store and look up by id regardless of the remoteJid on the retry key.
    bridge.rememberSent(sentMsg('MSG1', '40749999999@s.whatsapp.net'));
    assert.strictEqual(
        (await bridge.resendLookup({ id: 'MSG1', remoteJid: '1234@lid' }))?.conversation,
        'body-MSG1',
    );
    assert.strictEqual(
        (await bridge.resendLookup({ id: 'MSG1', remoteJid: 'other@g.us' }))?.conversation,
        'body-MSG1',
    );

    // Unknown id -> undefined (and logged as not resendable).
    assert.strictEqual(await bridge.resendLookup({ id: 'NOPE', remoteJid: 'x@s.whatsapp.net' }), undefined);
    assert.strictEqual(await bridge.resendLookup({}), undefined);

    // Stored polls are still resendable through the same path.
    bridge.rememberPoll({
        key: { id: 'POLL1', remoteJid: '40741111111@s.whatsapp.net', fromMe: true },
        message: { pollCreationMessage: { name: 'q', options: [{ optionName: 'a' }] } },
    });
    assert.ok(await bridge.resendLookup({ id: 'POLL1', remoteJid: 'lid@lid' }));

    // 24h expiry: backdate the entry, it must be pruned.
    bridge.rememberSent(sentMsg('OLD1'));
    bridge.sentMessages.get('OLD1').at = Date.now() - 25 * 60 * 60 * 1000;
    assert.strictEqual(await bridge.resendLookup({ id: 'OLD1' }), undefined);
    assert.strictEqual(bridge.findSent('OLD1'), undefined);

    // Cap eviction: only the newest 1000 entries survive.
    for (let i = 0; i < 1010; i++) bridge.rememberSent(sentMsg(`CAP${i}`));
    assert.strictEqual(bridge.sentMessages.size, 1000);
    assert.strictEqual(bridge.findSent('CAP0'), undefined);
    assert.strictEqual(bridge.findSent('CAP9'), undefined);
    assert.ok(bridge.findSent('CAP1009'));

    // Status labels.
    assert.strictEqual(bridge.SENT_STATUS_LABELS[0], 'error');
    assert.strictEqual(bridge.SENT_STATUS_LABELS[2], 'sent (one check)');
    assert.strictEqual(bridge.SENT_STATUS_LABELS[3], 'delivered (two checks)');
    assert.strictEqual(bridge.SENT_STATUS_LABELS[5], 'played');

    // Delivery updates log only for fromMe ids we actually sent.
    const logged = [];
    const origLog = console.log;
    console.log = (...args) => logged.push(args.join(' '));
    try {
        bridge.rememberSent(sentMsg('DEL1'));
        bridge.logDeliveryUpdate({ id: 'DEL1', fromMe: true }, { status: 3 });
        bridge.logDeliveryUpdate({ id: 'DEL1', fromMe: false }, { status: 3 }); // not ours
        bridge.logDeliveryUpdate({ id: 'UNKNOWN', fromMe: true }, { status: 3 }); // not stored
        bridge.logDeliveryUpdate({ id: 'DEL1', fromMe: true }, {}); // no status
    } finally {
        console.log = origLog;
    }
    assert.deepStrictEqual(logged, ['Message DEL1 delivered (two checks)']);

    // handleSendMessage stores what the socket's sendMessage returns.
    let sentPayload = null;
    bridge.setSocket({
        sendMessage: async (jid, content) => {
            sentPayload = { jid, content };
            return sentMsg('SENT1', jid);
        },
        groupFetchAllParticipating: async () => ({}),
        user: { id: '40741111111@s.whatsapp.net' },
    });
    await bridge.handleSendMessage({ number: '40749999999', message: 'hi there' });
    assert.strictEqual(sentPayload.content.text, 'hi there');
    assert.ok(bridge.findSent('SENT1'));
    assert.strictEqual(
        (await bridge.resendLookup({ id: 'SENT1', remoteJid: 'different@lid' }))?.conversation,
        'body-SENT1',
    );

    origLog('retry/resend checks passed');
}

main().catch((err) => {
    console.error(err);
    process.exit(1);
});
