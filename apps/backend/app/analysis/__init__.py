"""The analysis of finished crawls: what their pages, links and text show (app.analysis.engine),
stored per crawl (app.analysis.service)."""

# Raised when what the analysis computes changes; older analyses are computed again when a worker
# is idle, and shown as outdated until then.
# 6: click depths no larger than the nearest address whose links are unknown are exact on a partial
# crawl too (app.structure.graph.exact_up_to); depth.exact_up_to says up to which depth. Structured
# data counts microdata and RDFa as well as JSON-LD.
VERSION = "6"
