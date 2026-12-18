const { WebSocketServer } = require('ws');
const qrcode = require('qrcode');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const pino = require('pino');

let configOptions = {};
try {
    if (fs.existsSync('/data/options.json')) {
        configOptions = JSON.parse(fs.readFileSync('/data/options.json', 'utf8'));
    }
} catch (err) {
    // Never log a JSON.parse() message: V8 embeds a slice of the input, and
    // this file contains the API token.
    console.error('Error reading options.json:', err instanceof SyntaxError ? 'invalid JSON (contents redacted)' : err);
}

const detectOwnMessages = configOptions.detect_own_messages || process.env.DETECT_OWN_MESSAGES === 'true' || false;

// Shared secret required to authenticate WebSocket clients.
// Add-on option api_token, or API_TOKEN for Docker Compose deployments.
// The add-on option wins over the environment variable when both are set.
const apiToken = String(configOptions.api_token || '').trim() || String(process.env.API_TOKEN || '').trim();

if (apiToken) {
    if (apiToken.length < 16) {
        console.warn('Warning: API token is shorter than 16 characters. Use a long random secret, for example "openssl rand -hex 32".');
    }
    if (/[^\x20-\x7e]/.test(apiToken)) {
        console.warn('Warning: API token contains non-ASCII characters. Use a hex token (openssl rand -hex 32) for the best client compatibility.');
    }
}

// Incoming message filtering
// Mode: 'all' (default) | 'disabled' | 'groups_only' | 'numbers_only'
const incomingMode = configOptions.incoming_messages_mode || process.env.INCOMING_MESSAGES_MODE || 'all';

// Optional list of group names to forward (applies to groups_only mode and as a filter in 'all' mode).
// If empty, no group-name filtering is applied.
let allowedGroups = configOptions.allowed_groups || process.env.ALLOWED_GROUPS || [];
if (typeof allowedGroups === 'string') {
    // Support comma-separated env var: ALLOWED_GROUPS="Group A,Group B"
    allowedGroups = allowedGroups.split(',').map(g => g.trim()).filter(Boolean);
}
const allowedGroupsLower = allowedGroups.map(g => g.toLowerCase());

// Optional list of phone numbers to forward (applies to numbers_only mode and as a filter in 'all' mode).
// Numbers should be in international format without the '+': e.g. "40741234567"
// If empty, no number filtering is applied.
let allowedNumbers = configOptions.allowed_numbers || process.env.ALLOWED_NUMBERS || [];
if (typeof allowedNumbers === 'string') {
    // Support comma-separated env var: ALLOWED_NUMBERS="40741234567,49123456789"
    allowedNumbers = allowedNumbers.split(',').map(n => n.trim()).filter(Boolean);
}
const allowedNumbersSet = new Set(allowedNumbers.map(n => `${n}@c.us`));

// Incoming message logging level
// Mode: 'FULL' (default) | 'COMPACT' | 'NONE'
const incomingLogLevel = (configOptions.incoming_message_log_level || process.env.INCOMING_MESSAGE_LOG_LEVEL || 'FULL').toUpperCase();

// Directory for received photos, videos, and files. Empty disables saving.
// Add-on option media_download_path, or MEDIA_DOWNLOAD_PATH for Docker Compose.
const mediaDownloadPath = String(configOptions.media_download_path || process.env.MEDIA_DOWNLOAD_PATH || '').trim();
const mediaDownloadRoot = mediaDownloadPath ? path.resolve(mediaDownloadPath) : '';

const dataPath = process.env.WA_DATA_PATH || './.wwebjs_auth';
const authPath = path.join(dataPath, 'baileys_auth');

const MEDIA_EXTENSIONS = {
    'image/jpeg': '.jpg',
    'image/jpg': '.jpg',
    'image/png': '.png',
    'image/webp': '.webp',
    'image/gif': '.gif',
    'video/mp4': '.mp4',
    'audio/ogg': '.ogg',
    'audio/mpeg': '.mp3',
    'audio/mp4': '.m4a',
    'application/pdf': '.pdf',
};

const logger = pino({ level: process.env.BAILEYS_LOG_LEVEL || 'silent' });

let makeWASocket;
let useMultiFileAuthState;
let DisconnectReason;
let downloadMediaMessage;
let getAggregateVotesInPollMessage;
let generateWAMessageFromContent;
let Browsers;
let isLidUser;
let fetchLatestWaWebVersion;
let waVersion;
let decryptPollVote;
let getKeyAuthor;
let jidNormalizedUser;
let updateMessageWithPollUpdate;

async function ensureBaileysHelpers() {
    if (decryptPollVote) return;
    const baileys = await import('@whiskeysockets/baileys');
    ({
        decryptPollVote,
        getKeyAuthor,
        jidNormalizedUser,
        updateMessageWithPollUpdate,
        getAggregateVotesInPollMessage,
        isLidUser,
    } = baileys);
}

let sock = null;
let starting = false;
let lastQr = null;
let isReady = false;
const groupsByJid = new Map();
const groupsByName = new Map();
const pollMessages = new Map();
const pollVoteState = new Map();
const pollStorePath = path.join(authPath, 'polls.json');
const MAX_STORED_POLLS = 200;
const NOT_READY_ERROR = 'Bridge is not connected to WhatsApp.';

console.log(`Incoming messages mode: ${incomingMode}`);
console.log(`Incoming message log level: ${incomingLogLevel}`);
if (mediaDownloadRoot) {
    console.log(`Incoming media will be saved to: ${mediaDownloadRoot}`);
}
if (allowedGroupsLower.length > 0) {
    console.log(`Allowed groups filter: ${allowedGroups.join(', ')}`);
}
if (allowedNumbersSet.size > 0) {
    console.log(`Allowed numbers filter: ${allowedNumbers.join(', ')}`);
}

function extensionForMedia(media) {
    const fromName = media.filename ? path.extname(media.filename).toLowerCase() : '';
    if (/^\.[a-z0-9]{1,8}$/.test(fromName)) {
        return fromName;
    }
    const mime = String(media.mimetype || '').split(';')[0].trim().toLowerCase();
    return MEDIA_EXTENSIONS[mime] || '';
}

function buildMediaFilename(media) {
    const ext = extensionForMedia(media);
    const stem = path.basename(media.filename || '', path.extname(media.filename || ''))
        .replace(/[^a-zA-Z0-9_-]/g, '_')
        .replace(/_+/g, '_')
        .replace(/^_|_$/g, '')
        .slice(0, 40);
    const stamp = Math.floor(Date.now() / 1000);
    const suffix = crypto.randomBytes(3).toString('hex');
    return stem ? `${stamp}-${suffix}-${stem}${ext}` : `${stamp}-${suffix}${ext}`;
}

