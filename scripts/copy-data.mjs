import { readFile, readdir, mkdir, writeFile, rm } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { FILE_ID, parseAssignment, checkIndex, checkChunk, contentVersion } from './data-tools.mjs';

const source = new URL('../build/data/', import.meta.url);
const destination = new URL('../site/data/', import.meta.url);
const index = parseAssignment(await readFile(new URL('index.js', source), 'utf8'), 'index');
checkIndex(index);
const files = [...new Set(index.areas.map(area => area.file))].sort();
const chunks = new Map();
// 파일 하나라도 불완전하면 기존 출력물을 건드리기 전에 실패해요.
for (const file of files) {
  const chunk = parseAssignment(await readFile(new URL(`${file}.js`, source), 'utf8'), file);
  checkChunk(chunk, file, index);
  chunks.set(file, chunk);
}
const version = contentVersion(index, chunks);
await mkdir(destination, { recursive: true });
for (const [file, chunk] of chunks) {
  await writeFile(new URL(`${file}.json`, destination), JSON.stringify({ version, shops: chunk.shops }) + '\n');
}
await writeFile(new URL('index.json', destination), JSON.stringify({ updated: index.updated, version, areas: index.areas }) + '\n');
// 출력 디렉터리 안에서 더 이상 쓰이지 않는 시군구 JSON만 정리해요.
for (const name of await readdir(destination)) {
  const stem = name.replace(/\.json$/, '');
  if (name.endsWith('.json') && FILE_ID.test(stem) && !chunks.has(stem)) await rm(new URL(name, destination));
}
console.log(`동네 ${index.areas.length}곳 / 시군구 파일 ${files.length}개 / 가게 ${[...chunks.values()].reduce((n, c) => n + c.shops.length, 0)}곳`);
console.log(`버전: ${version}\n출력: ${fileURLToPath(destination)}`);
