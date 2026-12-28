"""Legacy proof-upload smoke test (disabled safely after credential/data-boundary review).

The old script selected private payroll proof PDFs and posted them into a mutable payroll period.
It is intentionally fail-closed and performs no browser, login, or upload work. Replace it only
with a dedicated isolated-company synthetic fixture and explicit deployment authorization.
"""

import argparse
import sys


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    print(
        "Disabled: this legacy smoke test used real private payroll proof files and may replace "
        "persisted attachments. Use a dedicated isolated synthetic fixture and an approved "
        "test-site workflow before enabling it."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