async function saveIncomingBuffer(buffer, media) {
    const filename = buildMediaFilename(media);
    const target = path.resolve(mediaDownloadRoot, filename);
    if (target !== mediaDownloadRoot && !target.startsWith(`${mediaDownloadRoot}${path.sep}`)) {
        throw new Error(`Refusing to write outside ${mediaDownloadRoot}`);
    }

    await fs.promises.mkdir(mediaDownloadRoot, { recursive: true });
    await fs.promises.writeFile(target, buffer);
    console.log(`Saved incoming media to ${target}`);
    return {
        path: target,
        filename,
        mimetype: media.mimetype || null,
    };
}

function logIncomingData(type, data, rawObj) {
    if (incomingLogLevel === 'NONE') return;

    if (incomingLogLevel === 'COMPACT') {
        const sender = data.from || data.voter || 'unknown';
        const group = data.isGroup ? ` (Group: ${data.chatName})` : (data.group_id ? ` (Group ID: ${data.group_id})` : '');
        console.log(`[${type}] received from ${sender}${group}`);
    } else {
        console.log(`[${type}] RECEIVED`, rawObj);
    }
}

function toLegacyJid(jid) {
    if (!jid) return jid;
    const value = String(jid);
    const at = value.lastIndexOf('@');
    if (at === -1) return value;
    let user = value.slice(0, at);
    const domain = value.slice(at + 1);
    if (domain !== 's.whatsapp.net' && domain !== 'c.us') return value;
    if (user.includes(':')) user = user.split(':')[0];
    return `${user}@c.us`;
}

function isLidJid(jid) {
    if (typeof isLidUser === 'function') return isLidUser(String(jid));
    return String(jid || '').endsWith('@lid');
}

function isGroupChat(jid) {
    const value = String(jid || '');
    return value.endsWith('@g.us') || value.endsWith('@newsletter');
}

function isLoggedOut(statusCode) {
    const loggedOut = DisconnectReason?.loggedOut ?? 401;
    return statusCode === loggedOut;
}

async function toPhoneJid(jid) {
    if (!jid) return '';
    let value = String(jid);
    if (isLidJid(value)) {
        const store = sock?.signalRepository?.lidMapping;
        try {
            const pn = store ? await store.getPNForLID(value) : null;
            if (pn) value = pn;
            else console.error(`No phone number is known yet for ${value}.`);
        } catch (err) {
            console.error(`Error mapping ${value} to a phone number:`, err);
        }
    }
    return toLegacyJid(value);
}

async function senderPhoneJid(key, isGroup) {
    const alt = isGroup ? key?.participantAlt : key?.remoteJidAlt;
    const primary = isGroup ? (key?.participant || key?.remoteJid) : key?.remoteJid;
    if (alt && !isLidJid(alt)) return toLegacyJid(alt);
    return toPhoneJid(primary || alt);
}

function phoneFromJid(jid) {
    if (!jid) return '';
    let value = String(jid).split('@')[0];
    if (value.includes(':')) {
        value = value.split(':')[0];
    }
    return value;
}

function toGroupJid(id) {
    const raw = String(id);
    if (raw.endsWith('@g.us') || raw.endsWith('@newsletter')) return raw;
    return `${raw}@g.us`;
}

function toSendJid(chatId) {
    if (!chatId) return chatId;
    if (String(chatId).endsWith('@c.us')) {
        return String(chatId).replace(/@c\.us$/, '@s.whatsapp.net');
    }
    if (String(chatId).includes('@')) {
        return String(chatId);
    }
    return `${chatId}@s.whatsapp.net`;
}

function unwrapMessage(message) {
    if (!message) return message;
    if (message.ephemeralMessage?.message) return unwrapMessage(message.ephemeralMessage.message);
    if (message.viewOnceMessage?.message) return unwrapMessage(message.viewOnceMessage.message);
    if (message.viewOnceMessageV2?.message) return unwrapMessage(message.viewOnceMessageV2.message);
    if (message.documentWithCaptionMessage?.message) return unwrapMessage(message.documentWithCaptionMessage.message);
    return message;
}

function messageBody(message) {
    const content = unwrapMessage(message);
    if (!content) return '';
    return content.conversation
        || content.extendedTextMessage?.text
        || content.imageMessage?.caption
        || content.videoMessage?.caption
        || content.documentMessage?.caption
        || '';
}

function mediaInfo(message) {
    const content = unwrapMessage(message);
    if (!content) return null;
    const inner = content.imageMessage || content.videoMessage || content.audioMessage || content.documentMessage || content.stickerMessage;
    if (!inner) return null;
    return {
        mimetype: inner.mimetype || '',
        filename: inner.fileName || inner.title || '',
    };
}

function pollKey(key) {
    if (!key?.remoteJid || !key?.id) return '';
    return `${key.remoteJid}:${key.id}`;
}

function toStorable(value) {
    if (value == null) return value;
    if (Buffer.isBuffer(value) || value instanceof Uint8Array) {
        return { __b64: Buffer.from(value).toString('base64') };
    }
    if (Array.isArray(value)) return value.map(toStorable);
    if (typeof value === 'object') {
        const out = {};
        for (const [key, item] of Object.entries(value)) out[key] = toStorable(item);
        return out;
    }
    return value;
}

function fromStorable(value) {
    if (value == null) return value;
    if (typeof value === 'object' && !Array.isArray(value) && typeof value.__b64 === 'string' && Object.keys(value).length === 1) {
        return Buffer.from(value.__b64, 'base64');
    }
    if (Array.isArray(value)) return value.map(fromStorable);
    if (typeof value === 'object') {
        const out = {};
        for (const [key, item] of Object.entries(value)) out[key] = fromStorable(item);
        return out;
    }
    return value;
}

function loadStoredPolls() {
    try {
        if (!fs.existsSync(pollStorePath)) return;
        const stored = fromStorable(JSON.parse(fs.readFileSync(pollStorePath, 'utf8')));
        if (!Array.isArray(stored)) return;
        for (const item of stored) {
            if (item?.id && item?.msg) pollMessages.set(item.id, item.msg);
        }
        if (pollMessages.size > 0) console.log(`Loaded ${pollMessages.size} stored polls.`);
    } catch (err) {
        console.error('Error loading stored polls:', err);
    }
}

function saveStoredPolls() {
    try {
        const items = [...pollMessages.entries()]
            .slice(-MAX_STORED_POLLS)
            .map(([id, msg]) => ({ id, msg }));
        fs.mkdirSync(path.dirname(pollStorePath), { recursive: true });
        fs.writeFileSync(pollStorePath, JSON.stringify(toStorable(items)));
    } catch (err) {
        console.error('Error saving stored polls:', err);
    }
}

