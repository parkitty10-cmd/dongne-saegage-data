import { createHash } from 'node:crypto';

export const FILE_ID = /^area_[a-f0-9]{10}$/;
export function assertReal(value) {
  if (!value || typeof value !== 'object') return;
  if (value.sample) throw new Error('sample 데이터는 토스판에서 사용할 수 없습니다.');
  for (const child of Object.values(value)) assertReal(child);
}
export function checkIndex(index) {
  assertReal(index);
  if (!index || !/^\d{4}-\d{2}-\d{2}$/.test(index.updated) || !Array.isArray(index.areas) || !index.areas.length) {
    throw new Error('동네 목록 형식이 올바르지 않습니다.');
  }
  const ids = new Set();
  for (const area of index.areas) {
    if (!area || !['id', 'sido', 'sigungu', 'dong', 'file'].every(key => typeof area[key] === 'string') ||
      !FILE_ID.test(area.file) || !area.id || !area.dong || ids.has(area.id)) {
      throw new Error('동네 항목 또는 파일 이름이 올바르지 않습니다.');
    }
    ids.add(area.id);
  }
}
export function checkChunk(chunk, file, index) {
  assertReal(chunk);
  if (!chunk || !Array.isArray(chunk.shops)) throw new Error(`${file}: 가게 목록이 없습니다.`);
  const areaIds = new Set(index.areas.filter(area => area.file === file).map(area => area.id));
  const keys = new Set();
  for (const shop of chunk.shops) {
    if (!shop || !['id', 'areaId', 'name', 'type', 'detail', 'address', 'licensed', 'closed']
      .every(key => typeof shop[key] === 'string') || !areaIds.has(shop.areaId) || !shop.id || !shop.name || keys.has(shop.id)) {
      throw new Error(`${file}: 가게 항목이 올바르지 않습니다.`);
    }
    keys.add(shop.id);
  }
}
// 날짜가 같아도 파일 내용이 바뀌면 버전이 달라져요. 키와 파일 순서를 고정해 재현 가능하게 해요.
export function contentVersion(index, chunks) {
  const hash = createHash('sha256');
  hash.update(JSON.stringify({ updated: index.updated, areas: index.areas }));
  for (const [file, chunk] of [...chunks].sort(([a], [b]) => a.localeCompare(b))) {
    hash.update('\n' + file + '\n' + JSON.stringify({ shops: chunk.shops }));
  }
  return index.updated + '-' + hash.digest('hex');
}

// 정해진 대입문 껍데기만 허용하고, 내용은 JSON.parse로만 해석해요.
export function parseAssignment(source, file) {
  const pattern = file === 'index'
    ? /^\s*window\.SHOP_INDEX\s*=\s*([\s\S]+?)\s*;?\s*$/
    : /^\s*window\.SHOP_CHUNKS\s*=\s*window\.SHOP_CHUNKS\s*\|\|\s*\{\s*\}\s*;\s*window\.SHOP_CHUNKS\["(area_[a-f0-9]{10})"\]\s*=\s*([\s\S]+?)\s*;?\s*$/;
  const match = source.match(pattern);
  if (!match || (file !== 'index' && match[1] !== file)) throw new Error(`${file}: 허용하지 않는 JS 형식입니다.`);
  return JSON.parse(file === 'index' ? match[1] : match[2]);
}
