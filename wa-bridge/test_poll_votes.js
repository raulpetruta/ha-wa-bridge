const assert = require('assert');
const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');

const dataPath = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-pollvotes-'));
process.env.WA_DATA_PATH = dataPath;

const bridge = require('./index.js');

const GROUP = '120363999@g.us';
const POLL_ID = 'POLLVOTE1';
const SECRET = crypto.randomBytes(32);
const ME_PN = '40741111111@s.whatsapp.net';
const ME_LID = '111122220000@lid';
const VOTER_PN = '40749999999@s.whatsapp.net';
const VOTER_LID = '999988880000@lid';

let aesEncryptGCM;
let hmacSign;
let proto;
let getAggregateVotesInPollMessage;
let jidNormalizedUser;

// Mirrors @whiskeysockets/baileys decryptPollVote, but encrypts instead.
function encryptPollVote(secret, { pollMsgId, pollCreatorJid, voterJid, selectedOptions }) {
    const sign = Buffer.concat([
        Buffer.from(pollMsgId),
        Buffer.from(pollCreatorJid),
        Buffer.from(voterJid),
        Buffer.from('Poll Vote'),
        new Uint8Array([1]),
    ]);
    const key0 = hmacSign(secret, new Uint8Array(32), 'sha256');
    const decKey = hmacSign(sign, key0, 'sha256');
    const aad = Buffer.from(`${pollMsgId}\u0000${voterJid}`);
    const payload = proto.Message.PollVoteMessage.encode({
        selectedOptions: selectedOptions.map((name) => crypto.createHash('sha256').update(Buffer.from(name)).digest()),
    }).finish();
    const encIv = crypto.randomBytes(12);
    const encPayload = aesEncryptGCM(payload, decKey, encIv, aad);
    return { encPayload, encIv };
}

function storePoll(secret = SECRET) {
    bridge.rememberPoll({
        key: { remoteJid: GROUP, id: POLL_ID, fromMe: true },
        message: {
            pollCreationMessage: {
                name: 'Lunch?',
                options: [{ optionName: 'Pizza' }, { optionName: 'Sushi' }],
                selectableOptionsCount: 1,
            },
            messageContextInfo: { messageSecret: secret },
        },
    });
}

function voteMessage({ vote, voterKey, creationKey }) {
    return {
        key: {
            remoteJid: GROUP,
            id: 'VOTE1',
            fromMe: false,
            ...voterKey,
        },
        message: {
            pollUpdateMessage: {
                pollCreationMessageKey: {
                    remoteJid: ME_LID,
                    id: POLL_ID,
                    fromMe: true,
                    ...creationKey,
                },
                vote,
                senderTimestampMs: 1700000000000,
            },
        },
    };
}

