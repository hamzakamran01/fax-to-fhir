"""Generator part 2: render referral cases into fax-like documents.

``layouts`` turns a :class:`~faxfhir_evals.ground_truth.ReferralCase` into HTML
(pure Jinja2, runs anywhere). ``pdf`` converts that HTML with WeasyPrint, which
needs Pango and therefore runs in the generator Docker image. ``tiers`` builds
whole tiers and writes ground truth next to every document.
"""
