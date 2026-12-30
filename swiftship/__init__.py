import sys

# older versions cannot read the carriers' "Z" times and would show a wrong total
if sys.version_info < (3, 11):
    sys.exit("SwiftShip needs Python 3.11 or newer.")
