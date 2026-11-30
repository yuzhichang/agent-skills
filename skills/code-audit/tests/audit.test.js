'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync, spawnSync } = require('node:child_process');
const { before, after, test } = require('node:test');
const { csv, readTable, changedHeader, ledgerHeader } = require('../scripts/common');

const scripts = path.resolve(__dirname, '../scripts');
const coverageHeader = ['文件', '类型', '结论', '缺陷编号', '备注'];
let root, repo, base, target;
const file = p => path.join(root, p);
const repoFile = p => path.join(repo, p);
const write = (name, text) => fs.writeFileSync(file(name), text);
const git = (...args) => execFileSync('git', ['-C', repo, ...args], { encoding: 'utf8' }).trim();
function cli(script, args, success = true) {
  const result = spawnSync(process.execPath, [path.join(scripts, script + '.js'), ...args], { cwd: root, encoding: 'utf8', timeout: 10000 });
  assert.ifError(result.error);
  assert.equal(result.status, success ? 0 : 1, result.stdout + result.stderr);
  return result.stdout + result.stderr;
}
const range = () => ['--up', repo, '--base', base, '--target', target];
const coord = (success = true) => cli('coord-gate', ['--up', repo, '--target', target, '--ledger', 'ledger.csv'], success);
const check = (success = true) => cli('consistency-check', ['--ledger', 'ledger.csv', '--coverage', 'coverage.csv', '--report', 'report.md'], success);
const ledger = (coord, id = 'RF-001') => [id, 'P1', 'title', coord, 'cause', 'when', 'effect', 'fix', 'test', 'reachable'];
const renamed = process.platform === 'win32' ? '子目录/新, 名字.code' : '子目录/新, "名字".code';

before(() => {
  const scratch = path.resolve('.scratch');
  fs.mkdirSync(scratch, { recursive: true });
  root = fs.mkdtempSync(path.join(scratch, 'code-audit-test-'));
  repo = file('repo');
  fs.mkdirSync(repo); git('init', '-q'); git('config', 'user.name', 'Audit fixture');
  git('config', 'user.email', 'audit@example.invalid'); git('config', 'commit.gpgsign', 'false');
  fs.writeFileSync(repoFile('旧 名.code'), 'one\ntwo\nthree');
  fs.writeFileSync(repoFile('gone'), 'old\n');
  fs.mkdirSync(repoFile('src/lib'), { recursive: true });
  fs.writeFileSync(repoFile('src/lib/unchanged'), 'constant\n');
  git('add', '.'); git('commit', '-qm', 'base'); base = git('rev-parse', 'HEAD');
  fs.mkdirSync(repoFile('子目录')); git('mv', '旧 名.code', renamed); git('rm', 'gone');
  fs.writeFileSync(repoFile('Dockerfile'), 'first\nlast\n');
  git('add', '.'); git('commit', '-qm', 'target'); target = git('rev-parse', 'HEAD');
  fs.writeFileSync(repoFile('Dockerfile'), 'dirty\n');
});
after(() => fs.rmSync(root, { recursive: true, force: true }));

