'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const http = require('node:http');
const {createClient} = require('../client');

test('submit, status and cancel over local HTTP with a disposable token', async t => {
  t.mock.method(fs, 'realpath', async p => p);
  t.mock.method(fs, 'readFile', async () => 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx');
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
  const api = createClient(undefined, () => 'C:\\Temp');
  const id = await api.submit('repo', 'question', true);
  assert.equal((await api.status(id)).result, 'answer');
  await api.cancel(id);
  assert.deepEqual(calls, [
    ['POST','/tasks','Bearer xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx',{root:'repo',prompt:'question',read_only:true}],
    ['GET','/tasks/x','Bearer xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx',''],
    ['POST','/tasks/x/cancel','Bearer xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx',{}],
  ]);
});
