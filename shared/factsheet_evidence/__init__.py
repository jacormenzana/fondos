# shared/factsheet_evidence/__init__.py
# -*- coding: utf-8 -*-
"""The generic DB-factsheet evidence framework (FND-0482; contract doc/reglas/NORMAS_FUENTES_EVIDENCIA.md, registry shared/source_policy.py).

One procedure for every attribute the DB monthly factsheet can corroborate or fill, configured per attribute, never a bespoke tier (norm section 3.5, P#11):
  * measures   -- one edition of a breakdown section reduced to its measures (validity, per-bucket weight, shares on the total printed weight) and the
                  stateless edition rule (the last N editions must be valid and agree before a secondary value may be written; fewer = shadow);
  * divergence -- M1 cross-validation: the primary value against the factsheet, beyond the attribute's materiality, as an INFO row (never a write,
                  never Data_Quality_Flag); its current-state DQ tuple and its ingestion-log history line (divergence or convergence);
  * tier       -- the M2 tier template: structural -> evidence (the latest N usable editions agree, else shadow / disagree / unusable) -> retention
                  (a stored factsheet value is never silently reverted) -> threshold rules with hysteresis -> fallthrough; an attribute tier is a
                  TierSpec (Credit_Quality: classify_utils.credit_quality_tier, N = 1);
  * calibrate  -- read-only distributions of the primary-vs-factsheet difference and the proposed materiality, rendered for the decision record;
  * store      -- the one reader of breakdown editions (the latest N per ISIN and section), the only module here that touches the database.

measures, divergence, tier and calibrate are pure (standard library and the registry only, R-7). store and every other reader that hands factsheet data to
them are declared per policy (`feeders` / `loaders` in shared/source_policy.py).
"""
