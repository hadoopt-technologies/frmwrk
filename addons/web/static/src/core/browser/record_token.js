import { session } from "@web/session";

/**
 * Record numbers in addresses, coded: /app/hrms-employees/99 is shown as /app/hrms-employees/b4k2m9x7q1t8w.
 * The same code as app/tools/record_token.py: change both together. Without a key in the session (switched off, or
 * not a user of the backend) numbers stay as they are.
 */
const ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz";
const TOKEN = /(^|%[0-9A-Fa-f]{2}|[^0-9A-Za-z])([a-hjkmnp-t][0-9a-hjkmnp-tv-z]{12})(?![0-9A-Za-z])/g;
const DELTA = 0x9e3779b9;
const ROUNDS = 32;
const encoded = new Map();

let words;
function keyWords() {
    if (words === undefined) {
        const key = session.record_url_key;
        words = key ? [0, 8, 16, 24].map((i) => parseInt(key.slice(i, i + 8), 16)) : null;
    }
    return words;
}

function mix(v, total, word) {
    return ((((v << 4) ^ (v >>> 5)) + v) ^ (total + word)) >>> 0;
}

/**
 * @param {number|string} number
 * @returns {number|string} the code of a record number; anything else comes back as it is
 */
export function hideRecordId(number) {
    const k = keyWords();
    const id = Number(number);
    if (!k || !session.record_url_hide || !Number.isInteger(id) || id <= 0 || id > 0xffffffff) {
        return number;
    }
    if (!encoded.has(id)) {
        let [v0, v1, total] = [0, id, 0];
        for (let i = 0; i < ROUNDS; i++) {
            v0 = (v0 + mix(v1, total, k[total & 3])) >>> 0;
            total = (total + DELTA) >>> 0;
            v1 = (v1 + mix(v0, total, k[(total >>> 11) & 3])) >>> 0;
        }
        let block = (BigInt(v0) << BigInt(32)) | BigInt(v1);
        let code = "";
        for (let i = 0; i < 12; i++) {
            code = ALPHABET[Number(block & BigInt(31))] + code;
            block >>= BigInt(5);
        }
        // the first character is a letter: a code is never taken for a number
        encoded.set(id, ALPHABET[10 + Number(block)] + code);
    }
    return encoded.get(id);
}

function decode(code, k) {
    const first = ALPHABET.indexOf(code[0]) - 10;
    if (first < 0 || first > 15) {
        return null;
    }
    let block = BigInt(first);
    for (const char of code.slice(1)) {
        block = (block << BigInt(5)) | BigInt(ALPHABET.indexOf(char));
    }
    let v0 = Number(block >> BigInt(32));
    let v1 = Number(block & BigInt(0xffffffff));
    let total = Number((BigInt(DELTA) * BigInt(ROUNDS)) & BigInt(0xffffffff));
    for (let i = 0; i < ROUNDS; i++) {
        v1 = (v1 - mix(v0, total, k[(total >>> 11) & 3])) >>> 0;
        total = (total - DELTA) >>> 0;
        v0 = (v0 - mix(v1, total, k[total & 3])) >>> 0;
    }
    return v0 === 0 && v1 ? v1 : null;
}

/**
 * @param {string} text an address, or a part of one
 * @returns {string} the same with every code replaced by its number
 */
export function showRecordIds(text) {
    const k = keyWords();
    if (!k || !text || typeof text !== "string") {
        return text;
    }
    return text.replace(TOKEN, (match, before, code) => {
        const id = decode(code, k);
        return id === null ? match : before + id;
    });
}

const PLAIN_KEYS = ["menu_id", "view_id", "action_id", "website_id"];

/**
 * @param {Object} search the query of an address
 * @returns {Object} the same with the record numbers coded: active_id=discuss.channel_12, active_ids=4,5, res_id=7
 */
export function hideRecordIdsInQuery(search) {
    if (!keyWords() || !session.record_url_hide) {
        return search;
    }
    return Object.fromEntries(
        Object.entries(search).map(([name, value]) => {
            if (!/(^|_)(id|ids)$/.test(name) || PLAIN_KEYS.includes(name) || !["number", "string"].includes(typeof value)) {
                return [name, value];
            }
            return [name, String(value).replace(/(^|[_,])(\d+)(?=,|$)/g, (m, before, id) => before + hideRecordId(id))];
        })
    );
}

// files, sign-in and addresses that another system calls: the same as PLAIN_PREFIXES of ir_http_record_ids.py
const PLAIN_PATHS =
    /^\/(web|websocket|payment|ht_sso|auth|auth_oauth|lti|saml|longpolling)(\/|$)|\/(callback|notify|notification|webhook|hook)s?(\/|$)/;

/**
 * @param {string} url a link shown on a form, to open or to copy
 * @returns {string} a link of ours with the record numbers coded; anything else comes back as it is
 */
export function hideRecordIdsInLink(url) {
    if (typeof url !== "string" || !keyWords() || !session.record_url_hide) {
        return url;
    }
    const match = url.match(/^(https?:\/\/[^/?#\s]+)?(\/[^?#\s]*)(\?[^#\s]*)?(#\S*)?$/);
    if (!match || match[2].startsWith("//")) {
        return url;
    }
    const [, origin = "", path, query = "", hash = ""] = match;
    if (origin && ![window.location.origin, (session["web.base.url"] || "").replace(/\/+$/, "")].includes(origin)) {
        return url;
    }
    const params = (text) =>
        text.replace(/([?&#])((?:\w+_)?id)=(\d+)(?=&|$)/g, (m, before, name, id) =>
            PLAIN_KEYS.includes(name) ? m : `${before}${name}=${hideRecordId(id)}`
        );
    if (PLAIN_PATHS.test(path)) {
        return origin + path + query + (path === "/web" ? params(hash) : hash);
    }
    const parts = path.split("/").map((part, i, all) => {
        if (/^\d+$/.test(part)) {
            return all[i - 1] === "page" ? part : hideRecordId(part);
        }
        return part;
    });
    return origin + parts.join("/") + params(query) + hash;
}
