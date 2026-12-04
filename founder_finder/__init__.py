"""founder_finder: a traceable pipeline that maps a company identifier to a founder or officer.

Stages (see plan.py): intake -> classify -> resolve entity -> discover sources ->
extract candidates -> exclude service providers -> corroborate -> score -> report -> review.
"""

__version__ = "0.5.0"
