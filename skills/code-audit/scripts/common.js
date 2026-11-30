'use strict';
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');
const { parseArgs, TextDecoder } = require('node:util');

const changedHeader = ['类型', '文件', '旧路径'];
const coverageHeader = ['文件', '类型', '结论', '缺陷编号', '备注'];
const ledgerHeader = ['编号', '级别', '标题', '坐标', '根因', '触发条件', '实际影响', '修复方向', '回归建议', '可达性'];
const idPattern = /^RF-(?:00[1-9]|0[1-9]\d|[1-9]\d{2,})$/;

function run(required, optional, action) {
  try {
    const options = Object.fromEntries([...required, ...optional].map(k => [k, { type: 'string' }]));
    const { values } = parseArgs({ options });
    for (const key of required) if (!values[key]) throw Error(`缺少 --${key}`);
    action(values);
  } catch (error) {
    console.error(`FAIL: ${error.message}`);
    process.exitCode = 1;
  }
}

function git(repo, ...args) {
  return execFileSync('git', ['--literal-pathspecs', '-C', repo, ...args], { maxBuffer: 256 * 1024 * 1024 });
}
function commit(repo, ref) {
  return git(repo, 'rev-parse', '--verify', '--end-of-options', `${ref}^{commit}`).toString().trim();
}
function changes(repo, base, target) {
  const raw = git(repo, 'diff', '--no-relative', '--name-status', '-z', '--find-renames', '--ignore-submodules=none', base, target, '--');
  const fields = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(raw).split('\0');
  const result = [];
  for (let i = 0; i < fields.length - 1;) {
    const kind = fields[i++][0];
    const old = kind === 'R' || kind === 'C' ? fields[i++] : '';
    const file = fields[i++];
    if (/[\r\n]/.test(file + old)) throw Error('变更路径含换行，无法生成单行 CSV，请在报告中记录范围限制');
    result.push([kind, file, old]);
  }
  return result;
}

function auditScope({ up, base, target, mode = 'incremental' }) {
  if (!up || !target) throw Error('需要 --up 和 --target');
  const sha = commit(up, target);
  if (mode === 'full') {
    if (base !== undefined) throw Error('整库模式只取 TARGET，请移除 --base');
    const tree = git(up, 'ls-tree', '-r', '-z', '--full-tree', '--name-only', sha);
    const paths = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(tree).split('\0');
    paths.pop(); // ls-tree -z terminates each path, including the last one.
    const rows = paths.map(file => {
      if (/[\r\n]/.test(file)) throw Error('路径含换行，无法生成单行 CSV');
      return ['全库', file, ''];
    });
    return { target: sha, rows };
  }
  if (mode !== 'incremental' || !base) throw Error('请选择 --base BASE 或 --mode full');
  const baseSha = commit(up, base);
  return { base: baseSha, target: sha, rows: changes(up, baseSha, sha) };
}

// The import format allows quoted commas and doubled quotes, one record per line.
function readTable(file, header, historical = false) {
  const text = new TextDecoder('utf-8', { fatal: true }).decode(fs.readFileSync(file));
  const lines = text.replace(/\r?\n$/, '').split(/\r?\n/);
  const rows = lines.map((line, i) => {
    if (line.includes('\r')) throw Error(`${file}:${i + 1} 字段内换行`);
    const fields = [];
    const cell = /(?:"((?:[^"]|"")*)"|([^",]*))(,|$)/y;
    while (true) {
      const match = cell.exec(line);
      if (!match) throw Error(`${file}:${i + 1} CSV 引号或换行错误`);
      fields.push(match[1] === undefined ? match[2] : match[1].replaceAll('""', '"'));
      if (!match[3]) break;
    }
    return fields;
  });
  const names = rows.shift();
  if (new Set(names).size !== names.length || (historical ? header.some(k => !names.includes(k)) :
    names.length !== header.length || names.some((k, i) => k !== header[i]))) throw Error(`${file} 表头应包含 ${header.join(',')}`);
  return rows.map((row, i) => {
    if (row.length !== names.length) throw Error(`${file}:${i + 2} 列数错误`);
    return Object.fromEntries(names.map((k, j) => [k, row[j]]));
  });
}
function csv(rows) {
  return rows.map(row => row.map(s => /[",\r\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s).join(',')).join('\r\n') + '\r\n';
}

function coordinates(value) {
  // A JSON array also represents paths containing the human-readable separators.
  let items;
  if (value.startsWith('["')) items = JSON.parse(value);
  else items = value.split(/\s+→\s+|、|; /u);
  let previous;
  return items.map(item => {
    if (typeof item !== 'string') throw Error('坐标数组的元素应为字符串');
    const m = /^(.*):([1-9]\d*)(?:-([1-9]\d*))?$/u.exec(item);
    if (!m) throw Error(`无法解析坐标 ${item}`);
    const path = m[1] || previous;
    const first = Number(m[2]), last = Number(m[3] ?? m[2]);
    if (!path || path.split('/').some(p => !p || p === '..' || p === '.') || last < first || !Number.isSafeInteger(last)) {
      throw Error(`无效坐标 ${item}`);
    }
    previous = path;
    return { path, last };
  });
}

function coverage(file) {
  const rows = readTable(file, coverageHeader);
  const seen = new Set();
  const conclusions = ['已审·有发现', '已审·无发现', '已审·存疑', '未审'];
  for (const row of rows) {
    const path = row.文件;
    if (!path || seen.has(path)) throw Error(`覆盖表路径为空或重复 ${path}`);
    seen.add(path);
    if (!conclusions.includes(row.结论) || row.结论 === '未审') throw Error(`${path} 结论 ${row.结论 || '空'} 未通过`);
    row.ids = row.缺陷编号 ? row.缺陷编号.split(/\s*[,，、;；]\s*/u) : [];
    if (row.ids.some(id => !idPattern.test(id)) || (row.结论 === '已审·有发现') !== Boolean(row.ids.length)) {
      throw Error(`${path} 结论与缺陷编号不符`);
    }
    if (!row.备注.trim()) throw Error(`${path} 缺少审阅依据`);
  }
  return rows;
}
module.exports = { run, git, commit, changes, auditScope, readTable, csv, coordinates, coverage, changedHeader, ledgerHeader, idPattern };
