# 0003: Medallion data lake with lineage on every hop

Date: 2026-12-25

**Decision.** Mock bank systems feed bronze (raw, untouched), silver (cleaned to the data
dictionary) and gold (what agents read). Every copy or transform writes a lineage line with
the SHA-256 fingerprint of its input and output. Gold leaves out borrower contact details.

**Why.** It's the layout banks use on Azure, it keeps the original evidence, and an auditor
can follow any finding back to the exact source file. Lineage in our own log works without
Microsoft Purview, which isn't on the free list.

**Consequence.** Agents read gold through the same tools; only the storage adapter changes
(`local_folder` -> `gold_local` -> `azure_blob`).
