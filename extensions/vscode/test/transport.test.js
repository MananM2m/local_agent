'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const http = require('node:http');
const {createClient} = require('../client');

test('submit, status and cancel over local HTTP with a disposable token', async t => {
  const old = process.env.LOCALAPPDATA;
  process.env.LOCALAPPDATA = 'C:\\Temp';
  t.after(() => {
    if (old === undefined) delete process.env.LOCALAPPDATA;
    else process.env.LOCALAPPDATA = old;
  });
  t.mock.method(fs, 'readFile', async () => 'test-token');
  const calls = [];
  const server = http.createServer(async (req, res) => {
    let data = '';
    for await (const chunk of req) data += chunk;
    calls.push([req.method, req.url, req.headers.authorization, data && JSON.parse(data)]);
    res.end(JSON.stringify({id:'x', read_only:true, events:['done'], status:'done', result:'answer'}));
  });
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve));
  t.after(() => server.close());
  const request = http.request;
  t.mock.method(http, 'request', (opts, callback) => {
    assert.equal(opts.hostname, '127.0.0.1');
    assert.equal(opts.port, 8765);
    // Use an ephemeral port so local development servers remain isolated.
    return request({...opts, port:server.address().port}, callback);
  });
  const api = createClient();
  const id = await api.submit('repo', 'question', true);
  assert.equal((await api.status(id)).result, 'answer');
  await api.cancel(id);
  assert.deepEqual(calls, [
    ['POST','/tasks','Bearer test-token',{root:'repo',prompt:'question',read_only:true}],
    ['GET','/tasks/x','Bearer test-token',''],
    ['POST','/tasks/x/cancel','Bearer test-token',{}],
  ]);
});
