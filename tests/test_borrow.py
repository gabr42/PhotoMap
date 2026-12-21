import unittest
from datetime import datetime, timedelta

import helpers  # noqa: F401 - makes the project importable
from browser.borrow import borrow

T0 = datetime(2025, 8, 1, 10, 0, 0)
HERE, THERE = (45.5, 13.5), (46.0, 14.5)


def at(minutes, seconds=0):
    return T0 + timedelta(minutes=minutes, seconds=seconds)


class BorrowTests(unittest.TestCase):
    def test_limit_is_inclusive(self):
        self.assertEqual(borrow([(1, T0, HERE), (2, at(15), None)]), {2: 1})

    def test_beyond_limit(self):
        self.assertEqual(borrow([(1, T0, HERE), (2, at(15, 1), None)]), {})

    def test_nearest_wins_before_and_after(self):
        lenders = [(1, T0, HERE), (2, at(10), THERE)]
        self.assertEqual(borrow(lenders + [(3, at(4), None), (4, at(6), None)]), {3: 1, 4: 2})

    def test_tie_goes_to_the_earlier(self):
        self.assertEqual(borrow([(2, at(10), THERE), (1, T0, HERE), (3, at(5), None)]), {3: 1})

    def test_no_time_neither_lends_nor_borrows(self):
        self.assertEqual(borrow([(1, None, HERE), (2, T0, None)]), {})
        self.assertEqual(borrow([(1, T0, HERE), (2, None, None)]), {})

    def test_borrowed_location_is_not_lent_again(self):
        self.assertEqual(borrow([(1, T0, HERE), (2, at(10), None), (3, at(20), None)]), {2: 1})


if __name__ == "__main__":
    unittest.main()
