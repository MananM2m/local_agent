'use strict';

const http = require('node:http');
const fs = require('node:fs/promises');
const path = require('node:path');

// Deliberately avoid configurable hosts, proxy discovery and redirect handling.
async function request(route, body, folder) {
  if (typeof folder !== 'string' || !/^[A-Za-z]:[\\/]/.test(folder)) {
    throw Error('Run mananbot: Choose Installation Folder first.');
  }
  const tokenPath = path.join(folder, '.mananbot', 'api.token');
  const resolved = await fs.realpath(tokenPath).catch(() => {
    throw Error('Enable VS Code API and choose the installation folder.');
  });
  if (path.relative(tokenPath, resolved)) throw Error('Token links are unsupported.');
  const token = (await fs.readFile(resolved, 'utf8')
    .catch(() => { throw Error('Start the mananbot API to create its local token.'); })).trim();
  if (!/^[A-Za-z0-9_-]{43}$/.test(token)) throw Error('Invalid local token.');
  return new Promise((resolve, reject) => {
    const req = http.request({
      hostname: '127.0.0.1', port: 8765, path: route,
      agent: false, method: body ? 'POST' : 'GET',
      headers: {Authorization: 'Bearer ' + token, 'Content-Type': 'application/json'},
      signal: AbortSignal.timeout(15000),
    }, res => {
      res.on('error', reject);
      if (res.statusCode < 200 || res.statusCode >= 300) {
        res.destroy();
        reject(Error('mananbot returned HTTP ' + res.statusCode + '. Check the API, token and project permissions.'));
        return;
      }
      const chunks = [];
      let size = 0;
      res.on('data', data => {
        size += data.length;
        if (size > 4 * 1024 * 1024) res.destroy(Error('Response exceeded 4 MiB.'));
        else chunks.push(data);
      });
      res.on('end', () => {
        try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}')); }
        catch { reject(Error('Invalid mananbot API response.')); }
      });
    });
    req.on('error', err => reject(err.code === 'ECONNREFUSED'
      ? Error('Start the local mananbot API on port 8765.') : err));
    req.end(body ? JSON.stringify(body) : undefined);
  });
}

function createClient(transport, getFolder) {
  const send = transport || ((route, body) => request(route, body, getFolder?.()));
  return {
    async submit(root, prompt, readOnly, options = {}) {
      const task = await send('/tasks', {root, prompt, read_only: readOnly, ...options});
      if (typeof task.id !== 'string' || !/^[\w-]{1,128}$/.test(task.id)) throw Error('Invalid task ID.');
      if (readOnly && task.read_only !== true) {
        await send('/tasks/' + task.id + '/cancel', {}).catch(() => {});
        throw Error('API does not acknowledge read-only mode. Upgrade mananbot.');
      }
      return task.id;
    },
    status: id => send('/tasks/' + id),
    cancel: id => send('/tasks/' + id + '/cancel', {}),
  };
}

function parseEdit(raw, eol) {
  if (typeof raw !== 'string' || !raw.trim()) throw Error('No replacement returned.');
  const code = raw.match(/^\s*\x60{3}[^\r\n]*\r?\n([\s\S]*?)\r?\n\x60{3}\s*$/);
  return (code ? code[1] : raw).replace(/\r?\n/g, eol);
}

function inside(folder, filename) {
  const rel = path.relative(folder, filename);
  return rel !== '..' && !rel.startsWith('..' + path.sep) && !path.isAbsolute(rel);
}

module.exports = { createClient, parseEdit, inside };
