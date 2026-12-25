"""Download resumable daily pages. Credentials come only from the environment."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
import math
import os
from pathlib import Path
import sys
import threading
import time
import urllib.parse
import urllib.request

from fetch import APIS, FetchError, KST, REGIONS, Secrets

HERE = Path(__file__).resolve().parent
KEEP = 'MNG_NO BPLC_NM BZSTAT_SE_NM LCPMT_YMD CLSBIZ_YMD SALS_STTS_CD LOTNO_ADDR ROAD_NM_ADDR DAT_UPDT_PNT'.split()
PAGE_SIZE = 100
WORKERS = 3
PAGE_RETRY_WAITS = (3, 6, 12, 24)  # seconds between attempts for one page


class Downloader:
    def __init__(self, root, start, secrets):
        self.root, self.start, self.secrets = Path(root), start, secrets
        self.lock = threading.Lock()
        self.budget_root = self.root.parent / (self.root.name + '-budget')
        self.budget_root.mkdir(parents=True, exist_ok=True)

    def reserve(self, api):
        # Persist the daily budget across workflow retries, including failed requests.
        with self.lock:
            path = self.budget_root / 'calls.json'
            counts = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
            if counts.get(api, 0) >= APIS[api][1]:
                raise FetchError('Daily request budget reached.')
            counts[api] = counts.get(api, 0) + 1
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(counts), encoding='utf-8', newline='\n')
            os.replace(temporary, path)

    def fetch_page(self, job):
        # One flaky page must not cancel the others; report success as a bool.
        for wait in (*PAGE_RETRY_WAITS, None):
            try:
                self.get(*job)
                return True
            except FetchError:
                if wait is None:
                    return False
                time.sleep(wait)

    def get(self, api, mode, region, page):
        path = self.root / f'{api}_{mode}_{region}_{page:04d}.json'
        if path.exists():
            return json.loads(path.read_text(encoding='utf-8'))
        query = dict(serviceKey=self.secrets.key, returnType='json', numOfRows=PAGE_SIZE, pageNo=page)
        query['cond[OPN_ATMY_GRP_CD::EQ]'] = region + '_ALL'
        if mode == 'new':
            query['cond[LCPMT_YMD::GTE]'] = self.start
        else:
            query.update({'cond[SALS_STTS_CD::EQ]': '03', 'cond[DAT_UPDT_PNT::GTE]': self.start + '000000'})
        url = f'https://apis.data.go.kr/1741000/{api}_v2/info_v2?' + urllib.parse.urlencode(query)
        self.reserve(api)
        failed = False
        try:
            with urllib.request.urlopen(url, timeout=90) as response:
                payload = json.loads(response.read().decode('utf-8-sig'))['response']
            if str(payload.get('header', {}).get('resultCode', '00')) not in ('00', '0', 'NORMAL_SERVICE'):
                raise ValueError
            body = payload['body']
            total = int(body['totalCount'])
            items = (body.get('items') or {}).get('item') or []
            items = [items] if isinstance(items, dict) else items
            if total < 0 or not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
                raise ValueError
            if not items and (page - 1) * PAGE_SIZE < total:
                raise ValueError
            out = self.secrets.clean({'total': total, 'items': [{k: i.get(k) or '' for k in KEEP} for i in items]})
        except Exception:
            # Raise outside except: even a formatted traceback must not contain the URL
            # from an HTTPError/URLError, its cause, or its context.
            failed = True
        if failed:
            raise FetchError('API request failed; check credentials, quota, and response format.')
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8', newline='\n')
        os.replace(temporary, path)
        return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days', type=int, default=90)
    args = parser.parse_args(argv)
    secrets = Secrets(os.environ.get('DATA_GO_KR_KEY', ''))
    if not secrets.key or any(c.isspace() for c in secrets.key):
        print('ERROR: DATA_GO_KR_KEY is required and must contain one valid key.', file=sys.stderr)
        return 1
    if not 1 <= args.days <= 36500:
        print('ERROR: --days must be between 1 and 36500.', file=sys.stderr)
        return 1
    try:
        today = datetime.now(KST).date()
        start = (today - timedelta(days=args.days - 1)).strftime('%Y%m%d')
        root = HERE / 'raw' / today.strftime('%Y%m%d')
        root.mkdir(parents=True, exist_ok=True)
        # Budget metadata stays outside the page directory read by build_all.py.
        downloader = Downloader(root, start, secrets)
        jobs = []
        with ThreadPoolExecutor(WORKERS) as pool:
            firsts = [(api, mode, region, 1) for api in APIS for mode in ('new', 'closed') for region in REGIONS]
            # Probe one request first so a bad key does not burn the daily budget.
            if not downloader.fetch_page(firsts[0]) or not all(list(pool.map(downloader.fetch_page, firsts))):
                raise FetchError('First page failed.')
            for api, mode, region, _ in firsts:
                total = downloader.get(api, mode, region, 1)['total']
                # An unknown region code returns 0 rows without an error.
                if not total:
                    raise FetchError('Empty region.')
                jobs.extend((api, mode, region, n) for n in range(2, math.ceil(total / PAGE_SIZE) + 1))
                print(f'{api}/{mode}/{region}: {total}', flush=True)
            failed = list(pool.map(downloader.fetch_page, jobs)).count(False)
        if failed:
            raise FetchError(f'{failed} pages failed.')
        (root / 'DONE').write_text(start, encoding='utf-8', newline='\n')
        print('Download complete.', flush=True)
        return 0
    except (Exception, KeyboardInterrupt):
        print('ERROR: Download failed. Completed pages are retained for retry.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
