'use strict';
const { run, commit, changes, readTable, changedHeader, coverage } = require('./common');

run(['coverage'], ['up', 'base', 'target', 'changed'], args => {
  let rows;
  if (args.changed) {
    if (args.up || args.base || args.target) throw Error('请选择 --changed 或 Git 区间');
    rows = readTable(args.changed, changedHeader).map(r => [r.类型, r.文件]);
  } else {
    if (!args.up || !args.base || !args.target) throw Error('需要 --up --base --target 或 --changed');
    rows = changes(args.up, commit(args.up, args.base), commit(args.up, args.target));
  }
  const expected = new Map();
  for (const [kind, file] of rows) {
    if (!file || expected.has(file) || !/^[ACDMRT]$/.test(kind)) throw Error(`变更清单记录无效 ${file}`);
    expected.set(file, kind);
  }
  const actual = coverage(args.coverage);
  let extra = 0;
  for (const row of actual) {
    if (row.类型 !== (expected.get(row.文件) ?? '扩散')) throw Error(`${row.文件} 变更类型不符`);
    if (!expected.delete(row.文件)) extra++;
  }
  if (expected.size) throw Error(`缺少 ${expected.size} 条覆盖记录\n${[...expected.keys()].join('\n')}`);
  console.log(`GATE: PASS 变更文件 ${rows.length}/${rows.length}，扩散文件 ${extra}`);
});
