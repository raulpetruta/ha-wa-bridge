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

console.log('media content checks passed');
