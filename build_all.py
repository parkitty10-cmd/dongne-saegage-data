"""Build offline JS chunks: python build_all.py [--raw raw/YYYYMMDD]."""
import argparse
from collections import defaultdict
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from fetch import APIS, FetchError, REGIONS, transform, text_field

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE / "build" / "data"
PAGE = re.compile(r"(general_restaurants|rest_cafes)_(new|closed)_(\d{7})_(\d{4,})\.json")


def folder_date(value):
    if not re.fullmatch(r"\d{8}", value):
        raise FetchError("원본 폴더 날짜와 DONE 시작일은 YYYYMMDD여야 합니다.")
    try:
        return datetime.strptime(value, "%Y%m%d").date()
    except ValueError:
        raise FetchError("원본 날짜가 올바르지 않습니다.") from None


def choose_raw(root, allow_partial=False):
    candidates = [p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d{8}", p.name)
                  and ((p / "DONE").is_file() or allow_partial)]
    if not candidates:
        raise FetchError("DONE이 있는 원본 폴더가 없습니다. 시험 자료만 --allow-partial을 사용하세요.")
    return max(candidates, key=lambda p: p.name)


def read_raw(raw, allow_partial=False):
    end = folder_date(raw.name)
    done = raw / "DONE"
    if done.is_file():
        start = folder_date(done.read_text(encoding="utf-8-sig").strip())
    elif allow_partial:
        start = end - timedelta(days=89)
        print("경고: DONE 없는 시험 자료입니다. 기간은 폴더 날짜까지 90일로 가정합니다.")
    else:
        raise FetchError("DONE이 없어 중단했습니다. 시험 자료만 --allow-partial을 사용하세요.")
    if start > end:
        raise FetchError("DONE 시작일이 원본 폴더 날짜보다 늦습니다.")
    groups = defaultdict(dict)
    for path in sorted(raw.glob("*.json")):
        match = PAGE.fullmatch(path.name)
        if not match:
            raise FetchError("이름을 확인할 수 없는 원본 JSON 파일이 있습니다.")
        api, mode, region, page = match.groups()
        page = int(page)
        if region not in REGIONS or page < 1 or page in groups[api, mode, region]:
            raise FetchError("쪽 번호가 잘못되었거나 중복되었습니다.")
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        if (not isinstance(payload, dict) or type(payload.get("total")) is not int
                or payload["total"] < 0 or not isinstance(payload.get("items"), list)
                or not all(isinstance(row, dict) for row in payload["items"])):
            raise FetchError("원본의 total 또는 items 형식이 올바르지 않습니다.")
        groups[api, mode, region][page] = payload
    records = []
    for api in APIS:
        for mode in ("new", "closed"):
            total, gap, drift, rows = 0, 0, 0, []
            for region in REGIONS:
                pages = groups.get((api, mode, region), {})
                if 1 not in pages:
                    if allow_partial and not pages:
                        print(f"경고: {api}/{mode}/{region} 원본이 없는 시험 자료입니다.")
                        continue
                    raise FetchError(f"{api}/{mode}/{region}: 첫 쪽이 없어 전체 건수를 검증할 수 없습니다.")
                count = pages[1]["total"]
                last = max(1, (count + 99) // 100)
                # 빠진 쪽, 중간 쪽의 빈 행, 초과 행도 모두 지역 total과 비교합니다.
                gap += sum(abs(len(pages.get(n, {}).get("items", [])) -
                               max(0, min(100, count - (n - 1) * 100)))
                           for n in set(range(1, last + 1)) | set(pages))
                drift += max(abs(p["total"] - count) for p in pages.values())
                total += count
                rows.extend(row for p in pages.values() for row in p["items"])
            ids = [text_field(row, "MNG_NO") for row in rows]
            if any(not number for number in ids):
                raise FetchError(f"{api}/{mode}: 고유번호가 없는 자료가 있습니다.")
            discrepancy = max(gap, abs(total - len(set(ids))), len(ids) - len(set(ids)), drift)
            if discrepancy:
                message = (f"{api}/{mode}: 전체 {total}건, 실제 {len(rows)}건, "
                           f"고유 {len(set(ids))}건, 쪽별 오차 {gap}건, 최대 차이 {discrepancy}건")
                if discrepancy > total * 0.005:
                    raise FetchError(message + " (0.5% 초과).")
                print("경고: " + message + " (0.5% 이내 중복/누락).")
            records.extend((api, row) for row in rows)
    if not groups:
        raise FetchError("원본 JSON 파일이 없습니다.")
    print(f"자료 기간: {start} ~ {end}")
    return records, start, end


def compact(value):
    content = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    for char in ("<", ">", "&", "\u2028", "\u2029"):
        content = content.replace(char, "\\u%04x" % ord(char))
    return content


def write_output(staging, data):
    chunks, area_files, names = defaultdict(list), {}, {}
    for area in data["areas"]:
        region = (area["sido"], area["sigungu"])
        name = "area_" + hashlib.sha256(compact(region).encode("utf-8")).hexdigest()[:10]
        if name in names and names[name] != region:
            raise FetchError("시군구 파일 이름이 충돌했습니다.")
        names[name] = region
        area["file"] = name
        area_files[area["id"]] = name
    for shop in data["shops"]:
        chunks[area_files[shop["areaId"]]].append(shop)
    for name, shops in chunks.items():
        (staging / (name + ".js")).write_text(
            'window.SHOP_CHUNKS=window.SHOP_CHUNKS||{};window.SHOP_CHUNKS[' +
            compact(name) + '] =' + compact({"shops": shops}) + ';\n', encoding="utf-8", newline="\n")
    index = {key: data[key] for key in ("sample", "updated", "areas")}
    (staging / "index.js").write_text("window.SHOP_INDEX=" + compact(index) + ";\n", encoding="utf-8", newline="\n")


def build(raw, out, allow_partial=False):
    raw, out = Path(raw).resolve(), Path(out).resolve()
    # 교체/정리 대상이 원본 또는 프로그램 폴더를 포함하지 않게 합니다.
    if (out == raw or out in raw.parents or raw in out.parents
            or out == HERE or out in HERE.parents or (out.exists() and not out.is_dir())):
        raise FetchError("원본·프로그램과 분리된 출력 폴더를 지정해 주세요.")
    records, start, end = read_raw(raw, allow_partial)
    data, excluded = transform(records, start, end)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".shop-build-", dir=out.parent) as temporary_dir:
        work = Path(temporary_dir)
        staging, backup = work / "next", work / "previous"
        staging.mkdir()
        write_output(staging, data)
        had_output = out.exists()
        try:
            if had_output:
                os.replace(out, backup)
            os.replace(staging, out)
        except BaseException:
            if backup.exists():
                # 복구마저 실패하면 백업이 자동 삭제되지 않도록 밖으로 보존합니다.
                try:
                    os.replace(backup, out)
                except BaseException:
                    rescue = out.parent / (out.name + "-rescue-" + work.name)
                    shutil.move(str(backup), str(rescue))
                    raise FetchError("교체 복구 실패. 기존 자료 보존 위치: " + str(rescue)) from None
            raise
    print(f"완료: 동네 {len(data['areas'])}개, 가게 {len(data['shops'])}개. "
          f"제외: 임시 {excluded['temporary']}개, 주소 분리 불가 {excluded['address']}개.")
    return data


class SelfTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="shop-selftest-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.raw = self.root / "20261222"
        self.raw.mkdir()
        (self.raw / "DONE").write_text("20260924", encoding="utf-8")
        self.out = self.root / "data"
        self.out.mkdir()
        (self.out / "old.js").write_text("기존 자료", encoding="utf-8")
        for api in APIS:
            for mode in ("new", "closed"):
                for region in REGIONS:
                    self.page(api, mode, 1, 0, [], region)
        self.row = {"MNG_NO": "1", "BPLC_NM": "시험 가게", "LCPMT_YMD": "20260924",
                    "LOTNO_ADDR": "전남광주통합특별시 장성군 진원면 산동리 1",
                    "DAT_UPDT_PNT": "20261221010203"}
        self.page("general_restaurants", "new", 1, 1, [self.row])

    def page(self, api, mode, n, total, items, region=REGIONS[0]):
        (self.raw / f"{api}_{mode}_{region}_{n:04d}.json").write_text(
            json.dumps({"total": total, "items": items}), encoding="utf-8")

    def preserved(self):
        self.assertEqual((self.out / "old.js").read_text(encoding="utf-8"), "기존 자료")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["20261222", "data"])

    def test_normal(self):
        data = build(self.raw, self.out)
        self.assertEqual(len(data["shops"]), 1)
        area = data["areas"][0]
        self.assertRegex(area["file"], r"^area_[a-f0-9]{10}$")
        self.assertEqual(area["dong"], "진원면")
        self.assertIn("window.SHOP_INDEX=", (self.out / "index.js").read_text(encoding="utf-8"))
        self.assertIn("window.SHOP_CHUNKS[", (self.out / (area["file"] + ".js")).read_text(encoding="utf-8"))
        self.assertFalse((self.out / "old.js").exists())

    def test_missing_page(self):
        self.page("general_restaurants", "new", 1, 101,
                  [{**self.row, "MNG_NO": str(n)} for n in range(100)])
        with self.assertRaises(FetchError):
            build(self.raw, self.out)
        self.preserved()

    def test_missing_region(self):
        (self.raw / f"rest_cafes_new_{REGIONS[-1]}_0001.json").unlink()
        with self.assertRaises(FetchError):
            build(self.raw, self.out)
        self.preserved()

    def test_adds_up_regions(self):
        self.page("general_restaurants", "new", 1, 1, [{**self.row, "MNG_NO": "2"}], REGIONS[1])
        self.assertEqual(len(build(self.raw, self.out)["shops"]), 2)

    def test_regions_and_merge(self):
        rows = [self.row,
                {**self.row, "MNG_NO": "2", "LOTNO_ADDR": "전남광주통합특별시 장성군 삼계면 사창리 1"},
                {**self.row, "MNG_NO": "3", "LOTNO_ADDR": "세종특별자치시 나성동 1"}]
        self.page("general_restaurants", "new", 1, 3, rows)
        self.page("general_restaurants", "closed", 1, 1,
                  [{**self.row, "CLSBIZ_YMD": "20261222", "DAT_UPDT_PNT": "20261222010203"}])
        data = build(self.raw, self.out)
        self.assertEqual(len(data["shops"]), 3)
        self.assertEqual(len(list(self.out.glob("area_*.js"))), 2)
        jangseong = [a for a in data["areas"] if a["sigungu"] == "장성군"]
        self.assertEqual(jangseong[0]["file"], jangseong[1]["file"])
        self.assertEqual(data["updated"], "2026-12-22")
        self.assertEqual(data["shops"][0]["closed"], "2026-12-22")

    def test_no_done_and_partial(self):
        (self.raw / "DONE").unlink()
        with self.assertRaises(FetchError):
            build(self.raw, self.out)
        self.preserved()
        self.assertEqual(len(build(self.raw, self.out, True)["shops"]), 1)

    def test_bad_json(self):
        (self.raw / f"rest_cafes_new_{REGIONS[0]}_0001.json").write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):
            build(self.raw, self.out)
        self.preserved()

    def test_write_failure(self):
        with patch(__name__ + ".write_output", side_effect=OSError("시험")):
            with self.assertRaises(OSError):
                build(self.raw, self.out)
        self.preserved()

    def test_replace_failure(self):
        replace = os.replace
        def fail_install(src, dst):
            if Path(src).name == "next":
                raise OSError("시험")
            return replace(src, dst)
        with patch(__name__ + ".os.replace", side_effect=fail_install):
            with self.assertRaises(OSError):
                build(self.raw, self.out)
        self.preserved()

    def test_tolerance_and_duplicates(self):
        rows = [{**self.row, "MNG_NO": str(n)} for n in range(200)]
        for n in (1, 2):
            self.page("general_restaurants", "new", n, 200, rows[(n-1)*100:n*100])
        self.page("general_restaurants", "new", 2, 200, rows[100:199] + [rows[0]])
        self.assertEqual(len(build(self.raw, self.out)["shops"]), 199)
        self.page("general_restaurants", "new", 2, 200, rows[100:198] + [rows[0], rows[1]])
        with self.assertRaises(FetchError):
            build(self.raw, self.out)

    def test_latest_done(self):
        newer = self.root / "20261223"
        newer.mkdir()
        self.assertEqual(choose_raw(self.root), self.raw)
        self.assertEqual(choose_raw(self.root, True), newer)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        return 0 if unittest.TextTestRunner(verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(SelfTest)).wasSuccessful() else 1
    try:
        raw = args.raw if args.raw is not None else choose_raw(HERE / "raw", args.allow_partial)
        build(raw, args.out, args.allow_partial)
        return 0
    except (Exception, KeyboardInterrupt) as error:
        reason = str(error) if isinstance(error, FetchError) else "원본 읽기 또는 출력 저장에 실패했습니다."
        print("오류: " + reason)
        return 1


if __name__ == "__main__":
    sys.exit(main())