test('scope preserves rename pairs, deleted paths and historical candidates', () => {
  fs.mkdirSync(file('out'));
  write('out/status-before.bin', 'snapshot');
  write('prior.csv', csv([ledgerHeader, ledger('旧 名.code:1、:2-3'), ledger('gone:1', 'RF-002')]));
  cli('scope', [...range(), '--ledger', 'prior.csv', '--work', 'out', '--shard-size', '1']);
  const rows = readTable(file('out/changed.csv'), changedHeader);
  assert.deepEqual(rows.find(r => r.类型 === 'R'), { 类型: 'R', 文件: renamed, 旧路径: '旧 名.code' });
  assert.equal(rows.find(r => r.类型 === 'D').文件, 'gone');
  assert.deepEqual(readTable(file('out/recheck_candidates.csv'), ['编号'], true).map(r => r.编号), ['RF-001', 'RF-002']);
  assert.equal(fs.readFileSync(file('out/shards.txt'), 'utf8').match(/^## S/gm).length, rows.length);
  assert.equal(git('status', '--porcelain'), 'M Dockerfile');
  cli('scope', [...range(), '--work', 'out'], false);
  assert.equal(fs.readFileSync(file('out/status-before.bin'), 'utf8'), 'snapshot');
});

test('invalid scope inputs fail before writing into the reviewed repository', () => {
  cli('scope', [...range(), '--work', repoFile('bad-output')], false);
  cli('scope', [...range(), '--work', 'bad-size', '--shard-size', '0'], false);
  cli('scope', [...range(), '--work', 'missing-ledger', '--ledger', 'absent.csv'], false);
  assert.ok(!fs.existsSync(repoFile('bad-output')));
  assert.ok(!fs.existsSync(file('missing-ledger')));
});

test('whole-tree scope partitions every tracked path once and verifies coverage against TARGET', () => {
  const args = ['--up', repoFile('src'), '--target', target, '--mode', 'full'];
  cli('scope', [...args, '--work', 'full']);
  const rows = readTable(file('full/files.csv'), changedHeader);
  assert.deepEqual(rows.map(r => r.文件).sort(), ['Dockerfile', renamed, 'src/lib/unchanged'].sort());
  assert.ok(rows.every(r => r.类型 === '全库' && !r.旧路径));
  const shards = fs.readFileSync(file('full/shards.txt'), 'utf8').trimEnd().split('\n\n');
  assert.deepEqual(shards.map(s => s.split('\n')[0].replace(/^## S\d+ /, '')).sort(), ['.', 'src/lib', '子目录'].sort());
  assert.deepEqual(shards.flatMap(s => s.split('\n').slice(1)).sort(), rows.map(r => `- [全库] ${r.文件}`).sort());
  const covered = rows.map(r => [r.文件, r.类型, '已审·无发现', '', '已核查']);
  const verify = (entries, ok) => {
    write('full-coverage.csv', csv([coverageHeader, ...entries]));
    cli('coverage-gate', [...args, '--coverage', 'full-coverage.csv'], ok);
  };
  verify(covered, true); verify(covered.slice(1), false); verify([...covered, covered[0]], false);
  verify([...covered, ['gone', '扩散', '已审·无发现', '', '记错了提交']], false);
  cli('scope', [...args, '--base', base, '--work', 'ambiguous'], false);
});

test('a flat whole-tree audit creates parallel shards and an empty tree has no assignments', () => {
  const flat = file('flat');
  fs.mkdirSync(flat);
  const cmd = (...args) => execFileSync('git', ['-C', flat, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid', '-c', 'commit.gpgsign=false', ...args]);
  cmd('init', '-q'); cmd('commit', '-qm', 'empty', '--allow-empty');
  const args = ['--up', flat, '--target', 'HEAD', '--mode', 'full'];
  cli('scope', [...args, '--work', 'empty-tree']);
  assert.deepEqual(readTable(file('empty-tree/files.csv'), changedHeader), []);
  assert.equal(fs.readFileSync(file('empty-tree/shards.txt'), 'utf8').trim(), '');
  write('flat/a', 'one'); write('flat/b', 'two'); cmd('add', '.'); cmd('commit', '-qm', 'two files');
  cli('scope', [...args, '--work', 'flat-tree']);
  const shards = fs.readFileSync(file('flat-tree/shards.txt'), 'utf8');
  assert.deepEqual(shards.trimEnd().split('\n\n'), ['## S1 .\n- [全库] a', '## S2 .\n- [全库] b']);
});

test('coverage verifies conclusions, paths, types and renamed or expanded files', () => {
  const rows = [ ['Dockerfile', 'A', '已审·无发现', '', 'build'], [renamed, 'R', '已审·有发现', 'RF-001', 'caller'],
    ['gone', 'D', '已审·存疑', '', 'consumer'], ['extra', '扩散', '已审·无发现', '', 'caller'] ];
  const gate = (r, ok) => {
    write('coverage.csv', csv([coverageHeader, ...r]));
    cli('coverage-gate', [...range(), '--coverage', 'coverage.csv'], ok);
  };
  gate(rows, true); gate(rows.slice(1), false); gate([...rows, rows[0]], false);
  for (const conclusion of ['未审', '随便填', '', '已审·有发现']) gate([[...rows[0].slice(0, 2), conclusion, '', 'build'], ...rows.slice(1)], false);
  gate([[rows[0][0], 'M', ...rows[0].slice(2)], ...rows.slice(1)], false);
});

test('coordinates use the target blob, validate every range and allow zero findings', () => {
  write('ledger.csv', csv([ledgerHeader, ledger(`Dockerfile:2 → ${renamed}:1-3`)])); coord();
  for (const value of ['Dockerfile:1-3', 'Dockerfile:0', 'Dockerfile:2-1', 'unknown:1', 'unparsed', '../other:1', '', 'Dockerfile:1 → broken']) {
    write('ledger.csv', csv([ledgerHeader, ledger(value)])); coord(false);
  }
  write('ledger.csv', csv([ledgerHeader])); coord();
  write('ledger.csv', ''); coord(false);
});

test('legacy Markdown entry point validates full coordinates for every numbered finding', () => {
  const args = ['--src', repo, '--file', 'defects.md'];
  write('defects.md', `编号：RF-001\n坐标：${renamed}:2\n编号：RF-002\n坐标：Dockerfile:2\n`);
  cli('coord-gate', args);
  write('defects.md', '编号：RF-001\n坐标：Dockerfile:99\n'); cli('coord-gate', args, false);
  write('defects.md', '编号：RF-001\n坐标：Dockerfile:1\n编号：RF-002\n'); cli('coord-gate', args, false);
  write('defects.md', '# 无法解析\n'); cli('coord-gate', args, false);
});

test('consistency reconciles current IDs in both directions, separately from history', () => {
  const rows = [coverageHeader, ['Dockerfile', 'A', '已审·有发现', 'RF-001', 'reason']];
  write('coverage.csv', csv(rows)); write('ledger.csv', csv([ledgerHeader, ledger('Dockerfile:2')]));
  write('report.md', '## 新缺陷\n\n- RF-001\n\n## 复检\nRF-943\n'); check();
  write('report.md', '## 新缺陷\n\n## 复检\nRF-001\n'); check(false);
  write('report.md', '## 新缺陷\nRF-001 RF-002\n'); check(false);
  write('report.md', '## 新缺陷\nRF-001\n'); write('coverage.csv', csv([coverageHeader])); check(false);
  write('coverage.csv', csv(rows)); write('ledger.csv', csv([ledgerHeader, ledger('Dockerfile:2', 'RF-002')])); check(false);
  write('ledger.csv', csv([ledgerHeader, ledger('Dockerfile:2', 'RF-01')])); check(false);
  write('ledger.csv', csv([ledgerHeader, ledger('Dockerfile:2'), ledger('Dockerfile:1')])); check(false);
  fs.unlinkSync(file('report.md')); write('ledger.csv', csv([ledgerHeader, ledger('Dockerfile:2')])); check(false);
});

test('empty range and header-only ledgers pass, malformed CSV fails closed', () => {
  write('ledger.csv', csv([ledgerHeader])); write('coverage.csv', '\ufeff' + csv([coverageHeader]));
  write('report.md', '## 新缺陷\r\n无\r\n'); check();
  cli('coverage-gate', ['--up', repo, '--base', base, '--target', base, '--coverage', 'coverage.csv']);
  for (const input of ['bad header\n', csv([coverageHeader]) + 'a,M,"broken\n', csv([coverageHeader]) + 'a,M,b,,note"bad\n', csv([coverageHeader, ['a', 'M', '已审·无发现', '', 'line\rbreak']])]) {
    write('coverage.csv', input); check(false);
  }
});
