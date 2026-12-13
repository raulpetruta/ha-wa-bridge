const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

process.env.WA_DATA_PATH = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-media-'));

const bridge = require('./index.js');

const media = (mimetype, extra = {}) => ({
    data: Buffer.from('x').toString('base64'),
    mimetype,
    ...extra,
});

// GIFs are sent as a file attachment — WhatsApp drops image/gif sent as photo.
let content = bridge.outgoingContent('cap', media('image/gif', { filename: 'dance.gif' }));
assert.strictEqual(content.mimetype, 'image/gif');
assert.strictEqual(content.fileName, 'dance.gif');
assert.strictEqual(content.caption, 'cap');
assert.ok(content.document);
assert.strictEqual(content.image, undefined);

content = bridge.outgoingContent('', media('image/gif'));
assert.strictEqual(content.fileName, 'animation.gif');

// MP4 with gif_playback loops like a GIF.
content = bridge.outgoingContent('', media('video/mp4', { gif_playback: true }));
assert.ok(content.video);
assert.strictEqual(content.gifPlayback, true);

// MP4 without the flag stays a normal video.
content = bridge.outgoingContent('', media('video/mp4'));
assert.ok(content.video);
assert.strictEqual(content.gifPlayback, undefined);

// PNG is still a photo.
content = bridge.outgoingContent('', media('image/png'));
assert.ok(content.image);
assert.strictEqual(content.document, undefined);

// Other files stay documents.
content = bridge.outgoingContent('', media('application/pdf', { filename: 'doc.pdf' }));
assert.ok(content.document);
assert.strictEqual(content.fileName, 'doc.pdf');

async function testExpiration() {
    const { generateWAMessage, generateWAMessageFromContent, proto } =
        await import('@whiskeysockets/baileys');
    const calls = [];
    bridge.setSocket({ sendMessage: async (...args) => calls.push(args) });
    const data = { number: '31612345678', message: 'chart' };
    for (const attachment of [undefined, media('image/png')]) {
        const request = { ...data, media: attachment };
        await bridge.handleSendMessage(request);
        const legacy = calls.pop();
        assert.strictEqual(legacy.length, 2);
        for (const expiration of [86400, 604800, 7776000]) {
            await bridge.handleSendMessage({ ...request, expiration });
            const [jid, body, options] = calls.pop();
            assert.deepStrictEqual([jid, body], legacy);
            assert.deepStrictEqual(options, { ephemeralExpiration: expiration });
            const opts = { ...options, userJid: '31600000000@s.whatsapp.net' };
            // Start after media upload for images so this stays offline.
            const msg = attachment
                ? generateWAMessageFromContent(jid, { imageMessage: { caption: body.caption } }, opts)
                : await generateWAMessage(jid, body, opts);
            const decoded = proto.Message.decode(proto.Message.encode(msg.message).finish());
            const inner = attachment ? decoded.imageMessage : decoded.extendedTextMessage;
            assert.strictEqual(inner.caption || inner.text, data.message);
            assert.strictEqual(inner.contextInfo.expiration, expiration);
        }
    }
    for (const expiration of [0, -1, 60, 86400.5, '86400', true, null, [], {}]) {
        await assert.rejects(bridge.handleSendMessage({ ...data, expiration }), /Invalid expiration/);
    }
    assert.strictEqual(calls.length, 0);
}

testExpiration().then(() => console.log('media content checks passed')).catch(error => {
    console.error(error);
    process.exitCode = 1;
});