function rememberPoll(msg) {
    const content = unwrapMessage(msg?.message);
    if (!content?.pollCreationMessage && !content?.pollCreationMessageV3) return;
    const key = pollKey(msg.key);
    if (!key) return;
    pollMessages.set(key, { key: msg.key, message: msg.message });
    while (pollMessages.size > MAX_STORED_POLLS) {
        const oldest = pollMessages.keys().next().value;
        pollMessages.delete(oldest);
    }
    saveStoredPolls();
}

function findStoredPoll(key) {
    if (!key?.id) return undefined;
    const direct = pollMessages.get(pollKey(key));
    if (direct) return direct;
    // The remoteJid in a vote's pollCreationMessageKey can be an @lid JID while
    // we stored the poll under the @s.whatsapp.net JID we sent to, so fall back
    // to a lookup by message id alone.
    for (const stored of pollMessages.values()) {
        if (stored?.key?.id === key.id) return stored;
    }
    return undefined;
}

// Messages this bridge sent, kept so Baileys can re-send one when a
// recipient's device asks for a retry (its own cache expires after 5 min and
// never survives a restart). Keyed by message id only — retry receipts can
// arrive with a different remoteJid than the one we sent to.
const sentMessages = new Map();
const MAX_STORED_SENT = 1000;
const SENT_TTL_MS = 24 * 60 * 60 * 1000;

function rememberSent(sent) {
    const id = sent?.key?.id;
    if (!id || !sent?.message) return;
    sentMessages.set(id, { message: sent.message, at: Date.now() });
    while (sentMessages.size > MAX_STORED_SENT) {
        const oldest = sentMessages.keys().next().value;
        sentMessages.delete(oldest);
    }
}

function findSent(id) {
    if (!id) return undefined;
    const stored = sentMessages.get(id);
    if (!stored) return undefined;
    if (Date.now() - stored.at > SENT_TTL_MS) {
        sentMessages.delete(id);
        return undefined;
    }
    return stored;
}

// Baileys calls this when a retry receipt misses its own recent cache. Only
// messages we sent may come back — never incoming ones.
async function resendLookup(key) {
    const found = findSent(key?.id) || findStoredPoll(key);
    if (found) {
        console.log(`WhatsApp asked for sent message ${key?.id} again (usually a resend request): found it.`);
    } else {
        console.error(`WhatsApp asked for sent message ${key?.id} again (usually a resend request): not available anymore, it can't be resent.`);
    }
    return found?.message;
}

const SENT_STATUS_LABELS = {
    0: 'error',
    1: 'pending',
    2: 'sent (one check)',
    3: 'delivered (two checks)',
    4: 'read',
    5: 'played',
};

function logDeliveryUpdate(key, update) {
    if (!key?.fromMe || update?.status === undefined || update?.status === null) return;
    const status = Number(update.status);
    if (!findSent(key.id)) return;
    console.log(`Message ${key.id} ${SENT_STATUS_LABELS[status] || `status ${status}`}`);
}

async function decryptStoredPollVote(msg, stored, me) {
    await ensureBaileysHelpers();
    const pollUpdate = unwrapMessage(msg?.message)?.pollUpdateMessage;
    const voteEnc = pollUpdate?.vote;
    if (!voteEnc?.encPayload || !voteEnc?.encIv) return null;
    const content = unwrapMessage(stored?.message);
    const pollEncKey = stored?.message?.messageContextInfo?.messageSecret
        || content?.messageContextInfo?.messageSecret
        || content?.pollCreationMessage?.messageSecret
        || content?.pollCreationMessageV3?.messageSecret;
    if (!pollEncKey) {
        console.error('Cannot decrypt poll vote: the stored poll has no message secret.');
        return null;
    }
    const normalize = (jid) => {
        if (!jid) return '';
        try {
            return jidNormalizedUser(String(jid));
        } catch {
            return String(jid);
        }
    };
    const meId = normalize(me?.id);
    const meLid = normalize(me?.lid);
    const creationKey = pollUpdate.pollCreationMessageKey || stored?.key || {};
    const creatorCandidates = [];
    if (creationKey.fromMe || stored?.key?.fromMe) {
        creatorCandidates.push(meId, meLid);
    } else {
        creatorCandidates.push(getKeyAuthor(creationKey, meId));
    }
    for (const value of [
        creationKey.participantAlt,
        creationKey.remoteJidAlt,
        creationKey.participant,
        creationKey.remoteJid,
        stored?.key?.participant,
        stored?.key?.remoteJid,
    ]) {
        creatorCandidates.push(normalize(value));
    }
    const voterCandidates = [];
    if (msg?.key?.fromMe) {
        voterCandidates.push(meId, meLid);
    }
    for (const value of [
        msg?.key?.participantAlt,
        msg?.key?.remoteJidAlt,
        msg?.key?.participant,
        msg?.key?.remoteJid,
    ]) {
        voterCandidates.push(normalize(value));
    }
    const unique = (list) => [...new Set(list.filter(Boolean))];
    const pollMsgId = stored?.key?.id || creationKey.id;
    for (const pollCreatorJid of unique(creatorCandidates)) {
        for (const voterJid of unique(voterCandidates)) {
            try {
                // AES-GCM authentication fails for the wrong JID combination,
                // so keep trying until one combination decrypts cleanly.
                const vote = decryptPollVote(voteEnc, { pollCreatorJid, pollMsgId, pollEncKey, voterJid });
                return { vote, voterJid };
            } catch {
                // try the next combination
            }
        }
    }
    console.error('Could not decrypt poll vote: no JID combination matched.');
    return null;
}

function rememberGroup(group) {
    if (!group?.id) return;
    groupsByJid.set(group.id, group);
    if (group.subject) {
        groupsByName.set(group.subject.toLowerCase(), group);
    }
}

async function refreshGroups() {
    const groups = await sock.groupFetchAllParticipating();
    groupsByJid.clear();
    groupsByName.clear();
    for (const group of Object.values(groups)) {
        rememberGroup(group);
    }
    return groups;
}

async function groupName(jid) {
    const cached = groupsByJid.get(jid);
    if (cached?.subject) return cached.subject;
    try {
        const meta = await sock.groupMetadata(jid);
        rememberGroup(meta);
        return meta.subject || '';
    } catch (err) {
        console.error(`Error fetching group ${jid}:`, err);
        return '';
    }
}

async function chatDisplayName(jid) {
    if (String(jid).endsWith('@newsletter')) {
        const cached = groupsByJid.get(jid);
        if (cached?.subject) return cached.subject;
        try {
            const meta = await sock.newsletterMetadata('jid', jid);
            if (meta?.name) {
                rememberGroup({ id: jid, subject: meta.name });
                return meta.name;
            }
        } catch (err) {
            console.error(`Error fetching channel ${jid}:`, err);
        }
        return '';
    }
    return groupName(jid);
}

const PORT = Number(process.env.PORT) || 3000;

const BEARER_PATTERN = /^Bearer\s+(.+)$/i;

function tokenDigest(value) {
    return crypto.createHash('sha256').update(String(value)).digest();
}

