const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

process.env.WA_DATA_PATH = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-sender-'));

const bridge = require('./index.js');

async function main() {
    const sent = [];
    bridge.setWss({ clients: [{ readyState: 1, send: (raw) => sent.push(JSON.parse(raw)) }] });
    bridge.setSocket({
        user: { id: '40741111111@s.whatsapp.net', lid: '1111@lid', name: 'Me' },
        groupMetadata: async () => ({ subject: 'Family Group' }),
        signalRepository: {
            lidMapping: { getPNForLID: async () => null },
        },
    });

    // Direct message: sender and senderName come from the DM participant.
    await bridge.handleIncomingMessage({
        key: { remoteJid: '40749999999@s.whatsapp.net', id: 'DM1', fromMe: false },
        pushName: 'Ana',
        message: { conversation: 'hello' },
        messageTimestamp: 1700000000,
    });
    let payload = sent.find((item) => item.type === 'message').data;
    assert.strictEqual(payload.from, '40749999999@c.us');
    assert.strictEqual(payload.sender, '40749999999');
    assert.strictEqual(payload.senderName, 'Ana');
    assert.strictEqual(payload.author, null);
    assert.strictEqual(payload.isGroup, false);

    // Group message: sender is the participant, from stays the group JID.
    await bridge.handleIncomingMessage({
        key: {
            remoteJid: '120363012345678901@g.us',
            participant: '40748888888@s.whatsapp.net',
            id: 'G1',
            fromMe: false,
        },
        pushName: 'Ben',
        message: { conversation: 'group hello' },
        messageTimestamp: 1700000001,
    });
    payload = sent.filter((item) => item.type === 'message').pop().data;
    assert.strictEqual(payload.from, '120363012345678901@g.us');
    assert.strictEqual(payload.sender, '40748888888');
    assert.strictEqual(payload.senderName, 'Ben');
    assert.strictEqual(payload.author, '40748888888@c.us');
    assert.strictEqual(payload.isGroup, true);
    assert.strictEqual(payload.chatName, 'Family Group');

    // Unknown sender name falls back to an empty string.
    await bridge.handleIncomingMessage({
        key: { remoteJid: '40747777777@s.whatsapp.net', id: 'DM2', fromMe: false },
        message: { conversation: 'no name' },
        messageTimestamp: 1700000002,
    });
    payload = sent.filter((item) => item.type === 'message').pop().data;
    assert.strictEqual(payload.sender, '40747777777');
    assert.strictEqual(payload.senderName, '');

    console.log('sender details checks passed');
}

main().catch((err) => {
    console.error(err);
    process.exit(1);
});
