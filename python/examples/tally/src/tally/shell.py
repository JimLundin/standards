import sys

from tally.core import report


def main() -> None:
    _ = sys.stdout.write(report(sys.stdin.read()))
