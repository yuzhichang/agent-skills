'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { run, git, auditScope, csv, coordinates, readTable, changedHeader } = require('./common');

// Resolve symlinked ancestors before creating a missing output directory.
function physical(dir) {
  if (fs.existsSync(dir)) return fs.realpathSync(dir);
  return path.join(physical(path.dirname(dir)), path.basename(dir));
}
function contains(root, dir) {
  const rel = path.relative(root, dir);
  return rel === '' || (rel !== '..' && !rel.startsWith(`..${path.sep}`) && !path.isAbsolute(rel));
}

run(['up', 'target', 'work'], ['base', 'mode', 'ledger', 'shard-size'], args => {
  const { up, ledger } = args;
  const size = Number(args['shard-size'] ?? 60);
  if (!Number.isSafeInteger(size) || size < 1) throw Error('--shard-size 需要正整数');
  const work = physical(path.resolve(args.work));
  const roots = [git(up, 'rev-parse', '--path-format=absolute', '--git-common-dir').toString().replace(/\r?\n$/, '')];
  if (git(up, 'rev-parse', '--is-bare-repository').toString().trim() === 'false') {
    roots.push(git(up, 'rev-parse', '--show-toplevel').toString().replace(/\r?\n$/, ''));
  }
  if (roots.some(dir => contains(fs.realpathSync(dir), work))) throw Error('--work 必须在被审仓库之外');
  const { base, target, rows } = auditScope(args);
  const outputs = new Map([[base ? 'changed.csv' : 'files.csv', csv([changedHeader, ...rows])]]);
  const buckets = new Map();
  for (const [kind, file] of rows) {
    const dir = path.posix.dirname(file).split('/').slice(0, 2).join('/');
    if (!buckets.has(dir)) buckets.set(dir, []);
    buckets.get(dir).push(`- [${kind}] ${file}`);
  }
  const shards = [];
  for (const [dir, files] of buckets) {
    // Even a flat repository can keep two scanners busy.
    const limit = !base && buckets.size === 1 ? Math.min(size, Math.ceil(files.length / 2)) : size;
    for (let i = 0; i < files.length; i += limit) {
      shards.push([`## S${shards.length + 1} ${dir}`, ...files.slice(i, i + limit)].join('\n'));
    }
  }
  outputs.set('shards.txt', shards.join('\n\n') + '\n');
  if (ledger) {
    const affected = new Set(rows.flatMap(([, file, old]) => old ? [file, old] : [file]));
    const candidates = [['编号', '级别', '当前状态', '标题', '基线坐标', base ? '本轮受影响文件' : '目标版本命中路径']];
    for (const row of readTable(ledger, ['编号', '级别', '标题', '坐标'], true)) {
      const hits = coordinates(row.坐标).map(c => c.path).filter(p => affected.has(p));
      if (!base || hits.length) candidates.push([row.编号, row.级别, row.状态 ?? '', row.标题, row.坐标, [...new Set(hits)].join('; ')]);
    }
    outputs.set('recheck_candidates.csv', csv(candidates));
  }
  fs.mkdirSync(work, { recursive: true });
  // Status snapshots may already exist. Reserve the manifest names across runs,
  // including the optional historical candidates from a previous run.
  const reserved = new Set(['changed.csv', 'files.csv', 'shards.txt', 'recheck_candidates.csv']);
  const conflict = fs.readdirSync(work).find(name => reserved.has(name));
  if (conflict) throw Error(`--work 已有 ${conflict}，请为本轮选择新目录`);
  const created = [];
  try {
    for (const [name, content] of outputs) {
      const dest = path.join(work, name);
      const fd = fs.openSync(dest, 'wx');
      created.push(dest);
      try { fs.writeFileSync(fd, content); } finally { fs.closeSync(fd); }
    }
  } catch (error) {
    for (const dest of created) fs.unlinkSync(dest);
    throw error;
  }
  if (base) console.log(`BASE ${base}`);
  console.log(`TARGET ${target}\n${base ? '变更' : '全库'}文件 ${rows.length}，分片 ${shards.length}`);
});
