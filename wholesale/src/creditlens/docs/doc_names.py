"""Document names, file names, and which documents decide the rating.

The names are the citation `doc` values used throughout the pipeline.
"""

DOC_FILES = {
    "Loan Presentation": "loan_presentation.pdf",
    "Promissory Note": "promissory_note.pdf",
    "Operating Statement (T-12)": "operating_statement_t12.pdf",
    "Rent Roll (summary)": "rent_roll_summary.pdf",
    "Appraisal Excerpt": "appraisal_excerpt.pdf",
    "LTV Calc Form": "ltv_calc_form.pdf",
    "Guarantor Statement": "guarantor_statement.pdf",
    "Title Summary": "title_summary.pdf",
}

# Rating-determinative: a missing or illegible copy blocks the run (architecture node 2).
# Rent roll and title summary are supporting evidence: they log a gap but never block.
RATING_DETERMINATIVE = frozenset({
    "Loan Presentation",
    "Promissory Note",
    "Operating Statement (T-12)",
    "Appraisal Excerpt",
    "LTV Calc Form",
    "Guarantor Statement",
})
