"""Run the generic core's synthetic regression suite without regional configuration.

Usage: python -B scripts/check.py [--report /path/to/checks.json]
Scientific Python dependencies and system GDAL bindings must already be installed.
No external data, application package, collector or model service is required.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import unittest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, help='Write a JSON result to this explicit path')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    sys.path.insert(0, str(root))
    for key in list(os.environ):
        if key.startswith(('HYMOSIM_', 'METEODOCK_', 'BURGWALDHYDRO_')):
            os.environ.pop(key)
    areas = ('hymosim', 'analysis', 'spec', 'station_management', 'webserver', 'install')
    modules = sorted(str(path.relative_to(root).with_suffix('')).replace('/', '.')
                     for area in areas for path in (root / area).rglob('test_*.py'))
    if not modules:
        parser.error('No core test modules found; run from a source distribution')
    begin = time.monotonic()
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromNames(modules))
    from hymosim import __version__
    report = {'version': __version__, 'python': sys.version.split()[0],
              'context': 'generic; application and adapter environment removed',
              'tests': result.testsRun, 'modules': len(modules),
              'failures': len(result.failures), 'errors': len(result.errors),
              'skipped': len(result.skipped), 'passed': result.wasSuccessful(),
              'seconds': round(time.monotonic() - begin, 2)}
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
