"""Commit only status.json through GitHub's contents API after deployment."""
import base64
from datetime import datetime, timezone
import json
import os
import subprocess


def main():
    repository = os.environ['GITHUB_REPOSITORY']
    endpoint = f'repos/{repository}/contents/status.json'
    # A directory listing distinguishes a missing file from API/auth failures.
    listing = json.loads(subprocess.check_output(['gh', 'api', f'repos/{repository}/contents/']))
    previous = next((item for item in listing if item['name'] == 'status.json'), None)
    status = {
        'updated': os.environ['STATUS_UPDATED'],
        'shopCount': int(os.environ['STATUS_SHOPS']),
        'areaCount': int(os.environ['STATUS_AREAS']),
        'executedAt': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }
    content = (json.dumps(status, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    request = {'message': 'Update published data status', 'content': base64.b64encode(content).decode('ascii')}
    if previous:
        request['sha'] = previous['sha']
    # GitHub supplies the commit identity; no personal identity is configured here.
    subprocess.run(['gh', 'api', '--method', 'PUT', endpoint, '--input', '-', '--silent'],
                   input=json.dumps(request).encode('utf-8'), check=True)


if __name__ == '__main__':
    main()