function safeTokenEquals(a, b) {
    // Hashing first keeps both buffers the same length, so timingSafeEqual
    // works for tokens of any length and does not leak the length via a throw.
    return crypto.timingSafeEqual(tokenDigest(a), tokenDigest(b));
}

function requestToken(req) {
    const headers = req && req.headers ? req.headers : {};
    const authorization = headers.authorization || headers.Authorization;
    if (typeof authorization === 'string') {
        const match = BEARER_PATTERN.exec(authorization.trim());
        if (match) return match[1].trim();
    }

    const url = req && typeof req.url === 'string' ? req.url : '';
    const queryIndex = url.indexOf('?');
    if (queryIndex !== -1) {
        const token = new URLSearchParams(url.slice(queryIndex + 1)).get('token');
        if (token !== null) return String(token).trim();
    }

    return '';
}

function isAuthorizedRequest(req, expected = apiToken) {
    const expectedToken = String(expected || '').trim();
    if (!expectedToken) return false;
    const providedToken = requestToken(req);
    if (!providedToken) return false;
    return safeTokenEquals(providedToken, expectedToken);
}

let wss = null;

function broadcast(data) {
    if (!wss) return;
    wss.clients.forEach(client => {
        if (client.readyState === 1) {
            client.send(JSON.stringify(data));
        }
    });
}

function replyNotReady(ws, data) {
    console.error(NOT_READY_ERROR);
    if (data.type === 'get_groups') {
        ws.send(JSON.stringify({ type: 'get_groups_response', data: [], error: NOT_READY_ERROR }));
    } else if (data.type === 'set_group_subject') {
        ws.send(JSON.stringify({ type: 'set_group_subject_response', success: false, error: NOT_READY_ERROR }));
    } else if (data.type === 'set_group_picture') {
        ws.send(JSON.stringify({ type: 'set_group_picture_response', success: false, error: NOT_READY_ERROR }));
    } else if (data.type === 'send_message' || data.type === 'broadcast' || data.type === 'send_poll' || data.type === 'send_event') {
        ws.send(JSON.stringify({ type: 'command_error', command: data.type, error: NOT_READY_ERROR }));
    }
}

const AUTH_WARNING_INTERVAL_MS = 10000;
let lastAuthWarningAt = 0;
let suppressedAuthWarnings = 0;

function rejectionReason(req) {
    // Only called for requests that already failed isAuthorizedRequest.
    return requestToken(req) ? 'invalid_token' : 'missing_token';
}

const REJECTION_MESSAGES = {
    missing_token:
        'Rejected WebSocket client: no API token was sent. If this is Home Assistant, ' +
        'the integration is probably older than 3.1.0. If Settings → Devices & services ' +
        'shows the old "WhatsApp Integration" (2.x), it can\'t be updated in place: follow ' +
        '"Upgrading from 2.x" in the README (delete that entry, remove the old ' +
        'custom_components/whatsapp code, then add "WhatsApp Bridge" with this add-on\'s ' +
        'API token). Otherwise ' +
        'update WhatsApp Bridge, restart Home Assistant, and enter the token when prompted.',
    invalid_token:
        'Rejected WebSocket client: the API token does not match. Open ' +
        'Settings → Devices & services → WhatsApp Bridge in Home Assistant and use ' +
        'Reauthenticate (or reload the integration to get the prompt) with the exact ' +
        'same token as this add-on\'s api_token option.',
};

// Distinguish notifications when two bridge add-ons run on one Home Assistant.
const notificationInstance = String(process.env.HOSTNAME || '').replace(/[^a-zA-Z0-9_-]/g, '_');
const AUTH_NOTIFICATION_ID = notificationInstance
    ? `wa_bridge_api_token_${notificationInstance}`
    : 'wa_bridge_api_token';

function authNotification(reason) {
    const title = notificationInstance
        ? `WhatsApp Bridge (${notificationInstance}): Home Assistant cannot connect`
        : 'WhatsApp Bridge: Home Assistant cannot connect';
    const messages = {
        missing_token:
            'The bridge rejected a connection that sent **no API token**. If this was ' +
            'Home Assistant, the integration is probably older than 3.1.0 and cannot ' +
            'send a token.\n\n' +
            '**If Settings → Devices & services shows "WhatsApp Integration" (2.x):** ' +
            'that is the old integration and it can\'t be updated in place.\n' +
            '1. Delete the **WhatsApp Integration** entry.\n' +
            '2. Remove the old code. If the Marketplace update says it "changed its ' +
            'domain", uninstall it in the Marketplace, restart, and install **WhatsApp ' +
            'Bridge** again. If WhatsApp Bridge is already listed next to the old one, ' +
            'delete the `custom_components/whatsapp` folder by hand (File editor or ' +
            'Samba) and restart.\n' +
            '3. **Add Integration → WhatsApp Bridge**, enter the bridge URL and this ' +
            'add-on\'s `api_token`.\n' +
            '4. Change `whatsapp.*` actions and `platform: whatsapp` triggers to `wa_bridge`.\n\n' +
            '**Otherwise:** update **WhatsApp Bridge** in the Marketplace/HACS (it ' +
            'updates separately from the add-on), restart Home Assistant, then enter the ' +
            '`api_token` when prompted under **Settings → Devices & services** (or use ' +
            '**Reauthenticate**).',
        invalid_token:
            'The bridge rejected a connection whose API token does **not** match this ' +
            'add-on\'s `api_token` option.\n\n' +
            '1. Open **Settings → Devices & services → WhatsApp Bridge** in Home ' +
            'Assistant.\n' +
            '2. Choose **Reauthenticate** — or reload the integration to get the ' +
            'prompt.\n' +
            '3. Enter exactly the same token as the add-on\'s `api_token` option.',
    };
    return { title, message: messages[reason] || messages.invalid_token };
}

const AUTH_NOTIFICATION_INTERVAL_MS = 60 * 60 * 1000;
const lastAuthNotificationAt = {};
let authNotificationPosted = false;
let authNotificationWarned = false;

function supervisorService(service, body) {
    return fetch(`http://supervisor/core/api/services/persistent_notification/${service}`, {
        method: 'POST',
        headers: {
            Authorization: `Bearer ${process.env.SUPERVISOR_TOKEN}`,
            'Content-Type': 'application/json',
        },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(10000),
    }).then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res;
    });
}

function warnNotificationError(err) {
    if (authNotificationWarned) return;
    authNotificationWarned = true;
    console.warn(`Could not post a Home Assistant persistent notification: ${err && err.message}`);
}

