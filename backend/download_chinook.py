"""Download the upstream SQL and license through an optional HTTPS proxy."""
import argparse
import pathlib
import urllib.request

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--proxy')
    args = parser.parse_args()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({'https': args.proxy}) if args.proxy else urllib.request.ProxyHandler())
    root = 'https://raw.githubusercontent.com/lerocha/chinook-database/master/'
    target = pathlib.Path(__file__).parent / 'data'
    for remote, local in [('ChinookDatabase/DataSources/Chinook_Sqlite.sql', 'Chinook_Sqlite.sql'), ('LICENSE.md', 'Chinook_LICENSE.md')]:
        with opener.open(root + remote, timeout=30) as response:
            data = response.read()
        (target / local).write_bytes(data)
        print(local, len(data))
