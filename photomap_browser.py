"""PhotoMap in the browser. Usage: photomap_browser.py [folder with photos]"""
import sys

from browser.app import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
