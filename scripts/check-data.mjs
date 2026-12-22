import { readFile, appendFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
import { checkIndex, checkChunk, contentVersion } from './data-tools.mjs';

export const MIN_SHOPS = 20_000;
export const MIN_AREAS = 2_000;
export const MAX_AGE_DAYS = 7;
const DAY_MS = 86_400_000;

export function checkPublication(index, shopCount, now = new Date()) {
  if (shopCount < MIN_SHOPS) throw new Error(`가게 수 부족: ${shopCount} < ${MIN_SHOPS}`);
  if (index.areas.length < MIN_AREAS) throw new Error(`동네 수 부족: ${index.areas.length} < ${MIN_AREAS}`);
  const updated = Date.parse(index.updated + 'T00:00:00Z');
  if (!Number.isFinite(updated) || new Date(updated).toISOString().slice(0, 10) !== index.updated) {
    throw new Error('updated 날짜 오류');
  }
  const koreanDate = new Date(now.getTime() + 9 * 3_600_000).toISOString().slice(0, 10);
  const age = (Date.parse(koreanDate + 'T00:00:00Z') - updated) / DAY_MS;
  if (age > MAX_AGE_DAYS || age < 0) throw new Error(`updated 자료 날짜 오류: ${age}일`);
  return { updated: index.updated, shopCount, areaCount: index.areas.length };
}

export async function checkData(directory = new URL('../site/data/', import.meta.url), now = new Date()) {
  const index = JSON.parse(await readFile(new URL('index.json', directory), 'utf8'));
  checkIndex(index);
  const chunks = new Map();
  for (const file of [...new Set(index.areas.map(area => area.file))].sort()) {
    const chunk = JSON.parse(await readFile(new URL(`${file}.json`, directory), 'utf8'));
    checkChunk(chunk, file, index);
    if (chunk.version !== index.version) throw new Error(`${file}: 버전 불일치`);
    chunks.set(file, chunk);
  }
  if (index.version !== contentVersion(index, chunks)) throw new Error('데이터 내용 해시 불일치');
  return checkPublication(index, [...chunks.values()].reduce((n, c) => n + c.shops.length, 0), now);
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    const result = await checkData();
    console.log(JSON.stringify(result));
    if (process.env.GITHUB_OUTPUT) {
      await appendFile(process.env.GITHUB_OUTPUT, Object.entries(result).map(([k, v]) => `${k}=${v}\n`).join(''));
    }
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
