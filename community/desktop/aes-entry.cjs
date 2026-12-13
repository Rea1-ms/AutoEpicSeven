'use strict';

// The same executable is used in both editions. Handle a community window
// before Alasio acquires the main instance lock or starts another backend.
const { app } = require('electron');
const command = process.argv.find(item => item.startsWith('--aes-community='));
if (command) {
  const match = /^--aes-community=(login|signin):([a-f0-9]{64})$/.exec(command);
  if (!match) app.exit(2);
  else require('./community.cjs').start(match[1], match[2]);
} else {
  process.env.AES_COMMUNITY_DESKTOP = process.execPath;
  require('./index.js');
}
