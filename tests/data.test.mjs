import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, sep } from 'node:path';
import { pathToFileURL } from 'node:url';
import { checkPublication, checkData, MIN_SHOPS, MIN_AREAS } from '../scripts/check-data.mjs';
import { contentVersion } from '../scripts/data-tools.mjs';

const now = new Date('2026-12-22T15:01:00Z'); // Korean date is December 23.
const index = { updated: '2026-12-23', areas: Array.from({ length: MIN_AREAS }, () => ({})) };

test('insufficient shops fail', () => {
  assert.throws(() => checkPublication(index, MIN_SHOPS - 1, now), /가게 수 부족/);
});
test('insufficient areas fail', () => {
  assert.throws(() => checkPublication({ ...index, areas: index.areas.slice(1) }, MIN_SHOPS, now), /동네 수 부족/);
});
test('eight-day-old data fail using Korean calendar date', () => {
  assert.throws(() => checkPublication({ ...index, updated: '2026-12-15' }, MIN_SHOPS, now), /날짜 오류/);
});
test('seven-day boundary and exact minimum counts pass', () => {
  assert.equal(checkPublication({ ...index, updated: '2026-12-16' }, MIN_SHOPS, now).shopCount, MIN_SHOPS);
});
test('invalid and future dates fail', () => {
  for (const updated of ['2026-02-30', '2026-12-24']) {
    assert.throws(() => checkPublication({ ...index, updated }, MIN_SHOPS, now), /날짜 오류/);
  }
});
test('complete valid dataset passes, corrupted content fails', async () => {
  const directory = await mkdtemp(join(tmpdir(), 'shop-check-'));
  try {
    const file = 'area_0123456789';
    const value = { updated: '2026-12-23', areas: Array.from({ length: MIN_AREAS }, (_, n) => ({
      id: `a${n}`, sido: 's', sigungu: 'g', dong: `d${n}`, file,
    })) };
    const chunk = { shops: Array.from({ length: MIN_SHOPS }, (_, n) => ({
      id: `s${n}`, areaId: `a${n % MIN_AREAS}`, name: 'shop', type: 'cafe',
      detail: '', address: '', licensed: '', closed: '',
    })) };
    value.version = contentVersion(value, new Map([[file, chunk]]));
    chunk.version = value.version;
    const save = async () => {
      await writeFile(join(directory, 'index.json'), JSON.stringify(value));
      await writeFile(join(directory, file + '.json'), JSON.stringify(chunk));
    };
    await save();
    const url = pathToFileURL(directory + sep);
    assert.deepEqual(await checkData(url, now), { updated: value.updated, shopCount: MIN_SHOPS, areaCount: MIN_AREAS });
    chunk.shops[0].name = 'changed';
    await save();
    await assert.rejects(checkData(url, now), /해시 불일치/);
    chunk.shops[0].sample = true;
    await save();
    await assert.rejects(checkData(url, now), /sample/);
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});
