'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
const {createClient, parseEdit, inside} = require('../client');
const fs = require('node:fs/promises');
const http = require('node:http');
const {EventEmitter} = require('node:events');
const {Readable} = require('node:stream');

test('calls the task API using project root and explicit mode', async () => {
  const sent = [];
  const api = createClient(async (...args) => {
    sent.push(args);
    return {id:'a-1', read_only:true};
  });
  const id = await api.submit('folder', 'rewrite', true, {
    max_steps:24, seconds:300, token_budget:32000, thinking:2,
  });
  await api.status(id);
  await api.cancel(id);
  assert.deepEqual(sent, [
    ['/tasks', {
      root:'folder', prompt:'rewrite', read_only:true,
      max_steps:24, seconds:300, token_budget:32000, thinking:2,
    }],
    ['/tasks/a-1'],
    ['/tasks/a-1/cancel', {}],
  ]);
});

test('rejects unsafe IDs and cancels edits if backend mode is incompatible', async () => {
  await assert.rejects(createClient(async () => ({id:'../secret'})).submit('', '', true), /ID/);
  const calls = [];
  await assert.rejects(createClient(async route => {
    calls.push(route);
    return {id:'unsafe'};
  }).submit('', '', true), /read-only/);
  assert.deepEqual(calls, ['/tasks','/tasks/unsafe/cancel']);
});

test('keeps formatting, strips fenced wrapper and refuses empty response', () => {
  assert.equal(parseEdit('\x60\x60\x60js\n  const y = 1;\n\n\x60\x60\x60','\r\n'), '  const y = 1;\r\n');
  assert.equal(parseEdit('  a\nb', '\n'), '  a\nb');
  assert.throws(() => parseEdit('', '\n'));
});

test('directory boundary', () => {
  assert.ok(inside('/a', '/a/sub/nested.txt'));
  assert.ok(!inside('/a', '/a-b/x'));
  assert.ok(!inside('/a', '/a/../secret.txt'));
});

test('uses fixed loopback, local credential and refuses redirects', async t => {
  t.mock.method(fs, 'realpath', async p => p);
  t.mock.method(fs, 'readFile', async p => {
    assert.match(p,/mananbot[\\/]api.token$/);
    return 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n';
  });
  const send = t.mock.method(http, 'request', (opts, cb) => {
    assert.equal(opts.hostname, '127.0.0.1');
    assert.equal(opts.port, 8765);
    assert.equal(opts.headers.Authorization, 'Bearer xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx');
    const req = new EventEmitter();
    req.end = () => cb(Object.assign(Readable.from([]), {statusCode:302}));
    return req;
  });
  await assert.rejects(createClient(undefined, () => 'C:\\Temp').submit('folder', 'question', true), /302/);
  assert.equal(send.mock.callCount(), 1);
});

test('no credential lookup before installation is selected', async () => {
  await assert.rejects(createClient().submit('folder', 'question', true), /Choose Installation/);
});