async function main() {
    ({
        aesEncryptGCM,
        hmacSign,
        proto,
        getAggregateVotesInPollMessage,
        jidNormalizedUser,
    } = await import('@whiskeysockets/baileys'));

    storePoll();

    // (a) The stored poll is keyed under the PN-style remoteJid we sent to, but
    // the vote's creation key carries an @lid remoteJid: lookup must still find
    // it by message id.
    const found = bridge.findStoredPoll({ remoteJid: '7777@lid', id: POLL_ID });
    assert.ok(found, 'findStoredPoll must find the poll by id when the JID differs');
    assert.strictEqual(bridge.findStoredPoll({ remoteJid: GROUP, id: POLL_ID }), found);
    assert.strictEqual(bridge.findStoredPoll({ remoteJid: GROUP, id: 'UNKNOWN' }), undefined);

    const me = { id: ME_PN, lid: ME_LID };
    const creatorJid = jidNormalizedUser(ME_LID);

    // (b) The vote is encrypted with the voter's LID while the key exposes the
    // PN in participantAlt, and vice versa: both must decrypt via fallback.
    const lidVote = voteMessage({
        vote: encryptPollVote(SECRET, {
            pollMsgId: POLL_ID,
            pollCreatorJid: creatorJid,
            voterJid: jidNormalizedUser(VOTER_LID),
            selectedOptions: ['Pizza'],
        }),
        voterKey: { participant: VOTER_LID, participantAlt: VOTER_PN },
    });
    const lidResult = await bridge.decryptStoredPollVote(lidVote, found, me);
    assert.ok(lidResult && lidResult.vote, 'LID-encrypted vote must decrypt');
    assert.strictEqual(lidResult.vote.selectedOptions.length, 1);
    assert.strictEqual(
        Buffer.from(lidResult.vote.selectedOptions[0]).toString('hex'),
        crypto.createHash('sha256').update('Pizza').digest('hex'),
    );

    const pnVote = voteMessage({
        vote: encryptPollVote(SECRET, {
            pollMsgId: POLL_ID,
            pollCreatorJid: creatorJid,
            voterJid: jidNormalizedUser(VOTER_PN),
            selectedOptions: ['Sushi'],
        }),
        voterKey: { participant: VOTER_LID, participantAlt: VOTER_PN },
    });
    const pnResult = await bridge.decryptStoredPollVote(pnVote, found, me);
    assert.ok(pnResult && pnResult.vote, 'PN-encrypted vote must decrypt via participantAlt fallback');

    // (c) A wrong secret must return null without throwing.
    const wrongSecret = bridge.findStoredPoll({ remoteJid: GROUP, id: POLL_ID });
    const tampered = {
        ...wrongSecret,
        message: {
            ...wrongSecret.message,
            messageContextInfo: { messageSecret: crypto.randomBytes(32) },
        },
    };
    const wrongResult = await bridge.decryptStoredPollVote(lidVote, tampered, me);
    assert.strictEqual(wrongResult, null, 'wrong secret must yield null, not throw');

    // (d) End-to-end through handlePollUpdate: aggregate votes and emit a
    // 'poll_vote' broadcast, never a 'message' broadcast.
    const sent = [];
    bridge.setWss({ clients: [{ readyState: 1, send: (raw) => sent.push(JSON.parse(raw)) }] });
    const lidMap = { [VOTER_LID]: VOTER_PN, [ME_LID]: ME_PN };
    bridge.setSocket({
        user: { id: ME_PN, lid: ME_LID },
        groupMetadata: async () => ({ subject: 'Test Group' }),
        signalRepository: {
            lidMapping: { getPNForLID: async (jid) => lidMap[jid] || null },
        },
    });

    await bridge.handlePollUpdate(lidVote);
    const voteEvents = sent.filter((item) => item.type === 'poll_vote');
    assert.strictEqual(voteEvents.length, 1, `expected one poll_vote event, got ${sent.map((i) => i.type)}`);
    assert.strictEqual(voteEvents[0].data.voter, '40749999999');
    assert.deepStrictEqual(voteEvents[0].data.selectedOptions, [{ name: 'Pizza' }]);
    assert.strictEqual(voteEvents[0].data.pollCreationMessageId, POLL_ID);
    assert.ok(!sent.some((item) => item.type === 'message'), 'poll update must not broadcast a message');

    // A second vote on another option replaces the voter's selection.
    await bridge.handlePollUpdate(voteMessage({
        vote: encryptPollVote(SECRET, {
            pollMsgId: POLL_ID,
            pollCreatorJid: creatorJid,
            voterJid: jidNormalizedUser(VOTER_LID),
            selectedOptions: ['Sushi'],
        }),
        voterKey: { participant: VOTER_LID, participantAlt: VOTER_PN },
    }));
    const lastVotes = sent.filter((item) => item.type === 'poll_vote').pop();
    assert.deepStrictEqual(lastVotes.data.selectedOptions, [{ name: 'Sushi' }]);

    // The safety net: a pollUpdateMessage routed into the normal incoming
    // handler produces no 'message' broadcast.
    const before = sent.length;
    await bridge.handleIncomingMessage(lidVote);
    assert.strictEqual(sent.length, before, 'handleIncomingMessage must ignore poll updates');

    // The aggregation sees the stored updates, and pollUpdates survive a
    // save/load round trip.
    const stored = bridge.findStoredPoll({ remoteJid: GROUP, id: POLL_ID });
    assert.ok(Array.isArray(stored.pollUpdates) && stored.pollUpdates.length === 1);
    const votes = getAggregateVotesInPollMessage(
        { message: stored.message, pollUpdates: stored.pollUpdates },
        jidNormalizedUser(ME_PN),
    );
    const sushi = votes.find((option) => option.name === 'Sushi');
    assert.ok(sushi && sushi.voters.length === 1, 'aggregate must show the voter on Sushi');

    bridge.pollMessages.clear();
    bridge.loadStoredPolls();
    const restored = bridge.findStoredPoll({ remoteJid: GROUP, id: POLL_ID });
    assert.ok(restored, 'poll must be restored from disk');
    assert.ok(restored.pollUpdates && restored.pollUpdates.length === 1, 'pollUpdates must survive the round trip');
    const restoredVote = restored.pollUpdates[0];
    assert.strictEqual(typeof restoredVote.senderTimestampMs, 'number');
    assert.strictEqual(
        Buffer.from(restoredVote.vote.selectedOptions[0]).toString('hex'),
        crypto.createHash('sha256').update('Sushi').digest('hex'),
    );
    assert.strictEqual(restoredVote.pollUpdateMessageKey.participant, VOTER_LID);

    console.log('poll vote checks passed');
}

main().catch((err) => {
    console.error(err);
    process.exit(1);
});
