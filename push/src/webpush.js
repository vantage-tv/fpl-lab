// Web Push without any library: payload encryption (RFC 8291 on top of RFC 8188, "aes128gcm") and the signed header that
// says who is sending (VAPID, RFC 8292). Uses only WebCrypto, so the same code runs on Cloudflare and in Node's tests.

const enc = new TextEncoder();
export const b64u = buf => { let s = ""; for (const b of new Uint8Array(buf)) s += String.fromCharCode(b); return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); };
export function unb64u(s) {
  if (typeof s !== "string" || !/^[A-Za-z0-9_-]*={0,2}$/.test(s)) throw new Error("not base64url");
  const t = atob(s.replace(/=+$/, "").replace(/-/g, "+").replace(/_/g, "/")), out = new Uint8Array(t.length);
  for (let i = 0; i < t.length; i++) out[i] = t.charCodeAt(i);
  return out;
}
const join = (...parts) => { const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0)); let at = 0; for (const p of parts) { out.set(p, at); at += p.length; } return out; };
async function hkdf(salt, secret, info, length) {
  const key = await crypto.subtle.importKey("raw", secret, "HKDF", false, ["deriveBits"]);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt, info }, key, length * 8));
}

export const RECORD = 4096;                 // one record, as RFC 8291 requires; push services must take 4096 bytes and may refuse more
export const MAX_TEXT = 3900;
export const PAD = 256;                     // messages are padded to a multiple of this, so their length says little about what's in them

// A device's public key is a point on the P-256 curve; importing it checks that it really is one.
export const deviceKey = raw => crypto.subtle.importKey("raw", raw, { name: "ECDH", namedCurve: "P-256" }, false, []);

// text -> the body of the push request. `fixed` ({keys, salt}) exists only so the RFC's own example can be checked: every
// real message gets a new key pair and a new salt.
export async function encrypt(text, p256dh, auth, { pad = PAD, fixed = null } = {}) {
  const plain = enc.encode(text);
  if (plain.length > MAX_TEXT) throw new Error("message too long");
  const theirs = unb64u(p256dh), theirKey = await deviceKey(theirs);
  const keys = fixed ? fixed.keys : await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
  const salt = fixed ? fixed.salt : crypto.getRandomValues(new Uint8Array(16));
  const mine = new Uint8Array(await crypto.subtle.exportKey("raw", keys.publicKey));
  const shared = new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: theirKey }, keys.privateKey, 256));
  const ikm = await hkdf(unb64u(auth), shared, join(enc.encode("WebPush: info\0"), theirs, mine), 32);
  const [cek, nonce] = await Promise.all([hkdf(salt, ikm, enc.encode("Content-Encoding: aes128gcm\0"), 16), hkdf(salt, ikm, enc.encode("Content-Encoding: nonce\0"), 12)]);
  const size = pad ? Math.min(MAX_TEXT + 1, Math.ceil((plain.length + 1) / pad) * pad) : plain.length + 1;
  const record = new Uint8Array(size); record.set(plain); record[plain.length] = 2;       // 2 = the last record; zeros after it are padding
  const key = await crypto.subtle.importKey("raw", cek, "AES-GCM", false, ["encrypt"]);
  const sealed = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce }, key, record));
  const head = new Uint8Array(21); head.set(salt); new DataView(head.buffer).setUint32(16, RECORD); head[20] = mine.length;
  return join(head, mine, sealed);
}

// The Worker's own key pair for VAPID. The public half goes to browsers, the private half never leaves the Worker's storage.
export async function newVapid() {
  const k = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]);
  return { pub: b64u(await crypto.subtle.exportKey("raw", k.publicKey)), jwk: await crypto.subtle.exportKey("jwk", k.privateKey) };
}
// The Authorization header for one push service. It may be reused until it expires; 24 hours is the longest allowed.
export async function vapidHeader(vapid, endpoint, contact, now, hours = 12) {
  const exp = Math.floor(now / 1000) + hours * 3600, part = o => b64u(enc.encode(JSON.stringify(o)));
  const text = `${part({ typ: "JWT", alg: "ES256" })}.${part({ aud: new URL(endpoint).origin, exp, sub: contact })}`;
  const key = await crypto.subtle.importKey("jwk", vapid.jwk, { name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, enc.encode(text));
  return { header: `vapid t=${text}.${b64u(sig)}, k=${vapid.pub}`, until: exp * 1000 };
}