function notifyRejectedClient(reason) {
    if (!process.env.SUPERVISOR_TOKEN) return;
    const now = Date.now();
    if (now - (lastAuthNotificationAt[reason] || 0) < AUTH_NOTIFICATION_INTERVAL_MS) return;
    lastAuthNotificationAt[reason] = now;
    const { title, message } = authNotification(reason);
    supervisorService('create', {
        notification_id: AUTH_NOTIFICATION_ID,
        title,
        message,
    }).then(() => {
        authNotificationPosted = true;
    }).catch(warnNotificationError);
}

function onAuthenticatedClient() {
    if (!authNotificationPosted || !process.env.SUPERVISOR_TOKEN) return;
    authNotificationPosted = false;
    supervisorService('dismiss', { notification_id: AUTH_NOTIFICATION_ID })
        .catch(warnNotificationError);
}

function warnRejectedClient(reason) {
    // Unauthenticated probes are cheap for an attacker, so do not let them
    // flood the add-on log one line per handshake.
    const now = Date.now();
    if (now - lastAuthWarningAt < AUTH_WARNING_INTERVAL_MS) {
        suppressedAuthWarnings += 1;
        return;
    }
    const suppressed = suppressedAuthWarnings > 0
        ? ` (${suppressedAuthWarnings} more rejected since the previous log)`
        : '';
    const message = REJECTION_MESSAGES[reason] || 'Rejected WebSocket client: missing or invalid API token.';
    console.warn(`${message}${suppressed}`);
    lastAuthWarningAt = now;
    suppressedAuthWarnings = 0;
}

function attachServer() {
    wss = new WebSocketServer({
        port: PORT,
        verifyClient: (info, cb) => {
            if (isAuthorizedRequest(info && info.req)) {
                onAuthenticatedClient();
                cb(true);
                return;
            }
            const reason = rejectionReason(info && info.req);
            warnRejectedClient(reason);
            notifyRejectedClient(reason);
            cb(false, 401, 'Unauthorized');
        },
    });
    wss.on('listening', () => {
        console.log(`WebSocket server started on port ${PORT}`);
        console.log('WebSocket clients must authenticate with the API token.');
    });

wss.on('connection', (ws) => {
    console.log('New authenticated client connected');

    if (isReady) {
        ws.send(JSON.stringify({ type: 'status', status: 'ready' }));
    } else if (lastQr) {
        ws.send(JSON.stringify({ type: 'qr', data: lastQr }));
    } else {
        ws.send(JSON.stringify({ type: 'status', status: 'initializing' }));
    }

    ws.on('message', async (message) => {
        try {
            const data = JSON.parse(message);
            console.log('Received command:', data);

            if (!sock || !isReady) {
                replyNotReady(ws, data);
                return;
            }

            if (data.type === 'send_message') {
                await handleSendMessage(data);
            } else if (data.type === 'send_poll') {
                const { number, group_name, group_id, message: pollQuestion, options, allow_multiple_answers } = data;
                await handleSendPoll(number, group_name, group_id, pollQuestion, options, allow_multiple_answers);
            } else if (data.type === 'broadcast') {
                const { targets, message: text, media } = data;
                if (Array.isArray(targets) && targets.length > 0) {
                    console.log(`Broadcasting message to ${targets.length} targets.`);
                    for (const target of targets) {
                        await handleSendMessage({ number: target, message: text, group_name: target, media });
                    }
                } else {
                    console.error('No targets provided for broadcast.');
                }
            } else if (data.type === 'get_groups') {
                await handleGetGroups(ws);
            } else if (data.type === 'set_group_subject') {
                const { group_id, subject } = data;
                await handleSetGroupSubject(ws, group_id, subject);
            } else if (data.type === 'set_group_picture') {
                const { group_id, media } = data;
                await handleSetGroupPicture(ws, group_id, media);
            } else if (data.type === 'send_event') {
                const { number, group_name, group_id, name, description, location, start_time, end_time, call_type } = data;
                await handleSendEvent(number, group_name, group_id, name, description, location, start_time, end_time, call_type);
            }
        } catch (error) {
            console.error('Error processing message:', error);
        }
    });
});
}

async function resolveChatId(number, group_name, group_id) {
    if (typeof group_id === 'number' && !Number.isSafeInteger(group_id)) {
        console.warn(`group_id ${group_id} arrived as a number and lost precision. Send it as text (update the integration).`);
    }
    if (group_id) {
        const bare = String(group_id).replace(/@g\.us$/, '');
        if (/^[\d-]+$/.test(bare)) {
            const chatId = toGroupJid(group_id);
            console.log(`Using group ID directly: ${chatId}`);
            return chatId;
        }
        // A group name in the id field: look it up as a name instead of
        // silently sending to a non-existent JID.
        console.log(`group_id "${group_id}" is not a group ID, looking it up as a group name`);
        group_name = group_id;
    }

    if (group_name) {
        try {
            let group = groupsByName.get(String(group_name).toLowerCase());
            if (!group) {
                await refreshGroups();
                group = groupsByName.get(String(group_name).toLowerCase());
            }
            if (group) {
                console.log(`Found group '${group.subject}' with ID: ${group.id}`);
                return group.id;
            }
            console.log(`Group "${group_name}" not found. Run wa_bridge.get_groups to see the exact names.`);
        } catch (err) {
            console.error('Error fetching chats:', err);
        }
    }

    if (number && !String(number).includes('@')) {
        return toSendJid(number);
    }

    return number ? toSendJid(number) : null;
}

function mentionEntries(value) {
    if (!value) return [];
    const list = Array.isArray(value) ? value : String(value).split(',');
    return list.map(item => String(item).trim()).filter(Boolean);
}

function mentionPhone(value) {
    const user = String(value).split('@')[0].split(':')[0];
    return user.replace(/\D/g, '');
}

function withMentions(text, rawMentions) {
    const phones = [];
    const mentions = [];
    for (const entry of mentionEntries(rawMentions)) {
        const phone = mentionPhone(entry);
        if (!phone) continue;
        const jid = `${phone}@s.whatsapp.net`;
        if (mentions.includes(jid)) continue;
        phones.push(phone);
        mentions.push(jid);
    }
    if (!mentions.length) return { text: text || '' };
    let body = text || '';
    const missing = phones.filter(phone => !new RegExp(`@${phone}(?!\\d)`).test(body));
    if (missing.length) {
        const suffix = missing.map(phone => `@${phone}`).join(' ');
        body = body ? `${body} ${suffix}` : suffix;
    }
    return { text: body, mentions };
}

