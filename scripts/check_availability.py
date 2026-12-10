"""Advisory network report: never confuse a timeout with a broken link."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import requests

if __package__:
    from .check_links import LINK_FIELDS, validate_config
else:
    from check_links import LINK_FIELDS, validate_config


def configured_urls(config):
    urls = {pool[field] for pool in config for field in (*LINK_FIELDS, 'lane_feed_url') if pool.get(field)}
    urls.update(url for pool in config for url in pool.get('check_urls', []))
    return sorted(urls)


def check(url):
    try:
        with requests.get(url, timeout=(5, 15), stream=True, allow_redirects=True) as response:
            status = 'available' if response.ok else 'http_error'
            return {'url': url, 'result': status, 'http_status': response.status_code, 'final_url': response.url}
    except requests.RequestException as exc:
        return {'url': url, 'result': 'unverified', 'reason': type(exc).__name__}

if __name__ == '__main__':
    config = json.loads(Path('config/pools.json').read_text())
    validate_config(config)
    urls = configured_urls(config)
    with ThreadPoolExecutor(max_workers=4) as executor:
        report = list(executor.map(check, urls))
    Path('link-availability.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    for row in report:
        print(row)
