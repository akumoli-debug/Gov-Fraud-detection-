"""Project-level configuration flags."""

from __future__ import annotations

# Relationship/subaward candidates must rank on the exact relationship amount by
# default. Prime totals and entity aggregates are useful context, but they must
# stay separate from the relationship amount at issue.
RELATIONSHIP_AMOUNT_FIELD = "subaward_amount"
