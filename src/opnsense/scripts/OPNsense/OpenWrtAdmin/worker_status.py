#!/usr/local/bin/python3
"""Fixed configd status bridge. Never accepts a path or command from argv."""
import json
import sys
from worker_ipc import VERSION, query_status


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        result = {'version': VERSION, 'ok': False, 'error': 'invalid_request'}
    else:
        try:
            result = query_status()
        except Exception:
            result = {'version': VERSION, 'ok': False, 'error': 'unavailable'}
    print(json.dumps(result, separators=(',', ':')))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
