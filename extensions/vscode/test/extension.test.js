'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
const {createRequire} = require('node:module');
const fs = require('node:fs');

function setup(t, decision = 'Apply edit', taskStates = [], settings = {}) {
  const folder = {name:'test', uri:{scheme:'file', fsPath:__dirname}};
  const registered = new Map();
  const sequence = [];
  const prompts = [];
  const doc = {
    uri:{scheme:'file', fsPath:__filename},
    version:1, getText: sel => sel ? 'hello' : 'hello friend',
    offsetAt: n => n, languageId:'javascript',
  };
  const editor = {
    document:doc, selection:{start:0, end:5},
    async edit(fn) {
      fn({replace: (sel, text) => sequence.push(text)});
      return true;
    },
  };
  const client = {
    async submit(root, prompt, readOnly, options) {
      prompts.push({root, prompt, readOnly, options});
      return 'task-1';
    },
    async cancel() { sequence.push('cancel'); },
    async status() {
      return taskStates.shift() || {status:'done',result:'goodbye', events:['status']};
    },
  };
  const vscode = {
    env:{},
    Uri:{from: uri => uri},
    EndOfLine:{CRLF:2},
    ProgressLocation:{Notification:15},
    languages:{getDiagnostics: () => [{range:{start:{line:0,character:1}},message:'Diagnostic test'}]},
    workspace:{
      isTrusted:true, workspaceFolders:[folder], getWorkspaceFolder: () => folder,
      getConfiguration: () => ({
        get: (name, fallback) => Object.prototype.hasOwnProperty.call(settings, name)
          ? settings[name] : fallback,
      }),
      registerTextDocumentContentProvider: (_,p) => { vscode.provider = p; },
      onDidCloseTextDocument: () => {},
    },
    window:{
      activeTextEditor:editor,
      createOutputChannel: () => ({appendLine(){}, show(){}}),
      showErrorMessage: text => sequence.push(text),
      showInputBox: () => 'question',
      showInformationMessage: () => decision,
      showTextDocument: () => editor,
      withProgress: (_, run) => run({report(){}}, {onCancellationRequested: () => ({dispose(){}})}),
    },
    commands:{
      registerCommand: (name, fn) => registered.set(name,fn),
      executeCommand: (cmd, _, preview) => sequence.push(cmd, vscode.provider.provideTextDocumentContent(preview)),
    },
  };
  const modulePath = require.resolve('../extension.js');
  const mod = {};
  const load = createRequire(modulePath);
  new Function('require','module',fs.readFileSync(modulePath,'utf8'))(
    name => name === 'vscode' ? vscode : load(name), mod);
  mod.exports.activate({subscriptions:[]}, client);
  return {call: name => registered.get('mananbot.' + name)(), sequence, prompts, doc, vscode};
}

test('untrusted workspace cannot submit tasks', async t => {
  const app = setup(t);
  app.vscode.workspace.isTrusted = false;
  await app.call('delegate');
  assert.equal(app.prompts.length,0);
  assert.match(app.sequence[0], /trusted folder/);
});

const windows = {skip:process.platform !== 'win32'};
test('edit previews whole document and applies only after confirmation', windows, async t => {
  for (const decision of ['Apply edit','Discard']) {
    const app = setup(t, decision);
    await app.call('edit');
    assert.equal(app.prompts[0].readOnly,true);
    assert.deepEqual(app.sequence, ['vscode.diff','goodbye friend',...(decision === 'Discard' ? [] : ['goodbye'])]);
  }
});

test('rejects stale diff', windows, async t => {
  const app = setup(t);
  app.vscode.window.showInformationMessage = () => { app.doc.version++; return 'Apply edit'; };
  await app.call('edit');
  assert.match(app.sequence.at(-1), /Source changed/);
});

test('diagnostics and chat run without tools, delegation uses tools', windows, async t => {
  const app = setup(t);
  for (const mode of ['diagnose','ask','ask','delegate']) await app.call(mode);
  assert.deepEqual(app.prompts.map(p => p.readOnly), [true,true,true,false]);
  assert.match(app.prompts[0].prompt, /Diagnostic test/);
  assert.match(app.prompts[2].prompt, /Assistant: goodbye/);
  assert.equal(app.prompts[3].prompt, 'question');
});

test('delegated tasks forward finite resource settings', windows, async t => {
  const app = setup(t, 'Apply edit', [], {
    maxSteps:24, seconds:300, tokenBudget:32000, thinking:'high',
  });
  await app.call('delegate');
  assert.deepEqual(app.prompts[0].options, {
    max_steps:24, seconds:300, token_budget:32000, thinking:1,
  });
});

test('delegated tasks continue polling while waiting for clarification', windows, async t => {
  const app = setup(t, 'Apply edit', [
    {status:'waiting_input', question:'Which language?', events:['Clarification requested']},
    {status:'done', result:'completed', events:['Clarification received']},
  ]);
  await app.call('delegate');
  assert.equal(app.prompts.length, 1);
  assert.ok(!app.sequence.some(value => String(value).includes('Unknown task status')));
});
