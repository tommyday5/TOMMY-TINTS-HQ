# Native measured material consumption

From a job timer choose **Add materials** (opens separately), or open its material ledger and choose the quick calculator.

Save each purchase basis once: name, pack price, unit and pack quantity. A complete clearcoat kit must include both clear and hardener in the purchase price and total volume. Record components separately when bought separately. Kit usage is combined clear + hardener before thinner; record thinner separately. Filler uses measured grams, not an invented small-skim weight. Direct mixing-system entry records the known cost of the measured quantity used.

Preview uses the existing `materials_costing.cost_line` Decimal calculation. Confirm measured usage is not already entered; save writes exactly one entry to the existing native material ledger. The immutable calculation basis is retained alongside the entry. Replays cannot duplicate it; job or pack changes require a fresh preview. Product edits do not reprice earlier usage. Normal material corrections and reversals remain on the existing ledger.

The native job costing report and the optional material totals in grouped customer PDFs read that same ledger. It does not change selling prices, bank transactions, supplier payments or stock. Use the existing combined stock workflow instead when consuming tracked stock; do not enter it twice. Missing values remain unknown. No historic chat examples are seeded as verified prices.

The calculator never writes timer sessions. An unchanged running/paused timer remains verified after a non-time job revision; stale ledger forms are disabled until reloaded. Actual timer/session, saved-minute or work-status changes retain the existing stale protection. No automatic reload is added.
