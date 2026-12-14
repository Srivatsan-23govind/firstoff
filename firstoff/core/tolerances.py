"""General tolerances from ISO 2768-1:1989, tables 1 to 3.

Checked on 13 December 2026 against two separate pages that agree:
amesweb.info/fits-tolerances/iso-2768-linear-dimensions-tolerances.aspx
wevolver.com/article/iso-2768-general-tolerances-tables-classes-current-status
"""
import math

GRADES = {"f": "fine", "m": "medium", "c": "coarse", "v": "very coarse"}
COLUMN = {"f": 0, "m": 1, "c": 2, "v": 3}
LINEAR = [(3, (.05, .1, .2, None)), (6, (.05, .1, .3, .5)), (30, (.1, .2, .5, 1.0)), (120, (.15, .3, .8, 1.5)), (400, (.2, .5, 1.2, 2.5)),
          (1000, (.3, .8, 2.0, 4.0)), (2000, (.5, 1.2, 3.0, 6.0)), (4000, (None, 2.0, 4.0, 8.0))]
RADII = [(3, (.2, .2, .4, .4)), (6, (.5, .5, 1.0, 1.0)), (math.inf, (1.0, 1.0, 2.0, 2.0))]
# by length of the shorter side of the angle
ANGLES = [(10, (1, 1, 1.5, 3)), (50, (.5, .5, 1, 2)), (120, (1 / 3, 1 / 3, .5, 1)), (400, (1 / 6, 1 / 6, .25, .5)), (math.inf, (1 / 12, 1 / 12, 1 / 6, 1 / 3))]


def _look(table, size, grade):
    size = round(size, 6)
    if size < .5 and table is not ANGLES:
        return None                                 # the standard says: write the tolerance next to the size
    return next((row[COLUMN[grade]] for top, row in table if size <= top), None)


def linear(size, grade):
    return _look(LINEAR, size, grade)


def radius(size, grade):
    return _look(RADII, size, grade)


def angle(shorter_side, grade):
    return _look(ANGLES, shorter_side, grade)
