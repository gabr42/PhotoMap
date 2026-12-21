"""Locations borrowed from photos taken close in time."""
from bisect import bisect_left
from datetime import timedelta

LIMIT = timedelta(minutes=15)


def borrow(photos):
    """photos of one folder: [(id, taken, real location)]; returns {borrower: lender}."""
    lenders = sorted((taken, id) for id, taken, location in photos if taken and location)
    result = {}
    for id, taken, location in photos:
        if location or not taken:
            continue
        i = bisect_left(lenders, (taken,))
        # the earlier neighbour comes first, so min() prefers it on a tie
        near = [(abs(taken - when), lender) for when, lender in lenders[max(i - 1, 0):i + 1]]
        if near:
            distance, lender = min(near, key=lambda item: item[0])
            if distance <= LIMIT:
                result[id] = lender
    return result
