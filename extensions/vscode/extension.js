'use strict';

const vscode = require('vscode');
const {realpath} = require('node:fs/promises');
const path = require('node:path');
const {setTimeout: delay} = require('node:timers/promises');
const {randomUUID} = require('node:crypto');
const {createClient, parseEdit, inside} = require('./client');

const {window, workspace, commands, Uri} = vscode;

function activate(context, client = createClient(undefined, () => context.globalState.get('installation'))) {
  async function chooseInstallation() {
    if (!workspace.isTrusted || vscode.env.remoteName) throw Error('Open a trusted local window.');
    const [folder] = await window.showOpenDialog({
      title: 'Select the local_agent folder containing .mananbot',
      openLabel: 'Choose mananbot installation',
      canSelectFiles: false, canSelectFolders: true, canSelectMany: false,
    }) || [];
    if (!folder) return;
    if (folder.scheme !== 'file' || !/^[A-Za-z]:[\\/]/.test(folder.fsPath)) {
      throw Error('Choose a local Windows installation folder.');
    }
    const installation = await realpath(folder.fsPath);
    if (!/^[A-Za-z]:[\\/]/.test(installation)) throw Error('Network folders are unsupported.');
    const token = path.join(installation, '.mananbot', 'api.token');
    const resolved = await realpath(token).catch(() => {
      throw Error('Enable VS Code API in mananbot, then choose the installation folder.');
    });
    if (path.relative(token, resolved)) throw Error('Token links are unsupported.');
    await context.globalState.update('installation', installation);
    window.showInformationMessage('mananbot installation selected.');
  }
  const log = window.createOutputChannel('mananbot');
  const chats = new Map();
  const previews = new Map();
  const active = new Set();
  context.subscriptions.push(log, workspace.registerTextDocumentContentProvider('mananbot-diff', {
    provideTextDocumentContent: uri => previews.get(uri.toString()),
  }), workspace.onDidCloseTextDocument(doc => previews.delete(doc.uri.toString())),
  {dispose() { active.clear(); }});

  async function run(folder, root, prompt, readOnly) {
    return window.withProgress({
      location: vscode.ProgressLocation.Notification, cancellable: true,
      title: 'mananbot · ' + folder.name,
    }, async (progress, cancel) => {
      const settings = workspace.getConfiguration('mananbot');
      const integerSetting = (name, fallback) => {
        const value = settings.get(name, fallback);
        if (!Number.isSafeInteger(value)) {
          throw Error('mananbot.' + name + ' must be a whole number.');
        }
        return value;
      };
      const thinking = {auto: 0, high: 1, max: 2}[settings.get('thinking', 'auto')];
      if (thinking === undefined) throw Error('Invalid mananbot.thinking setting.');
      const id = await client.submit(root, prompt, readOnly, {
        max_steps: integerSetting('maxSteps', 10),
        seconds: integerSetting('seconds', 0),
        token_budget: integerSetting('tokenBudget', 80000),
        thinking,
      });
      const label = '[' + folder.name + ' · ' + id.slice(0, 8) + '] ';
      active.add(id);
      log.appendLine(label + 'Submitted');
      const stop = () => {
        if (active.delete(id)) {
          log.appendLine(label + 'Cancellation requested');
          client.cancel(id).catch(() => window.showWarningMessage('Could not confirm cancellation. Check mananbot.'));
        }
      };
      const listener = cancel.onCancellationRequested(stop);
      let previous = [];
      try {
        if (cancel.isCancellationRequested) stop();
        while (active.has(id)) {
          const state = await client.status(id);
          if (!active.has(id)) return;
          const events = Array.isArray(state.events) ? state.events.map(String) : [];
          let overlap = Math.min(previous.length, events.length);
          while (overlap && !previous.slice(-overlap).every((s, i) => s === events[i])) overlap--;
          for (const event of events.slice(overlap)) log.appendLine(label + event);
          previous = events;
          progress.report({message: state.status + ' · ' + (events.at(-1) || 'Check the GUI for approvals').slice(0, 100)});
          if (state.status === 'cancelled') return;
          if (state.status === 'failed') {
            log.appendLine(label + 'Failed\n' + state.result);
            throw Error('Task failed. See the mananbot output channel.');
          }
          if (state.status === 'done') {
            log.appendLine(label + 'Done\n' + state.result);
            return state.result;
          }
          if (!['queued', 'running', 'waiting_input'].includes(state.status)) throw Error('Unknown task status.');
          await delay(1200);
        }
      } finally {
        active.delete(id);
        listener.dispose();
      }
    });
  }

  async function execute(mode) {
    if (!workspace.isTrusted || vscode.env.remoteName) throw Error('Open a trusted folder in a local VS Code window.');
    const editor = window.activeTextEditor;
    const document = editor?.document;
    const uri = document?.uri;
    const folders = workspace.workspaceFolders || [];
    let folder = uri && workspace.getWorkspaceFolder(uri);
    if (!folder && mode === 'delegate') {
      folder = folders.length > 1 ? await window.showWorkspaceFolderPick() : folders[0];
      if (!folder && folders.length > 1) return;
    }
    if (!folder || folder.uri.scheme !== 'file' || !/^[A-Za-z]:[\\/]/.test(folder.uri.fsPath)) {
      throw Error('Choose a file in a local Windows workspace.');
    }
    const root = await realpath(folder.uri.fsPath);
    if (!/^[A-Za-z]:[\\/]/.test(root)) throw Error('Network folders are unsupported.');
    if (mode === 'delegate') {
      const task = await window.showInputBox({
        title: 'Delegate to mananbot · ' + root, prompt: 'Agents can use project tools. Review approvals in the GUI.',
        placeHolder: 'Describe the task',
      });
      if (!task?.trim()) return;
      log.show(true);
      await run(folder, root, task, false);
      return;
    }
    if (uri.scheme !== 'file' || !inside(root, await realpath(uri.fsPath))) throw Error('File outside the project.');
    const selection = editor.selection;
    const version = document.version;
    const source = document.getText(selection);
    const prefix = 'File ' + path.relative(root, uri.fsPath) + ' (' + document.languageId + ')\n';
    if (mode === 'diagnose') {
      const findings = vscode.languages.getDiagnostics(uri).slice(0, 30).map(d =>
        (d.range.start.line + 1) + ':' + (d.range.start.character + 1) + ' ' + d.message.slice(0, 450));
      if (!findings.length) return window.showInformationMessage('No diagnostics in this file.');
      log.show(true);
      await run(folder, root, prefix + 'Explain these diagnostics and suggest fixes.\n' + findings.join('\n'), true);
      return;
    }
    if (source.length > 16000) throw Error('Select up to 16,000 characters.');
    const editing = mode === 'edit';
    if (editing && !source) throw Error('Select code to edit.');
    const question = await window.showInputBox({
      title: (editing ? 'Edit selection' : 'Ask mananbot') + ' · ' + folder.name,
      prompt: 'Includes ' + source.length + ' selected characters.' + (editing ? ' Preview before applying.' : ' Includes recent chat in this folder.'),
    });
    if (!question?.trim()) return;
    const query = prefix + question + (source ? '\nSelected text:\n' + source : '');
    if (!editing) {
      const history = chats.get(root) || [];
      const current = 'User: ' + query + '\n';
      log.show(true);
      log.appendLine('[' + folder.name + '] ' + question);
      const budget = Math.min(8000, 18000 - current.length);
      const prior = budget > 0 ? history.join('').slice(-budget) : '';
      const answer = await run(folder, root, prior + current, true);
      if (answer) chats.set(root, [...history, current + 'Assistant: ' + answer + '\n'].slice(-4));
      return;
    }
    const result = await run(folder, root, 'Return only replacement text for the selection. Keep indentation. No explanation or Markdown fences.\n' + query, true);
    if (result === undefined) return;
    const replacement = parseEdit(result, document.eol === vscode.EndOfLine.CRLF ? '\r\n' : '\n');
    if (source === replacement) return window.showInformationMessage('Selection unchanged.');
    const pending = () => workspace.isTrusted && !document.isClosed && document.version === version;
    if (!pending()) throw Error('Source changed. Request a fresh edit.');
    const preview = Uri.from({scheme: 'mananbot-diff', path: '/' + randomUUID() + '/' + path.basename(uri.fsPath)});
    const original = document.getText();
    previews.set(preview.toString(), original.slice(0, document.offsetAt(selection.start)) +
      replacement + original.slice(document.offsetAt(selection.end)));
    await commands.executeCommand('vscode.diff', uri, preview, 'mananbot · Review ' + path.basename(uri.fsPath), {preview: true});
    const decision = await window.showInformationMessage('Apply the highlighted replacement?', 'Apply edit', 'Discard');
    if (decision !== 'Apply edit') return;
    const target = await window.showTextDocument(document);
    if (!pending() || target.document !== document || !await target.edit(builder => builder.replace(selection, replacement))) {
      throw Error('Source changed or edit rejected. Request a fresh edit.');
    }
  }

  function register(name, fn) {
    context.subscriptions.push(commands.registerCommand('mananbot.' + name, async () => {
      try { await fn(); } catch (err) { window.showErrorMessage('mananbot · ' + err.message); }
    }));
  }
  for (const mode of ['delegate', 'diagnose', 'ask', 'edit']) register(mode, () => execute(mode));
  register('configure', chooseInstallation);
  register('logs', () => log.show());
  register('clear', () => { chats.clear(); log.clear(); });
}

module.exports = {activate};
