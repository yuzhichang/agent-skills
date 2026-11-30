'use strict';
const { run, auditScope, readTable, changedHeader, coverage } = require('./common');

run(['coverage'], ['up', 'base', 'target', 'changed', 'mode'], args => {
  let rows;
  if (args.changed) {
    if (args.up || args.base || args.target || args.mode) throw Error('请选择 --changed 或 Git 范围');
    rows = readTable(args.changed, changedHeader).map(r => [r.类型, r.文件]);
  } else {
    rows = auditScope(args).rows;
  }
  const expected = new Map();
  for (const [kind, file] of rows) {
    const validKind = args.mode === 'full' ? kind === '全库' : /^[ACDMRT]$/.test(kind);
    if (!file || expected.has(file) || !validKind) throw Error(`范围清单记录无效 ${file}`);
    expected.set(file, kind);
  }
  const actual = coverage(args.coverage);
  let extra = 0;
  for (const row of actual) {
    if (args.mode === 'full' && !expected.has(row.文件)) throw Error(`TARGET 清单外路径 ${row.文件}`);
    if (row.类型 !== (expected.get(row.文件) ?? '扩散')) throw Error(`${row.文件} 变更类型不符`);
    if (!expected.delete(row.文件)) extra++;
  }
  if (expected.size) throw Error(`缺少 ${expected.size} 条覆盖记录\n${[...expected.keys()].join('\n')}`);
  console.log(`GATE: PASS ${args.mode === 'full' ? '全库' : '变更'}文件 ${rows.length}/${rows.length}，扩散文件 ${extra}`);
});