function outgoingContent(text, media, rawMentions) {
    const mentioned = withMentions(text, rawMentions);
    if (!media) {
        return mentioned.mentions ? mentioned : { text: mentioned.text };
    }

    const buffer = Buffer.from(media.data, 'base64');
    const mime = media.mimetype || 'application/octet-stream';
    const caption = text || undefined;

    if (mime === 'image/gif') {
        // WhatsApp silently drops image/gif sent as a photo — send it as a file.
        if (mentioned.mentions) {
            console.error('Mentions are only sent with text, photo, and video messages.');
        }
        return {
            document: buffer,
            mimetype: 'image/gif',
            fileName: media.filename || 'animation.gif',
            caption,
        };
    }
    if (mime.startsWith('image/') || mime.startsWith('video/')) {
        const content = mime.startsWith('image/')
            ? { image: buffer, caption: mentioned.text || undefined, mimetype: mime }
            : { video: buffer, caption: mentioned.text || undefined, mimetype: mime };
        if (content.video && media.gif_playback) content.gifPlayback = true;
        if (mentioned.mentions) content.mentions = mentioned.mentions;
        return content;
    }
    if (mentioned.mentions) {
        console.error('Mentions are only sent with text, photo, and video messages.');
    }
    if (mime.startsWith('audio/')) {
        return { audio: buffer, mimetype: mime, ptt: false };
    }
    return {
        document: buffer,
        mimetype: mime,
        fileName: media.filename || 'file',
        caption,
    };
}

async function handleSendMessage({ number, message: text, group_name, group_id, media, mentions, expiration }) {
    if (expiration !== undefined && ![86400, 604800, 7776000].includes(expiration)) {
        throw new Error('Invalid expiration: expected 86400, 604800 or 7776000 seconds');
    }
    const chatId = await resolveChatId(number, group_name, group_id);

    if (chatId) {
        try {
            const content = outgoingContent(text, media, mentions);
            const sent = expiration === undefined
                ? await sock.sendMessage(chatId, content)
                : await sock.sendMessage(chatId, content, { ephemeralExpiration: expiration });
            if (sent) rememberSent(sent);
            console.log(`Sent ${media ? 'media ' : ''}message to ${chatId} (id ${sent?.key?.id || 'unknown'}): ${text || '(no caption)'}`);
        } catch (sendErr) {
            console.error(`Failed to send message to ${chatId}:`, sendErr);
        }
    } else {
        console.error('No valid destination (number or group_name) provided.');
    }
}

async function handleSendPoll(number, group_name, group_id, pollQuestion, options, allow_multiple_answers) {
    const chatId = await resolveChatId(number, group_name, group_id);

    if (chatId) {
        try {
            const sent = await sock.sendMessage(chatId, {
                poll: {
                    name: pollQuestion,
                    values: options,
                    selectableCount: allow_multiple_answers ? 0 : 1,
                },
            });
            if (sent) {
                rememberPoll(sent);
                rememberSent(sent);
            }
            console.log(`Sent poll to ${chatId} (id ${sent?.key?.id || 'unknown'}): ${pollQuestion}`);
        } catch (sendErr) {
            console.error(`Failed to send poll to ${chatId}:`, sendErr);
        }
    } else {
        console.error('No valid destination (number or group_name) provided for poll.');
    }
}

async function handleSendEvent(number, group_name, group_id, eventName, eventDescription, eventLocation, eventStartTime, eventEndTime, eventCallType) {
    const chatId = await resolveChatId(number, group_name, group_id);

    if (!chatId) {
        console.error('No valid destination (number or group_name) provided for event.');
        return;
    }

    try {
        const eventMessage = {
            name: eventName,
            isCanceled: false,
            isScheduleCall: eventCallType === 'video' || eventCallType === 'voice',
            startTime: Math.floor(new Date(eventStartTime).getTime() / 1000),
        };
        if (eventDescription) eventMessage.description = eventDescription;
        if (eventEndTime) eventMessage.endTime = Math.floor(new Date(eventEndTime).getTime() / 1000);
        if (eventLocation) {
            const location = String(eventLocation);
            eventMessage.location = location.startsWith('http')
                ? { name: location, url: location }
                : { name: location };
        }

        const created = generateWAMessageFromContent(chatId, { eventMessage }, {
            userJid: sock.user.id,
        });
        await sock.relayMessage(chatId, created.message, { messageId: created.key.id });
        rememberSent(created);
        console.log(`Sent event to ${chatId} (id ${created.key?.id || 'unknown'}): ${eventName}`);
    } catch (sendErr) {
        console.error(`Failed to send event to ${chatId}:`, sendErr);
    }
}

async function handleGetGroups(ws) {
    try {
        const groups = await refreshGroups();
        const data = Object.values(groups).map(group => ({
            id: group.id,
            name: group.subject,
        }));
        console.log(`Returning ${data.length} groups.`);
        ws.send(JSON.stringify({ type: 'get_groups_response', data }));
    } catch (err) {
        console.error('Error fetching groups:', err);
        ws.send(JSON.stringify({ type: 'get_groups_response', data: [], error: err.message }));
    }
}

async function handleSetGroupSubject(ws, group_id, subject) {
    if (!group_id || !subject) {
        console.error('group_id and subject are required for set_group_subject.');
        ws.send(JSON.stringify({ type: 'set_group_subject_response', success: false, error: 'group_id and subject are required' }));
        return;
    }

    const chatId = toGroupJid(group_id);

    try {
        await sock.groupUpdateSubject(chatId, subject);
        const cached = groupsByJid.get(chatId);
        if (cached) rememberGroup({ ...cached, subject });
        console.log(`Set group subject for ${chatId} to "${subject}"`);
        ws.send(JSON.stringify({ type: 'set_group_subject_response', success: true }));
    } catch (err) {
        console.error(`Failed to set group subject for ${chatId}:`, err);
        ws.send(JSON.stringify({ type: 'set_group_subject_response', success: false, error: err.message }));
    }
}

async function handleSetGroupPicture(ws, group_id, media) {
    if (!group_id || !media) {
        console.error('group_id and media are required for set_group_picture.');
        ws.send(JSON.stringify({ type: 'set_group_picture_response', success: false, error: 'group_id and media are required' }));
        return;
    }

    const chatId = toGroupJid(group_id);

    try {
        const buffer = Buffer.from(media.data, 'base64');
        await sock.updateProfilePicture(chatId, buffer);
        console.log(`Set group picture for ${chatId}`);
        ws.send(JSON.stringify({ type: 'set_group_picture_response', success: true }));
    } catch (err) {
        console.error(`Failed to set group picture for ${chatId}:`, err);
        ws.send(JSON.stringify({ type: 'set_group_picture_response', success: false, error: err.message }));
    }
}

function passesIncomingFilters({ isGroup, chatName, senderJid }) {
    if (incomingMode === 'groups_only' && !isGroup) return false;

    if (incomingMode === 'numbers_only') {
        // Direct messages only, and only from the allowed numbers.
        return !isGroup && allowedNumbersSet.has(senderJid);
    }

    if (allowedGroupsLower.length > 0) {
        if (!isGroup || !allowedGroupsLower.includes((chatName || '').toLowerCase())) return false;
    }

    // In 'all' mode the number list is an extra sender filter. It is not
    // applied to 'groups_only' mode: group message senders are participants,
    // not direct contacts, so a number filter would drop every group message.
    if (allowedNumbersSet.size > 0 && incomingMode === 'all') {
        if (isGroup || !allowedNumbersSet.has(senderJid)) return false;
    }

    return true;
}

