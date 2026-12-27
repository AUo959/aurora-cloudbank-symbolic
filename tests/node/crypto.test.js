import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import { randomBytes } from 'node:crypto';

import {
  decryptPayload,
  encryptPayload,
  isEncryptionAvailable,
} from '../../src/core/command_node/encryption.js';

const originalEncryptionKey = process.env.AES_KEY_256_HEX;
const replacedEncryptionKey = !/^[0-9a-f]{64}$/i.test(originalEncryptionKey ?? '');

if (replacedEncryptionKey) {
  process.env.AES_KEY_256_HEX = randomBytes(32).toString('hex');
}

after(() => {
  if (replacedEncryptionKey) {
    if (originalEncryptionKey === undefined) {
      delete process.env.AES_KEY_256_HEX;
    } else {
      process.env.AES_KEY_256_HEX = originalEncryptionKey;
    }
  }
});

test('encrypt/decrypt round trip uses AES-256 key material', () => {
  const payload = {
    message: 'Encryption test string',
    metadata: { anchor: 'T1', sequence: 7 },
  };
  const encrypted = encryptPayload(payload);
  const decrypted = decryptPayload(encrypted);

  assert.equal(isEncryptionAvailable(), true);
  assert.deepEqual(decrypted, payload);
  assert.match(encrypted.iv, /^[0-9a-f]{24}$/i);
  assert.match(encrypted.tag, /^[0-9a-f]{32}$/i);
  assert.match(encrypted.data, /^[0-9a-f]+$/i);
});

test('encrypting the same payload uses a fresh IV', () => {
  const payload = { message: 'repeatable plaintext' };
  const first = encryptPayload(payload);
  const second = encryptPayload(payload);

  assert.notEqual(first.iv, second.iv);
  assert.notEqual(first.data, second.data);
});

test('a payload changed after encryption is rejected', () => {
  const encrypted = encryptPayload({ message: 'protected payload' });
  const flipped = (parseInt(encrypted.data.slice(0, 2), 16) ^ 1).toString(16).padStart(2, '0');

  assert.throws(
    () => decryptPayload({ ...encrypted, data: flipped + encrypted.data.slice(2) }),
    /unable to authenticate/i
  );
});

test('a payload without a tag, or with a shortened one, is rejected', () => {
  const { tag, ...untagged } = encryptPayload({ message: 'protected payload' });

  assert.throws(() => decryptPayload(untagged), /no authentication tag/);
  assert.throws(() => decryptPayload({ ...untagged, tag: tag.slice(0, 8) }), /tag/i);
});

test('encryption fails closed when key material is absent', () => {
  const testKey = process.env.AES_KEY_256_HEX;
  delete process.env.AES_KEY_256_HEX;

  try {
    assert.equal(isEncryptionAvailable(), false);
    assert.throws(
      () => encryptPayload({ message: 'must not encrypt' }),
      /AES_KEY_256_HEX missing or invalid/
    );
    assert.throws(
      () => decryptPayload({ iv: '00'.repeat(12), tag: '00'.repeat(16), data: '00' }),
      /AES_KEY_256_HEX missing or invalid/
    );
  } finally {
    process.env.AES_KEY_256_HEX = testKey;
  }
});
