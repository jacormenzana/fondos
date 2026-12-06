# shared/factsheet_evidence/__init__.py
# -*- coding: utf-8 -*-
"""The generic DB-factsheet evidence framework (FND-0482; contract doc/reglas/NORMAS_FUENTES_EVIDENCIA.md, registry shared/source_policy.py).

One procedure for every attribute the DB monthly factsheet can corroborate or fill, configured per attribute, never a bespoke tier (norm section 3.5, P#11):
  * measures   -- one edition of a breakdown section reduced to its measures (validity, per-bucket weight, shares on the total printed weight) and the
                  stateless edition rule (the last N editions must be valid and agree before a secondary value may be written; fewer = shadow);
  * divergence -- M1 cross-validation: the primary value against the factsheet, beyond the attribute's materiality, as an INFO row (never a write,
                  never Data_Quality_Flag); its current-state DQ tuple, its convergence log line and its audit-finding history row;
  * calibrate  -- read-only distributions of the primary-vs-factsheet difference and the proposed materiality, rendered for the decision record.

Pure modules (standard library and the registry only, R-7): nothing here opens a connection. The readers that hand factsheet data to these functions are
declared per policy (`feeders` / `loaders` in shared/source_policy.py) where they live.
"""