async function handleIncomingMessage(msg) {
    if (!msg.message || !msg.key) return;
    // Poll vote updates are handled separately; never forward them as messages.
    if (unwrapMessage(msg.message)?.pollUpdateMessage) return;
    rememberPoll(msg);

    if (msg.key.fromMe && !detectOwnMessages) return;
    if (msg.key.remoteJid === 'status@broadcast') return;

    const remoteJid = msg.key.remoteJid;
    const isGroup = isGroupChat(remoteJid);
    let senderJid = await senderPhoneJid(msg.key, isGroup);
    if (String(senderJid).endsWith('@lid')) {
        if (!isGroup) {
            console.error(`Dropping direct message from ${senderJid} until a phone number is known.`);
            return;
        }
        console.error(`Group message from ${senderJid} has no phone number yet.`);
        senderJid = '';
    }
    let chatName = '';

    if (isGroup) {
        chatName = await chatDisplayName(remoteJid);
    }

    if (!passesIncomingFilters({ isGroup, chatName, senderJid })) return;

    const info = mediaInfo(msg.message);
    const content = unwrapMessage(msg.message);
    const payloadData = {
        from: isGroup ? remoteJid : senderJid,
        to: isGroup ? remoteJid : await toPhoneJid(sock.user?.id),
        body: messageBody(msg.message),
        timestamp: Number(msg.messageTimestamp) || Math.floor(Date.now() / 1000),
        hasMedia: Boolean(info),
        author: isGroup ? senderJid : null,
        sender: phoneFromJid(msg.key.fromMe ? (sock?.user?.id || '') : senderJid),
        senderName: msg.key.fromMe
            ? (sock?.user?.name || msg.pushName || '')
            : (msg.pushName || ''),
        deviceType: null,
        isForwarded: Boolean(content?.extendedTextMessage?.contextInfo?.isForwarded
            || content?.imageMessage?.contextInfo?.isForwarded
            || content?.videoMessage?.contextInfo?.isForwarded),
        fromMe: Boolean(msg.key.fromMe),
        chatName,
        isGroup,
        groupId: isGroup ? remoteJid : null,
    };

    if (info && mediaDownloadRoot) {
        try {
            const buffer = await downloadMediaMessage(msg, 'buffer', {}, {
                logger,
                reuploadRequest: sock.updateMediaMessage,
            });
            const saved = await saveIncomingBuffer(buffer, info);
            payloadData.mediaPath = saved.path;
            payloadData.mediaFilename = saved.filename;
            payloadData.mediaMimetype = saved.mimetype;
        } catch (err) {
            console.error('Error saving incoming media:', err);
        }
    }

    logIncomingData('MESSAGE', payloadData, msg);
    broadcast({ type: 'message', data: payloadData });
}

async function handlePollUpdate(msg) {
    const pollUpdate = unwrapMessage(msg?.message)?.pollUpdateMessage;
    if (!pollUpdate?.pollCreationMessageKey) return;
    const stored = findStoredPoll(pollUpdate.pollCreationMessageKey);
    if (!stored) {
        console.error('Poll vote received for an unknown poll.');
        return;
    }
    const me = { id: sock?.user?.id, lid: sock?.user?.lid };
    const decrypted = await decryptStoredPollVote(msg, stored, me);
    if (!decrypted) return;
    updateMessageWithPollUpdate(stored, {
        pollUpdateMessageKey: msg.key,
        vote: decrypted.vote,
        senderTimestampMs: Number(pollUpdate.senderTimestampMs?.toNumber?.() ?? pollUpdate.senderTimestampMs) || 0,
    });
    saveStoredPolls();
    const votes = getAggregateVotesInPollMessage(
        { message: stored.message, pollUpdates: stored.pollUpdates },
        me.id ? jidNormalizedUser(String(me.id)) : undefined,
    );
    await emitPollVotes(stored.key, votes);
}

async function emitPollVotes(key, votes) {
    const id = pollKey(key);
    const previous = pollVoteState.get(id) || new Map();
    const next = new Map();
    const isGroup = isGroupChat(key.remoteJid);
    const chatName = isGroup ? await chatDisplayName(key.remoteJid) : '';

    for (const option of votes) {
        for (const voterJid of option.voters) {
            const legacy = await toPhoneJid(voterJid);
            if (String(legacy).endsWith('@lid')) {
                console.error(`Skipping poll vote from ${voterJid} until a phone number is known.`);
                continue;
            }
            const selected = next.get(legacy) || [];
            selected.push({ name: option.name });
            next.set(legacy, selected);
        }
    }

    for (const [voterJid, selectedOptions] of next) {
        const before = JSON.stringify(previous.get(voterJid) || []);
        if (before === JSON.stringify(selectedOptions)) continue;

        const voter = phoneFromJid(voterJid);
        if (!passesIncomingFilters({ isGroup, chatName, senderJid: `${voter}@c.us` })) continue;

        const payloadData = {
            voter,
            group_id: isGroup ? phoneFromJid(key.remoteJid) : null,
            selectedOptions,
            pollCreationMessageId: key.id,
            timestamp: Math.floor(Date.now() / 1000),
        };
        logIncomingData('VOTE_UPDATE', payloadData, { key, selectedOptions });
        broadcast({ type: 'poll_vote', data: payloadData });
    }

    pollVoteState.set(id, next);
}

async function handleConnectionUpdate(update) {
    const { connection, lastDisconnect, qr } = update;

    if (qr) {
        console.log('QR Code received');
        lastQr = qr;
        isReady = false;
        qrcode.toString(qr, { type: 'terminal', small: true }, (err, url) => {
            if (!err) console.log(url);
            console.log('QR code hard to scan here? Add the WhatsApp integration in Home Assistant and scan the QR image from its notification instead.');
        });
        broadcast({ type: 'qr', data: qr });
    }

    if (connection === 'open') {
        reconnectAttempts = 0;
        if (reconnectTimer) {
            clearTimeout(reconnectTimer);
            reconnectTimer = null;
        }
        console.log('WhatsApp Client is ready!');
        isReady = true;
        lastQr = null;
        broadcast({ type: 'status', status: 'authenticated' });
        broadcast({ type: 'status', status: 'ready' });
        try {
            await refreshGroups();
        } catch (err) {
            console.error('Error fetching groups after connect:', err);
        }
    }

    if (connection === 'close') {
        isReady = false;
        const statusCode = lastDisconnect?.error?.output?.statusCode;
        const loggedOut = isLoggedOut(statusCode);
        console.error('WhatsApp connection closed', statusCode || lastDisconnect?.error || '');

        if (loggedOut) {
            broadcast({ type: 'status', status: 'auth_failure' });
            try {
                await fs.promises.rm(authPath, { recursive: true, force: true });
            } catch (err) {
                console.error('Error clearing WhatsApp session:', err);
            }
            console.error('WhatsApp logged out. Restart the add-on to scan a new QR code.');
            return;
        }

        broadcast({ type: 'status', status: 'disconnected' });
        scheduleReconnect('the connection close');
    }
}

