'use strict';
const fs = require('node:fs');
const { run, coverage, readTable, ledgerHeader, idPattern } = require('./common');

function compare(ids, actual, label) {
  const missing = [...ids].filter(id => !actual.has(id));
  const unknown = [...actual].filter(id => !ids.has(id));
  if (missing.length || unknown.length) throw Error(`${label} 遗漏 [${missing}]，未知 [${unknown}]`);
}
run(['ledger', 'coverage'], ['report'], args => {
  const ids = new Set();
  for (const row of readTable(args.ledger, ledgerHeader)) {
    if (Object.values(row).some(v => !v.trim())) throw Error(`${row.编号} 台账字段为空`);
    if (!idPattern.test(row.编号) || ids.has(row.编号)) throw Error(`编号无效或重复 ${row.编号}`);
    if (!/^P[0-3]$/.test(row.级别)) throw Error(`无效级别 ${row.级别}`);
    ids.add(row.编号);
  }
  for (let i = 1; i <= ids.size; i++) {
    const id = `RF-${String(i).padStart(3, '0')}`;
    if (!ids.has(id)) throw Error(`编号不连续，缺 ${id}`);
  }
  compare(ids, new Set(coverage(args.coverage).flatMap(row => row.ids)), '覆盖表');
  if (!args.report) {
    console.log(`仅核对两表：${ids.size} 个编号一致。交付检查还需 --report。`);
    return;
  }
  const report = fs.readFileSync(args.report, 'utf8');
  const sections = report.split(/^## 新缺陷[ \t]*\r?$/m);
  if (sections.length !== 2) throw Error('报告应包含一个 ## 新缺陷 章节');
  const current = sections[1].split(/^#{1,2} /m, 1)[0];
  compare(ids, new Set(current.match(/\bRF-\d+\b/g) ?? []), '报告新缺陷章节');
  console.log(`GATE: PASS 本轮 ${ids.size} 个编号在台账、覆盖表和报告新缺陷章节中一致`);
});
