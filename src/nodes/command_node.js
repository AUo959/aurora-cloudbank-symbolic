// command_node.js – Orion CORE Node Command Dispatcher
// 🧬🛡️ Version: v1.0.0 – Symbolic Secure Bootstrap
//
// @deprecated This file is maintained for backward compatibility.
// Use the unified CommandNode from 'src/core/command_node/' for new code.
// Migration: Import { encryptPayload, dispatchSymbolicCommand } from '../core/command_node/index.js'
//
// The unified CommandNode provides:
// - encryptPayload() - same AES-256 encryption
// - CommandNode.dispatchSymbolicCommand() - same dispatch functionality
// - Additional routing, ethics, and THREADCORE features

require('dotenv').config();
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

// Import Aurora logging system
const { commandLogger } = require('../utils/aurora_logger.js');

// --- CONFIG ---
const AES_KEY = process.env.AES_KEY_256_HEX;
if (!AES_KEY || AES_KEY.length !== 64) {
  throw new Error(
    'AES_KEY_256_HEX missing or invalid. Please provide a 256-bit key as a hex string in .env'
  );
}

const SYMBOLIC_NODE_METADATA = {
  node: 'ORION_CORE_COMMAND',
  version: 'v1.0.0',
  mode: 'secure',
  deployTimestamp: new Date().toISOString(),
  linkedAgents: ['ZIPWIZ', 'PATCHWEAVER'],
  status: 'live',
};

// --- ENCRYPTION UTILITY ---
function encryptSymbolicPayload(payload) {
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv(
    'aes-256-gcm',
    Buffer.from(AES_KEY, 'hex'),
    iv
  );
  let encrypted = cipher.update(JSON.stringify(payload));
  encrypted = Buffer.concat([encrypted, cipher.final()]);
  return {
    iv: iv.toString('hex'),
    tag: cipher.getAuthTag().toString('hex'),
    data: encrypted.toString('hex'),
  };
}

// --- MAIN COMMAND DISPATCH ---
function dispatchSymbolicCommand(symbolicCommand) {
  commandLogger.info('🧬 Dispatching symbolic command node...', {
    command: symbolicCommand.action,
    glyph: symbolicCommand.glyph,
    anchor: 'EOS_SEED_ORION'
  });

  const encrypted = encryptSymbolicPayload({
    metadata: SYMBOLIC_NODE_METADATA,
    command: symbolicCommand,
    anchor: 'EOS_SEED_ORION',
  });

  fs.writeFileSync(
    path.join(__dirname, 'dispatch.encrypted.json'),
    JSON.stringify(encrypted, null, 2)
  );

  commandLogger.info('✅ Symbolic command encrypted and stored', {
    location: '/src/nodes/dispatch.encrypted.json',
    encrypted: true,
    anchor: 'EOS_SEED_ORION'
  });
}

// EXAMPLE USAGE (trigger)
if (require.main === module) {
  const sampleCommand = {
    action: 'SEAL_SYMBOLIC_THREAD',
    glyph: 'Caelion',
    message: 'Anchor locked. Awaiting ZIPWIZ confirmation.',
  };

  dispatchSymbolicCommand(sampleCommand);
}

module.exports = {
  dispatchSymbolicCommand,
};