const RECONNECT_BASE_DELAY_MS = 3000;
const RECONNECT_MAX_DELAY_MS = 60000;
let reconnectAttempts = 0;
let reconnectTimer = null;

function reconnectDelay(attempt) {
    // 3s, 6s, 12s, 24s, 48s, then capped at 60s.
    return Math.min(RECONNECT_BASE_DELAY_MS * 2 ** attempt, RECONNECT_MAX_DELAY_MS);
}

function scheduleReconnect(reason) {
    if (reconnectTimer) return;
    const delay = reconnectDelay(reconnectAttempts);
    reconnectAttempts += 1;
    const suffix = reason ? ` after ${reason}` : '';
    console.log(`Reconnecting to WhatsApp in ${delay / 1000}s (attempt ${reconnectAttempts})${suffix}...`);
    reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        startSocket().catch((err) => {
            console.error(`Failed to start the WhatsApp connection: ${err && err.message}`);
            scheduleReconnect('the failed start');
        });
    }, delay);
}

async function resolveWaVersion() {
    // The WhatsApp Web version baked into Baileys goes stale, and WhatsApp
    // then refuses to link the device ("Can't link new devices right now").
    if (waVersion || !fetchLatestWaWebVersion) return;
    try {
        const latest = await fetchLatestWaWebVersion({ signal: AbortSignal.timeout(10000) });
        if (latest?.isLatest && Array.isArray(latest.version)) {
            waVersion = latest.version;
            console.log(`Using WhatsApp Web version ${waVersion.join('.')}`);
            return;
        }
        console.warn('Could not get the current WhatsApp Web version, using the built-in one.');
    } catch (err) {
        console.warn(`Could not get the current WhatsApp Web version, using the built-in one: ${err && err.message}`);
    }
}

async function startSocket() {
    if (starting) return;
    starting = true;
    try {
        const { state, saveCreds } = await useMultiFileAuthState(authPath);
        await resolveWaVersion();
        const socket = makeWASocket({
            ...(waVersion ? { version: waVersion } : {}),
            auth: state,
            logger,
            printQRInTerminal: false,
            browser: Browsers.ubuntu('Chrome'),
            syncFullHistory: false,
            markOnlineOnConnect: false,
            generateHighQualityLinkPreview: false,
            getMessage: resendLookup,
        });
        sock = socket;
        socket.ev.on('creds.update', saveCreds);
        socket.ev.on('messages.update', (updates) => {
            for (const { key, update } of updates) {
                logDeliveryUpdate(key, update);
            }
        });
        socket.ev.on('connection.update', (update) => {
            handleConnectionUpdate(update).catch((err) => {
                console.error('Error handling connection update:', err);
            });
        });

        if (incomingMode !== 'disabled') {
            socket.ev.on('messages.upsert', async ({ messages, type }) => {
                if (type !== 'notify') return;
                for (const msg of messages) {
                    try {
                        if (unwrapMessage(msg.message)?.pollUpdateMessage) {
                            await handlePollUpdate(msg);
                            continue;
                        }
                        await handleIncomingMessage(msg);
                    } catch (err) {
                        console.error('Error handling incoming message:', err);
                    }
                }
            });
            socket.ev.on('messages.update', async (updates) => {
                for (const { key, update } of updates) {
                    if (!update?.pollUpdates || !key) continue;
                    const stored = findStoredPoll(key);
                    if (!stored) {
                        console.error('Poll vote received for an unknown poll.');
                        continue;
                    }
                    try {
                        const votes = getAggregateVotesInPollMessage({
                            message: stored.message,
                            pollUpdates: update.pollUpdates,
                        }, socket.user?.id);
                        await emitPollVotes(key, votes);
                    } catch (err) {
                        console.error('Error handling poll vote:', err);
                    }
                }
            });
        }
    } finally {
        starting = false;
    }
}

async function startClient() {
    console.log('Initializing WhatsApp client...');
    let baileys;
    try {
        // Without Baileys there is nothing to retry — only a Supervisor or
        // manual restart can fix this, so exiting is the right signal.
        baileys = await import('@whiskeysockets/baileys');
    } catch (err) {
        console.error('Failed to initialize client:', err);
        console.log('Exiting to trigger restart and lock cleanup...');
        process.exit(1);
    }
    makeWASocket = baileys.default;
    ({
        useMultiFileAuthState,
        DisconnectReason,
        downloadMediaMessage,
        getAggregateVotesInPollMessage,
        generateWAMessageFromContent,
        Browsers,
        isLidUser,
        fetchLatestWaWebVersion,
        decryptPollVote,
        getKeyAuthor,
        jidNormalizedUser,
        updateMessageWithPollUpdate,
    } = baileys);
    loadStoredPolls();
    await new Promise(resolve => setTimeout(resolve, 2000));
    try {
        await startSocket();
    } catch (err) {
        // Transient failures (auth state, network) recover on their own:
        // keep retrying with backoff instead of leaving the bridge dead.
        console.error(`Failed to start the WhatsApp connection: ${err && err.message}`);
        scheduleReconnect('the failed start');
    }
}

if (incomingMode === 'disabled') {
    console.log('Incoming message handling is DISABLED. The bridge will not forward any received messages to Home Assistant.');
}

if (require.main === module) {
    if (!apiToken) {
        console.error('FATAL: Refusing to start the WhatsApp bridge without WebSocket authentication.');
        console.error('Set the add-on option "api_token" (or the API_TOKEN environment variable) to a shared secret.');
        process.exit(1);
    }
    attachServer();
    startClient();
}

module.exports = {
    toLegacyJid,
    toPhoneJid,
    toGroupJid,
    resolveChatId,
    isGroupChat,
    isLoggedOut,
    reconnectDelay,
    senderPhoneJid,
    rememberPoll,
    loadStoredPolls,
    pollMessages,
    findStoredPoll,
    sentMessages,
    rememberSent,
    findSent,
    resendLookup,
    SENT_STATUS_LABELS,
    logDeliveryUpdate,
    decryptStoredPollVote,
    handlePollUpdate,
    handleIncomingMessage,
    phoneFromJid,
    withMentions,
    outgoingContent,
    handleSendMessage,
    requestToken,
    isAuthorizedRequest,
    rejectionReason,
    replyNotReady,
    authNotification,
    passesIncomingFilters,
    setSocket(next) {
        sock = next;
    },
    setWss(next) {
        wss = next;
    },
};
