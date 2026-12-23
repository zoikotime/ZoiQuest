"""The analysis of finished crawls: what their pages, links and text show (app.analysis.engine),
stored per crawl (app.analysis.service)."""

# Raised when what the analysis computes changes; older analyses are computed again when a worker
# is idle, and shown as outdated until then.
VERSION = "5"
