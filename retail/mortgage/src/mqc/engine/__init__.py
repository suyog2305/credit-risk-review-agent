"""QC engine: picks the sample, runs the test catalogue, stores findings, reports defect rates.

The core never changes when the SOP changes. Tests, thresholds, prompts, sample rules,
audit types and loan types are config files in the QC pack (qc_config/). New behaviour is
added as a named plug-in in a registry, never by editing the core.
"""
