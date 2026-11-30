'use strict';
const fs = require('node:fs');
const { run, git, commit, coordinates, readTable, ledgerHeader, idPattern } = require('./common');

function legacyMarkdown(file) {
  const rows = [];
  for (const line of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const field = /^\s*(编号|坐标)\s*[：:]\s*(.*?)\s*$/u.exec(line);
    if (!field) continue;
    if (field[1] === '编号') {
      if (!idPattern.test(field[2])) throw Error(`无法识别编号 ${field[2]}`);
      rows.push({ 编号: field[2], 坐标: '' });
    } else {
      const row = rows.at(-1);
      if (!row || row.坐标) throw Error('坐标需要归属到单条缺陷');
      row.坐标 = field[2];
    }
  }
  if (!rows.length) throw Error('未识别十段式缺陷，零发现请提供仅含表头的 defects.csv');
  return rows;
}

run([], ['up', 'target', 'ledger', 'src', 'file'], args => {
  const repo = args.up || args.src;
  const file = args.ledger || args.file;
  if (!repo || !file || (!args.target && !args.src)) throw Error('需要 --up --target --ledger，或 --src 目标工作区 --file 文件');
  const target = commit(repo, args.target || 'HEAD');
  const lengths = new Map();
  const rows = args.file && /\.md$/i.test(file) ? legacyMarkdown(file) : readTable(file, ledgerHeader);
  let count = 0;
  for (const row of rows) {
    for (const { path, last } of coordinates(row.坐标)) {
      if (!lengths.has(path)) {
        const entry = git(repo, 'ls-tree', '-z', '--full-tree', target, '--', path);
        const match = /^(100644|100755) blob ([a-f0-9]+)\t/.exec(entry.toString());
        if (!match) throw Error(`${row.编号} ${path} 在 TARGET 中不是普通文件`);
        const blob = git(repo, 'cat-file', 'blob', match[2]);
        if (blob.includes(0)) throw Error(`${row.编号} ${path} 是二进制文件`);
        let lines = 0;
        for (const byte of blob) if (byte === 10) lines++;
        if (blob.length && blob[blob.length - 1] !== 10) lines++;
        lengths.set(path, lines);
      }
      if (last > lengths.get(path)) throw Error(`${row.编号} ${path}:${last} 越界，文件共 ${lengths.get(path)} 行`);
      count++;
    }
  }
  console.log(`GATE: PASS ${target}，缺陷 ${rows.length} 条，已验证 ${count} 处坐标`);
});
