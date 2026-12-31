# HQ migration completion ledger — 24 November 2026

This is a conservative checkpoint, not a cutover authorisation. Main at
`ace1fa9e` passed CI (run 45380782396); Railway deployment
`61410fae-137b-41f5-9e58-78d6253a3ac2` reported SUCCESS with the existing
1024 MB /data volume. Native owner-browser acceptance remains unverified.
The workbook remains read-only; no historical canonical import is authorised.

| Domain | Implemented / deployed at checkpoint | Owner-tested | Historical migrated / reconciled | Authority |
|---|---|---|---|---|
| Customer / vehicle | Native creation and edits; staged historical identity proposals | Unverified | No / no | HQ new native records only; Sheets historical |
| Jobs / quotes | Native edits, costs, PDFs, staging, mappings, isolated rehearsal | Unverified | No / no | HQ new native work only; Sheets historical |
| Maintenance / routes | Native workspaces and packages; historical parity open | Unverified | No / no | Per-record; no cutover |
| Materials / products | Native cost and commerce workspaces, deposit review | Unverified | No / no | Per-record; no historical parity |
| Finance / transactions | Native workspace, receivables, inactive payment reviews | Unverified | No / no | Provider / Sheets evidence remains separate |
| Creditor / legal / affordability | Existing workbook and partial native functions; migration open | Unverified | No / no | Existing evidence retained |
| Public booking | Native request and reviewed quote pathways; prior synthetic coverage | Unverified | Not applicable | HQ request records only; no implied booking/payment |
| Recovery | On-volume private snapshot and isolated check deployed; encrypted export deployed (PR #259; 660f82b8; Railway 549c4982-cd2d-40ca-94d5-37cc25f7caf6 SUCCESS) | Unverified | Production snapshot not authorised or verified | No live restore |
| Provider integrations | Existing adapters; no new provider consent or cutover | Unverified | No / no | Providers for verified evidence only |

## Workbook inventory (48 tabs, read-only metadata)

Dependency groups; inventory does not imply verified mappings, exact row counts,
formula parity, or permission to import. Record source headings, cell types,
formula dependencies, identity keys, conflict counts and owner approvals in
separate bounded import manifests before each domain cutover.

- Customers / work (8): Customers; Jobs; Quick Quote Intake; Bookings Sync;
  Quote Breakdown; Quote Follow-ups; Customer Cost Explanation; Price Resolution.
- Cost / stock / staff (5): Cost Library; Product Stock; Job Cost Calibration;
  Employee Job Sheet; Staff Affordability.
- Maintenance / travel (5): Travel & Maintenance; Maintenance Clients;
  Maintenance Visits; Route Rules; Google Maps Setup.
- Finance (12): Cashflow & Debt; Monzo Raw Paste; Category Rules; CSV Import;
  Monzo Live Feed; Cash Engine; Premises Affordability; Creditor Affordability;
  Business Affordability; Director Pay Planner; Smart Pots Planner;
  Customer Debt Recovery.
- Legal / evidence (8): Legal Response Matrix; Creditor Response Generator;
  Asset & Enforcement Register; Creditor Casework; Business Risk Inbox;
  Customer Agreements; Legal Defence Centre; Contract Review Register.
- Operational configuration / QA (10): HQ Dashboard; AI Insights; Settings;
  Sheet1; Developer; QA Test Results; QA Audit Report; Formula Audit;
  Legal Evidence Queue; HQ Integrations Build.

## Recovery controls and export readiness

In HQ Historical Jobs Migration > select an existing staged job > Private
recovery snapshot, explicitly confirm the on-volume copy and choose **Save
private backup and check isolated restore**. No real copy was created by
development. After a verified copy exists, the proposed encrypted export
button takes only a public RSA key and explicitly confirmed owner download.
It does not send anything to a cloud provider. No chargeable resource is created.

On a trusted offline computer, create an encrypted private key (retain its
passphrase separately) and corresponding public key, for example:

```sh
umask 077
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -aes-256-cbc -out recovery-private.pem
openssl pkey -in recovery-private.pem -pubout -out recovery-public.pem
```

Paste ONLY the public PEM in HQ. Independently verify the intended key and
retain the downloaded encrypted file on storage controlled by the owner.
Never place the private key in Railway, GitHub, Sheets, or HQ. The envelope
uses AES-256-GCM with a fresh random key and nonce, and RSA-OAEP/SHA-256.
The header is authenticated. No application secret is used for recovery.
A lost private key cannot be reconstructed.

For isolated verification, on a trusted computer with Python 3.12 and the
repository's dependencies installed, run from a checked-out copy of the repo:

```python
from pathlib import Path
from getpass import getpass
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from hq_recovery_export import decrypt_for_isolated_verification

key = load_pem_private_key(Path("recovery-private.pem").read_bytes(),
                           password=getpass("Private key passphrase: ").encode())
data = decrypt_for_isolated_verification(
    Path("tommy-tints-hq-recovery.tthq").read_bytes(), key)
print("Authenticated SQLite copy passed isolated integrity checks.")
# No write or live restore. If recovery is separately authorised, use a
# new isolated destination and validate record parity before any cutover.
```

This covers only the canonical SQLite file and its contents at snapshot
time; other databases, attachments, Google workbook, provider configuration,
independent key custody and a complete application disaster-recovery drill
remain separate. Do not claim off-volume protection until the owner actually
retains and verifies an independent copy.

## First canonical import approval boundary

No executable import is approved by this checkpoint. Present a bounded
manifest with exact source row/J IDs, intended customer/vehicle/work IDs,
field-by-field before/after values, duplicates/conflicts (zero unresolved),
snapshot identifier and restoration result, totals, reversibility and
post-import reconciliation tests. The first safe slice should affect only
explicitly mapped, independently verified native draft records. Actual
cost aggregates, receipts, completed work, liabilities and payment status
must not be inferred from historical quotes. No row counts or conflict
counts have been established for a real import yet. The owner must approve
that exact manifest separately; recovery approval alone does not authorise
an import. No Sheets write or bidirectional sync.

Next implementation: versioned reversible execution of verified historical
links with immutable source provenance; in parallel native transaction
matching, splits and allocations; public customer acceptance/booking UI
verification without synthetic live bookings or communications.

## 24 November follow-up — bounded canonical price execution

PR #259 deployment SUCCESS was independently checked against main and the
existing 1024 MB /data volume. This change proposes actual execution for one
historical quoted-price field on an existing unpriced owner-native draft only.
It does not create customers/vehicles/jobs, merge records, move actual costs,
record receipts, or change authority for historical Jobs. Existing canonical
customer and vehicle relationships remain intact. Separate owner-document
identity review and consistent vehicle/service assessments, literal unique
registration, fresh read-only source comparisons and a verified recovery
snapshot containing the same draft and staged evidence are required.

In a singleton historical Jobs review, open its mapping editor, save the
eligible price proposal (other proposals must be preserved, not applied),
create the private recovery snapshot, select it and choose **Prepare exact
one-row import approval**. Review actual J reference, source row, HQ IDs,
price before/after, counts and snapshot. Only then explicitly confirm and
choose **Apply this one-row historical price import**. The exact manifest is
persisted and rechecked under the write transaction. **Reverse this imported
price** is a separate approved compensating revision, available only while
the draft is unchanged. History and original J reference are retained.
No production import count is established or authorised by this code change.
Deployment and owner acceptance must be recorded separately.

## 24 November follow-up — native transaction split classifications

PR #260 deployed SUCCESS on Railway at 13:06 UTC, commit 929792f4,
deployment 5debe867-0d0b-4487-8ea1-bceae21969c8, original /data volume
1024 MB. No owner-tested production import or recovery is established.
Native Finance Command Centre now proposes split classification editing for
existing owner-entered transactions, with exact signed pence conservation,
parent revision locking, immutable split history and withdrawal. The split
is a private overlay, not an extra cash event; no provider/Sheets records,
balance or receipt totals change. Owner acceptance and deployment of this
change, provider-backed import, matching, financial reporting parity and
historical reconciliation remain separate and unverified. No domain cutover.

## 24 November follow-up — classification reporting and review

PR #261 merged as 1dd11130 after successful CI run 45410089864 (625 Python,
6 JavaScript tests); Railway deployment 68bfeccf-f531-475e-ae72-8a79e65afc54
reported SUCCESS at 15:03 UTC. The split editor is deployed; owner-browser
acceptance and real reconciliation are not established.

This change adds an owner-only monthly classification view under Finance
Command Centre > Transactions & reconciliation > Monthly classification
totals and split review. It replaces the original category with the current
active split in category subtotals, counts each original amount once, separates
inflows from outflows and preserves unclassified amounts. The same view links
to the existing persistent split editor and withdrawal history. Invalid or
inconsistent split evidence and oversized reports are withheld rather than
presented as partial totals. Native manual entries only; no imported bank
evidence, no verified receipt, no income/profit or balance inference, no
combination with Sheets. No real records changed; provider matching, actual
bank settlement, customer/vehicle imports and historical parity remain open.
This proposal's deployment and owner acceptance remain unverified.

## 24 November follow-up — existing Monzo feed classification proposals

PR #262 merged as a282c99d after successful CI 45421229623 (127 root and
627 integration Python tests; 6 JS tests), Railway deployment
31c9333f-92b6-4fd4-8687-aa615fe87cb7 SUCCESS at 16:03 UTC, original /data
volume configured. Monthly manual classification view deployed; owner
acceptance remains unverified.

The read-only workbook Monzo Live Feed A7:I schema was checked: 4000
populated unique source IDs in the bounded connector read, numeric date/time,
GBP amounts with at most two decimals, three missing raw categories. S:U
contains existing transaction IDs, HQ override and category source; those
legacy overrides are NOT imported or superseded. New private owner review
under Finance Command Centre > Transactions & reconciliation > Monzo
transaction classification review stores only the original ID, source
fingerprint and immutable category revisions. Explicit owner confirmation
and fresh source read precede each save. A changed source or duplicate ID
blocks review. No cash, Sheets cells, verified receipts or canonical
financial records are created or changed. Selecting unclassified withdraws
an earlier proposal without deleting history. Existing manual transactions
and totals remain separate. Imported bank cash, split allocations, settlement,
provider authentication, actual reconciliation, owner acceptance and domain
cutover remain unverified. No real transaction was classified by development.


## 24 November follow-up — preserve existing transaction review evidence

PR #263 merged at ff1b49b9 after successful CI 45432981933 (127 root,
629 integration Python tests and 6 JS tests). Deployment b9681530 was
building at first inspection; owner acceptance remains unverified.

Read-only bounded source inspection found 4,000 distinct feed IDs and
1,152 distinct override IDs, all matched by ID in the observed feed.
The new owner form displays original category, existing Sheets override
and source, and independent HQ proposal. Overrides are joined by exact ID
rather than row position, never automatically mapped. Each new proposal
revision records the legacy evidence digest and category; old revisions
without context remain intact. Changed legacy evidence rejects stale form
submissions, and duplicate override IDs fail closed. No source writes or
canonical financial allocations. This is implemented pending CI, deploy
and owner acceptance; no domain becomes authoritative. Next: native
transaction-to-job/invoice/creditor matching and verified allocation,
bounded customer/vehicle migration and production customer UI acceptance.


## 24 November follow-up — invoice match candidates

PR #264 passed CI 45444339437 (127 root + 630 integration Python tests,
6 JavaScript tests), merged as 8507cc68 and Railway deployment
3f2a5c97-43f6-41df-8d29-5c8d6eeb302a reported SUCCESS at 18:03 UTC.
The concurrent PR #265 timer cockpit was preserved. The original /data
1024 MB volume was observed attached before merge. Owner acceptance and
real migration remain unverified.

Read-only workbook metadata still enumerates the same 48 tabs and the
Monzo Live Feed A7:U7 headings match the original ID and override columns.
No live record was changed. This change adds a private exact-ID worksheet
transaction to issued native invoice candidate editor. The whole positive
source amount can cover part or all of an invoice, subject to remaining
candidate capacity after owner-reported allocations and other active
candidates. No inference of receipt, bank verification or settlement.
Source and legacy evidence, invoice identity and revision, candidate
capacity and source review revision are checked again on save. History
is append-only; withdrawal remains available without Sheets access.
One active candidate per source ID, no duplicate cash events, no change
to receivable balances or actual payments. Existing invoice edit paths
remain unchanged; a candidate is not a financial reservation or an
authoritative balance, and must be revalidated before any future allocation.

Owner workflow: Finance Command Centre > Transactions & reconciliation >
Monzo transaction classification review > positive transaction >
Review invoice match / saved history > enter exact issued HQ invoice
reference > Review exact match candidate > explicit confirmation >
Save private invoice match candidate. Withdraw saved candidate retains
history. No production candidate was created by development.
This change is pending CI, deployment and owner acceptance. Verified bank
allocation, split-source settlement, creditor matching, historical customer
and vehicle imports, full formula parity and authenticated production
customer acceptance remain open. No domain cutover.


## 24 November follow-up — split classification of Monzo worksheet entries

PR #266 passed HQ tests (run 45455468232) and merged as aa9b29cb.
Its invoice candidates are inactive proposals, not verified receipts.
This new change adds two to five signed, exact-penny category lines to the
existing Monzo source-ID classification review. Split and single-category
edits share the same revision stream, so a stale form cannot overwrite a
different kind of classification. Source amount and legacy override hashes
are checked again before save; prior line history remains intact after a
replacement or withdrawal. Open Finance Command Centre > Transactions &
reconciliation > Monzo transaction classification review > Load current Monzo
feed for review > Edit split classification. No cash entries or source writes,
no aggregation into authoritative finance, no invoice allocation or bank
verification. New UI acceptance, deployment, historical reconciliation,
verified payment allocation, and reversible customer/vehicle imports remain
unverified. The existing customer booking pathways are preserved; no live
customer data was changed.


## 24 November follow-up — bounded invoice match amounts

PR #267 merged at e8b71954; GitHub Actions run 45466481601 passed and
Railway deployment 3c78c13a-5676-4fc1-9f31-6434516ba825 reported SUCCESS
at 19:06 UTC with the existing 1024 MB /data volume. Workbook metadata
still enumerates 48 tabs and the Monzo source/override headings match.
The new proposal extends the existing owner invoice review to accept an
explicit positive partial source amount in exact pennies, bounded by
both source amount and invoice candidate capacity. The exact preview
binds that amount and shows the unmatched portion separately. One
active candidate per source remains; withdraw and re-review to correct.
No source cash, receipt allocation, invoice balance or customer status
is changed by a candidate. Multi-invoice splitting and verified provider
allocations remain outstanding, as do owner acceptance and actual
historical import/reconciliation. This change is pending CI and deploy.


## 24 November follow-up — multiple invoice candidates per source

PR #268 merged at 57000609 after successful Actions run 45476711681;
Railway deployment was building on initial inspection. The next proposed
slice extends inactive Monzo matching to multiple invoices, with a global
source ceiling, per-invoice capacity, source-evidence binding, exact
preview revision, and independent withdrawals. Older candidates without
the new source digest remain visible and withdrawable; withdraw and
re-review before adding further candidates. No verified receipt, customer
payment status, cash entry or live historical import is implied.
Implementation and synthetic regression test are pending CI and deployment;
owner acceptance, canonical migration, and verified allocation remain open.


## 24 November follow-up — evidence-linked owner-reported allocations

PR #269 merged at 2eee922f after Actions run 45487206068 passed (127 + 635
Python tests and 9 JavaScript tests). The existing /data volume was confirmed
mounted; deployment initially building. This proposed change introduces an
owner-only two-step review and approval of a saved Monzo candidate against a
separate receipt/statement reference, recording an owner-reported allocation
and immutable source linkage atomically. It reserves already reported source
capacity, prevents exact evidence reuse by a different source or manual entry,
and permits reversal without changing the evidence. A worksheet and an owner
attestation are not independently verified bank/provider evidence. No customer
payment status, actual cash entry, verified outstanding balance, production
import or historical authority changes. Synthetic route tests are pending CI.
Owner browser acceptance and independently verified provider allocation remain
outstanding; no live receipt has been recorded in this development run.


## 24 November follow-up — exact Square card allocation evidence

PR #270 merged as 28243d77 after successful Actions run 45497499580
(127 root + 636 integration Python tests; 9 JS tests). Railway deployment
7c6bf92e-93d6-4570-a56f-e7236d8e2f84 reported SUCCESS on inspection.
No real allocation or historical import was authorised by development.
The original 48 workbook tab names were rechecked read-only.

The next proposed vertical slice links an existing owner-reported card
allocation to an authenticated, exact-ID Square payment check. Owner must
separately confirm invoice/customer identity; only a completed GBP payment
with explicitly zero refunds and exactly the allocation amount qualifies.
A second fresh provider lookup and invoice/allocation revision recheck
precede the explicit save. No new cash or allocation is created. Provider
ID uniqueness and immutable observation protect against duplicate recording;
reverse the original allocation to correct without destroying evidence.
A retained observation is historical and does not establish current
refund/chargeback status or bank settlement. The provider ID remains
reserved even after reversal pending a reviewed correction workflow.
Finance > invoice payment allocations > card entry > Check / view exact
Square payment evidence. No provider calls on page load. No customer-facing
paid status, verified balance or cash totals are published. Actual provider
consent, current evidence, production UI acceptance, settlement/refund
reconciliation and canonical historical migration remain open. Synthetic
regression, deployment and owner acceptance of this proposal are pending.


## 25 November — deployed Square evidence and changed-status/refund review

PR #271 merged at 35a358b6 after Actions run 45506909422 passed (127 root
and 638 integration Python tests, 9 JavaScript tests). Railway deployment
42f768b7-4885-4754-8bab-25a558190c3d SUCCESS at 00:04:35 UTC, startup
logs show Gunicorn listening and the original 1024 MB /data volume mounted.
Workbook read-only metadata still lists 48 tabs; the Monzo Live Feed
A7:U7 headings match the prior source and override IDs. No actual
provider call, historical import, payment allocation or Sheets write
was performed by development. Owner browser acceptance is not established.

This proposed slice adds an explicit owner-confirmed **Recheck Square refund /
status** action on an existing exact Square invoice observation. It preserves
the initial evidence and appends changed provider observations with their
allocation and invoice revisions. Unchanged responses do not duplicate
records. Unknown refund amounts are shown as unknown, not zero. Changed
location, conflicting timestamps or concurrent changes fail closed. No
new receipt, automatic refund booking, allocation change, customer status
or verified settlement claim is made. Chargeback and settlement
reconciliation, actual refund allocation, authenticated production UI
acceptance, and canonical historical customer/vehicle import remain open.
Synthetic tests are proposed; new PR CI and deployment remain pending.
No domain cutover or authority change.

Customer workflow: CI explicitly covered service request to HQ review,
owner conversion and customer-visible approval, combined quote appointment
handoff, customer acceptance without booking until owner confirms, product
deposit scope, maintenance pricing isolation and customer privacy.
Direct /book access from the development environment failed DNS resolution;
production browser acceptance remains unverified. Next customer slice:
expose only appropriately authorised canonical status, never internal
provider evidence or owner-reported allocations as verified payments.


## 25 November follow-up — full-refund correction (bounded)

PR #272 passed CI 45515251775 (127 root + 639 integration Python tests,
9 JavaScript tests), merged as 990c8902; Railway deployment
f80b517b-b12d-4645-b9d3-3d14915455e6 reported SUCCESS with original 1024 MB
/data volume still attached. No owner production acceptance is established.
Read-only workbook metadata still enumerates 48 tabs; Monzo A7:U7 headings
were rechecked. Customer request, quote conversion, accepted appointment,
combined basket, maintenance and account isolation synthetic tests passed.

This proposal adds a separately approved local reversal of an existing
owner-reported Square card allocation only when a retained recheck and fresh
exact provider response agree that the entire original GBP amount is refunded.
Finance > Invoice Payment Allocations > card entry > Check / view exact
Square payment evidence > Recheck Square refund / status > Review full refund
allocation correction > Approve full refund allocation reversal. The approval
digest binds invoice/ allocation revisions, original observation and latest
recheck; the reversal event and correction evidence are committed atomically.
The original amount, evidence and invoice face amount remain intact. The
payment reference stays reserved even after reversal; repeated exact approval
is a no-op. Partial/unknown refunds, changed evidence and non-issued invoices
are excluded. No refund is issued, no new cash entry or credit note is made,
and no independently verified bank balance or customer paid status is inferred.
This implementation awaits CI, deployment and owner acceptance. Historical
customer/vehicle migration, creditor reconciliation, formula parity and
off-volume recovery verification remain unverified; no domain authority changes.


## 25 November — cumulative partial Square refund corrections

PR #273 merged as d9a04cc8 after successful CI run 45523174012
(127 root and 640 integration Python tests, 9 JS tests); full-refund
synthetic route test passed. Railway deployment 2c1875f0-481f-4edc-8a6d-9cd82ffffb6c
SUCCESS at inspection. Existing /data volume 1024 MB
was observed attached. Workbook read-only metadata still lists 48 tabs and
Monzo A7:U7 headings match the original schema.

This proposed change allows a local owner-approved reduction of the same
reported card allocation after exact fresh cumulative partial-refund
evidence. Original gross evidence remains immutable; the amount used in
existing reported receivables calculations becomes the remaining amount.
Each incremental correction binds the exact prior amount, revision,
provider recheck and approval manifest; duplicate requests are idempotent.
Subsequent increases in cumulative refund reduce only the additional amount;
an eventual full refund reverses the remaining allocation. Unknown or
decreasing refund observations do not authorise restoration. No credit
note, refund sent, bank settlement, chargeback, verified outstanding
balance or customer-visible payment status is implied. Owner workflow:
Invoice payment allocations > Check/view exact Square payment evidence >
Recheck Square refund/status > Review partial refund allocation correction >
Approve partial refund allocation correction. Original invoice face amount
and other allocations are not changed. Synthetic route regression is
submitted; new CI, deployment and owner acceptance remain pending.

No production allocation, payment, customer, job, booking or Sheets data
was changed by development. No historical domain cutover. Canonical
customer/vehicle import, independent recovery acceptance, creditor matching,
settlement and formula parity remain outstanding. Existing customer request,
quote approval, canonical job handoff and isolation tests passed in PR #273;
direct production /book verification failed DNS resolution, and customer
payment display remains unverified.


## 25 November follow-up — partial refunds deployed; customer invoice publication

PR #274 passed CI 45530216604 (127 root + 641 integration Python tests,
9 JavaScript tests), merged as 3fad0a0d and Railway deployment
164b1310-3dc7-4254-9b2d-48e0218dbb3f reported SUCCESS at 02:58 UTC.
The existing /data 1024 MB volume was observed attached before merge.
Cumulative partial refund corrections are deployed; real owner acceptance,
verified bank settlement and historical parity remain unverified.

This proposed customer-facing slice adds a private owner form at Customers >
select customer > Portal access > Review and publish customer invoice
summaries. Only issued, non-archived invoices tied to approved work and the
same canonical customer are eligible. The owner must confirm exact invoice
and customer before publishing; withdrawal retains immutable history.
Authenticated customers see only the reference, issue/due dates and face
amount. Changes to invoice, work, allocations or retained Square observations
suppress the publication until explicit review. No receipt, paid status,
outstanding balance, internal memo, provider identifiers or bank settlement
is exposed; no external communication or payment action. Synthetic route
coverage is included; deployment and owner-browser acceptance are pending.
No actual publication was made by development.

Workbook metadata still enumerates the same 48 tabs. No historical import,
recovery snapshot or domain cutover authorised. Next: verified settlement
and payment status publication with explicit owner approval, reversible
historical customer/vehicle execution, creditor reconciliation and actual
browser acceptance. Existing customer request and booking paths preserved.


## 25 November — customer invoice publication deployed; optional historical card observations

PR #275 passed Actions run 45536906457 (642 integration Python tests,
9 JavaScript tests), merged as e5941497. Railway deployment
bdfd08cd-a843-42d9-904f-a79c88844bd8 reported SUCCESS at 04:03:44 UTC.
The original 1024 MB /data volume remains configured. Read-only workbook
metadata confirms all 48 tabs; Monzo A7:U7 source/override headings remain
unchanged. Synthetic customer service requests, canonical quote handoff,
appointment acceptance and owner confirmation, maintenance restrictions,
and customer invoice publication/isolation tests passed. Owner acceptance
and direct production browser verification are not established.

This proposed slice adds a separate explicit owner approval under Customers >
Portal access > Review and publish customer invoice summaries > Publish
invoice with card observations. Existing summary-only publications do not
gain payment data automatically. Only original exact completed GBP Square
observations on unchanged active card allocations with explicit zero refunds
and no subsequent changed recheck qualify. The customer sees only the amount
and historical observation timestamp. No current paid/unpaid status, balance,
settlement, provider IDs, internal notes or cash inference. The approval is
revision- and digest-bound, persisted atomically and idempotent. Changed
invoice/work/allocation/provider evidence hides the publication. Publish
invoice summary only removes payment observations; withdraw removes the
entire publication. Synthetic route tests submitted; new CI and deployment
remain unverified.

No actual customer publication, payment, import, recovery snapshot, booking,
or Sheets write was performed. Historical authority remains unchanged;
verified bank settlement/fees, creditor reconciliation, reversible historical
customer/vehicle execution and independent recovery acceptance remain open.


## 25 November — customer card evidence deployed; bounded canonical customer links

PR #276 passed CI 45544744084 (127 root + 643 integration Python tests,
9 JavaScript tests), merged as bf8d1c63. Railway deployment
a98a5a59-b142-4df1-8bb9-cda45ecd9fa0 reported SUCCESS at 05:05:33 UTC.
The original 1024 MB /data volume was observed attached before the merge.
The customer portal can now display separately approved historical Square
observations; current payment status, refunds, settlement and balance are
not inferred. The synthetic customer route test passed, including replay,
privacy, withdrawal to summary-only and stale evidence suppression.
Workbook metadata still enumerates 48 tabs; Customers A4:AF4 and Jobs
A4:CP4 retain 32 and 94 headings respectively. Owner browser acceptance
and actual publication remain unverified.

This proposal implements the first bounded canonical historical customer
provenance write: one existing Customers row to one existing HQ customer.
It neither creates a customer nor edits any customer profile, vehicle, job,
pricing, or workbook. Owner workflow: Historical Customers staging > select
an independently document-reviewed candidate > Review & save three source
fields (name and reviewed tier agree; postcode explicitly not mapped) >
create a private recovery snapshot AFTER the review > Prepare approved
historical link > select snapshot > Prepare exact link review > explicitly
approve manifest > Approve and save historical customer link. The manifest
records exact coordinates, HQ identity, source/native keyed fingerprints,
review/tier revisions, snapshot ID and counts; source and native evidence
are rechecked before transactional save. Active source-row and canonical
customer uniqueness constraints prevent collisions. A candidate is single-use,
even after reversal. No automatic source lookup or future synchronisation is
authorised by this provenance link. The saved record is reversible via the
approved-links history, including without live Sheets access; a linked
proposal cannot be withdrawn until the link is separately reversed.
Synthetic route regression submitted; CI and deployment pending. No actual
production snapshot, link, import or customer publication was created.

Historical customer fields, new customer/vehicle creation, job linking,
financial and legal reconciliation, and owner-tested acceptance remain
outstanding. No domain authority changes. Next bounded migration slice:
verified vehicle/job relationships and canonical historical field import
with a separately approved manifest; continue settlement/fees and creditor
reconciliation in parallel.


## 25 November — canonical customer link deployed; bounded postcode field execution

PR #277 passed CI 45551310011 (127 root + 644 integration Python tests,
9 JavaScript tests), including the exact approval/snapshot/stale-source/reversal
route test, and merged as cf5baff4. Railway deployment
b085cfe2-d7ea-4a28-91b5-3fdafcbd5995 reported SUCCESS at 05:59:42 UTC.
Original 1024 MB /data volume was observed attached before merge. Workbook
metadata still lists 48 tabs and Customers A4:AF4 confirms 32 headings;
Customer, Type, Postcode are the first three. No owner acceptance or
actual historical link was established during development.

Proposed next slice: from approved historical customer links, choose
Review bounded historical postcode import. Requires an existing active
document-reviewed link, unchanged identity/source/tier review, literal
source postcode agreeing in formula and computed reads, never-edited native
postcode (revision zero), and isolated restore verification of a snapshot
containing that exact active link. Exact owner approval writes one native
postcode plus native revision event and import provenance atomically.
No other customer fields are overwritten. No address verification, routing,
tier, customer-visible profile, job, authority or workbook changes.
Reverse postcode import clears only an unchanged imported revision;
later edits fail closed. Active postcode imports block reversal of the
parent identity link. Synthetic route tests submitted; new CI, deployment,
owner acceptance and actual imports remain pending.

Customer app regression evidence from PR #277 includes service submission,
canonical quote conversion, appointment acceptance/confirmation, combined
baskets, invoice publication and account isolation. No new public routes or
production customer data changes in this slice. Authenticated production
browser acceptance remains unverified. Remaining: missing customer creation,
vehicles/jobs, batch import, off-volume restore acceptance, finance settlement
and creditor/affordability parity. No domain authority cutover.


## 25 November — postcode import deployed; missing customer identity batches

PR #278 passed CI 45557495216 (127 root + 645 integration Python tests,
9 JavaScript tests), including the bounded postcode import and guarded
reversal route. Merged as bf5ecd18. Railway deployment
bf4ba855-2712-4027-84f2-a2cf238be8c3 reported SUCCESS at 07:04:36 UTC;
the original 1024 MB /data volume was observed attached before merge.
PR #258 remains merged. Workbook metadata confirmed 48 tabs and
Customers A4:AF4 confirmed the 32 headings. No actual historical import,
snapshot or owner browser acceptance was established in this run.

Proposed next slice: Historical Customers > Create missing historical
customers (reviewed batch). Select one to five source row numbers and a
private recovery snapshot containing the current native customer directory.
Exact manifest identifies source coordinates, fresh formula/computed
fingerprints, proposed canonical IDs, names, counts, and zero detected
collisions. Explicit owner independent identity/alias review is still
required. Apply rechecks source, directory, and snapshot and atomically
creates canonical names only, with blank contacts, no reviewed tier,
and immutable provenance. No pricing, portal accounts, vehicles, jobs,
payments or Sheets changes. A replay cannot duplicate records. Reverse
archives untouched identities only; later edits/dependent records block
the whole reversal. Archive keeps IDs and provenance and prevents reimport
of the same source row; manual resolution is required for changes.
Synthetic owner HTTP route tests submitted; CI, deployment, actual import
and owner acceptance remain pending.

Customer app: PR #278 CI logs confirmed browser service requests and
owner quote conversion, appointment acceptance/confirmation, combined
baskets, maintenance isolation and customer profile restrictions. No
public routes changed in the creation slice. Production owner/customer
browser acceptance remains unverified. Next: import verified vehicle
and J-series work relationships, extend historical field mappings and
batch reconciliation, and finish bank settlement/creditor/affordability
flows. No historical domain is authoritative.


## 25 November — historical customer batch creation deployed; optional native postcodes

PR #279 passed GitHub Actions 45565496328, including 646 integration
Python tests, dependency/syntax checks and the app-update JavaScript check.
It merged as 0398015e and Railway deployment
b9ed4b19-2f5e-4f61-8bf8-561d7da24253 reported SUCCESS at 08:05:20 UTC,
with the existing 1024 MB /data volume attached. Read-only metadata
confirms 48 workbook tabs, Customers 32 and Jobs 94 column headings.
Synthetic customer service submission, owner quote conversion, appointment
offer, customer vehicle addition, maintenance isolation and product order
tests passed. No actual historical import or owner browser acceptance
established.

This proposed slice extends Historical Customer Migration > Create missing
historical customers (reviewed batch) > Also import valid literal postcodes.
The checkbox is optional, default off. An exact one-to-five row manifest
shows names, prospective IDs and each selected postcode or blank, with
counts. Both source readings must agree; malformed/formula-derived postcodes
block the entire selected batch. The postcode is saved in the existing
native revision/event tables in the same transaction as customer creation,
without overwriting any field or granting pricing/portal rights. The
migration audit stores a keyed postcode fingerprint rather than duplicating
raw postcodes. Replay binds the option as well as the batch and approval.
Archive reversal retains original data and history; it rejects any later
postcode edit, dependent record or other native change. Existing names-only
batch history remains supported. Synthetic tests submitted; new CI,
deployment, owner acceptance and actual migration remain unverified.

No actual customer, job, payment, booking, snapshot or workbook change
made. Customer portal behaviour unchanged. Historical vehicle/J-series
job creation and relationship mapping, finance settlement and creditor
reconciliation, off-volume recovery verification, and domain-level
reconciliation/authority approval remain open. No domain cutover.


## 25 November — combined customer/postcode creation deployed; vehicle provenance

PR #280 passed Actions run 45573400209 (648 integration Python tests and
9 JavaScript tests observed in logs), merged as 76e8ec6b. Railway deployment
006df137-9312-4901-ab1d-9dd22bb05eda reported SUCCESS at 09:00:39 UTC.
Original 1024 MB /data volume was observed attached before merge; PR #258
remains merged. Read-only workbook metadata lists 48 tabs and Jobs 94
headings. Among 60 rows with syntactically valid J references, 52 have
nonblank Vehicle/Reg and only one is a modern UK plate-only string;
8 are blank. This is source inventory, not identity verification.

Proposed owner workflow: Historical Customers > Review historical vehicle
relationships. Select one original J reference and Jobs row, a Customers
row with active approved/created provenance, the same canonical customer
and their existing vehicle, and a recovery snapshot containing the current
identity. The exact preview shows source text and native vehicle side by side.
Literal modern plate-only strings must match; mixed descriptions require
independent documentary review. Fresh source and native fingerprints,
snapshot, owner approval, row and reference uniqueness, and replay are checked.
Saved provenance is reversible without Sheets access; active links block
parent approved-customer link reversal. Imported-customer archival remains
conservative where dependent history exists. No new vehicle or work record,
no field overwrite, no customer portal access or pricing change. Synthetic
route regression submitted; CI/deployment and owner acceptance pending.

PR #280 CI confirms combined basket, service submission, quote conversion,
appointment acceptance and owner confirmation, native vehicle isolation and
customer portal isolation. No production owner/customer browser acceptance
or actual historical import established. Next: owner-approved missing
vehicle creation and original J-series work creation from verified
relationships, settlement/fees and creditor reconciliation. No authority
change or workbook write.


## 25 November — historical vehicle relationships deployed; reviewed missing vehicle creation

PR #281 passed Actions 45581582307 (127 root + 649 integration Python
tests, 9 JavaScript tests), merged as 4f0b6f6b. Railway deployment
fc349bca-3035-41c2-9590-6bedc328c6c6 reported SUCCESS at 10:06:06 UTC;
startup logs show volume mount and gunicorn worker boot. Existing 1024 MB
/data volume ID unchanged. PR #258 remains merged. Workbook read-only
metadata still lists 48 tabs; Jobs and Customers retain 94 and 32 headings.
No production record approval, recovery snapshot or migration execution
was performed.

Proposed next slice: Historical vehicle relationships > Create a missing
reviewed historical vehicle. Enter exact source coordinates, existing
approved customer identity, document-reviewed make/model and optional year
and registration, and a recovery snapshot of the current directory.
Exact approval rechecks formula/computed source, parent provenance,
registration collisions, ambiguous same-customer vehicle descriptions,
snapshot, native directory and reviewed fields. A native canonical vehicle
and keyed provenance are saved together. No guessing from mixed free text,
job or payment creation, source edits or new portal entitlements; owner
must explicitly approve possible visibility in an existing linked account.
Replay is idempotent. Explicit rollback removes only the newly created,
unchanged vehicle when no dependent references or history exist, retaining
its separate creation provenance; later edits or dependencies block rollback.
A subsequent J-row relationship uses the same vehicle ID and requires
separate exact approval. Parent provenance cannot be reversed while a
historical creation is active. Synthetic owner-route regression submitted;
CI, deployment, owner acceptance and actual imports remain pending.

PR #281 regression logs confirm combined baskets, canonical quote conversion,
service request to HQ review, customer account isolation, appointment acceptance
and owner confirmation, maintenance hidden pricing and portal vehicle request
to canonical owner creation and reload. No public routes changed. Direct
production HTTP probes for /book and the owner migration route failed DNS
resolution from this environment; authenticated production acceptance unverified.
Next: original J-series native job creation and historical price mapping,
settlement/fees and creditor reconciliation, independent recovery verification.
No domain authority changes.


## 25 November — reviewed vehicle creation deployed; first native historical quote draft

PR #282 passed Actions 45592021335 (650 integration Python tests and 9 JS
tests observed in logs), merged as 13afac54. Railway deployment
19fc8c10-1695-427a-bfe2-5252bb5bb6b0 reports SUCCESS at 10:58:25 UTC.
Existing 1024 MB /data volume was attached before merge. Read-only
workbook inventory confirms 48 tabs and Jobs 94 headings; among 60 J rows,
10 have literal Quoted status, 8 literal numeric prices and 2 missing
prices (source counts, not approved eligible records). Thirty J rows have
additional service descriptions, so automatic category inference is unsafe.

Proposed owner flow: Historical Customers > Historical vehicle relationships >
Create a missing historical quote. Open page before making fresh private
recovery snapshot, select an active reviewed vehicle link and explicitly
review a native service category against all original literal descriptions.
Only Quoted rows with unchanged source/customer/vehicle evidence qualify.
Exact numeric quoted price is copied in pence or left missing; the original
J reference is retained in a permanent provenance record, draft notes and a
standard inactive review candidate. One native quote draft with canonical
customer/vehicle and historical work tier, no entitlements or portal approval,
no booking/payment/invoice/actual cost or Sheets sync link. Duplicate source
history and any existing work for this vehicle block automatic creation.
Atomic approval, keyed evidence, idempotency and guarded archive/withdraw
rollback preserve the original draft and audit; dependencies or edits block
rollback. Reversed drafts cannot be restored via ordinary archive controls.
Synthetic route tests submitted; CI, deployment and owner acceptance pending.

Customer app: PR #282 CI confirms public service request -> canonical owner
approved portal, appointment acceptance/confirmation, product and maintenance
isolation, and vehicle request/create/reload. No new public controls in this
slice. Actual authenticated production browser acceptance remains unverified.
No live record or Sheets changes authorised; paid/booked/completed historical
rows, actual costs, multiple-work duplicate reconciliation, settlement,
creditor/affordability and domain authority remain outstanding.


## 25 November — historical quote creation deployed; repeat vehicle work and recovery capacity

PR #283 passed Actions 45600336380 (651 integration Python tests and 9 JS
tests observed, including the synthetic creation/reversal route and public
booking/account isolation tests). Merged as 086ceb9d. Railway deployment
05595d44-bf75-4393-8e83-650486d6adfa reported SUCCESS at 12:03:24 UTC; the
original 1024 MB /data volume remained attached. PR #258 remains merged.
No production customer record, job, payment, booking or snapshot was created.

Fresh read-only metadata confirms 48 workbook tabs; Jobs has 94 headings
and Customers 32. The bounded Jobs A4:AZ1000 inventory now returns 76
J-shaped rows and 75 distinct case-insensitive references (one duplicated
reference across two Enquiry rows). Source status counts: 27 Paid,
14 Declined, 12 Quoted, 4 Booked, 3 Completed, 8 Enquiry, 8 Awaiting Payment.
Of the 12 Quoted rows, 10 have agreeing numeric literal prices and 2
have missing prices. Counts are inventory, not approved migration eligibility.
Resolve the duplicate through an independent identity review; no source
rewrite or automatic merge is authorised.

Proposed changes allow distinct historical quotes on a vehicle already
containing separately mapped, unchanged historical drafts. Exact approval
lists earlier J references, checks their source and canonical provenance,
and refuses unmapped work, changes, or archive/withdrawal conflicts.
Snapshot parity now binds creation and vehicle-link histories and archive
state. Native owner work search accepts an exact original imported J reference
case-insensitively, and the native editor shows this immutable provenance
independently of mutable notes. No payment or booking status is promoted.

The previous three-snapshot cap was a practical blocker to successive
customer/vehicle/link/work approvals. Proposed recovery controls allow up to
64 private snapshots of at most 16 MiB each, with a 256 MiB aggregate
backup budget and a 128 MiB minimum free-space reserve on the existing
volume (worst-case copy space reserved before each new snapshot).
No automatic deletion, new storage, external transfer, or live restore.
Independent encrypted off-volume recovery and longer-term approved
retention/rotation remain outstanding. Synthetic route tests submitted;
new CI, deployment and owner acceptance pending.

Customer app: CI confirms public service request through canonical
owner approval, portal account isolation and owner booking confirmation.
No public routes changed in this slice. Direct authenticated production
acceptance and actual migration are not established. Next: status-safe
historical completed/booked/paid work migration without implied receipts,
finance settlement and creditor reconciliation. No authority cutover.


## 25 November — repeat-work deployment verified; historical job evidence drafts

PR #284 Actions 45610596230 reports a successful tests job, including
dependency checks, Python syntax, integration/regression and JS checks.
Railway deployment 3c917787-88ad-4394-9369-997af70d5268 reported SUCCESS at
12:07:48 UTC on main e1965516. Environment inventory confirms the original
1024 MB volume 540528d1-3953-4737-9d92-3c861575c5d4 mounted at /data, no
staged changes. Read-only workbook metadata still lists 48 tabs; Jobs
A4:CP4 lists 94 headings. Fresh bounded formula inventory: 76
J-series rows; source status counts {"Paid":27,"Declined":14,"Quoted":12,"Booked":4,"Completed":3,"Enquiry":8,"Awaiting Payment":8}. Source statuses
are not proof of appointments, completion, invoices or receipt.

Proposed owner flow extends Historical Customers > Historical vehicle
relationships > Create missing historical work. Reviewed literal Booked,
Completed, Paid and Awaiting Payment rows can now be created as native
editable job review drafts with immutable source status and original quoted
price in the exact approval/provenance record. They remain draft, with
native price unset, planned deposit zero, no preferred appointment and no
external side effects. The owner editor displays the source status and
price separately; core status/financial promotion is refused pending
independent reconciliation. Quoted row behavior remains unchanged.
Duplicate/source/recovery checks, canonical identities, candidate,
idempotency, and guarded archive reversal are reused. Missing price stays
unknown. Synthetic route coverage added for all four source statuses,
stale evidence, replays, privacy, unchanged financial aggregates and
reversal. CI and new deployment pending; no owner acceptance or live
import performed. The source price is preserved as evidence, not yet a
reconciled native job amount. Actual historical lifecycle promotion,
receipts, actual costs and bank settlement/creditor reconciliation remain
outstanding.

Customer portal routes are unchanged. Existing CI passed; direct owner
and customer browser acceptance and independent off-volume recovery
remain unverified. No authority cutover, production snapshot, live record
change or workbook write in this iteration.


## 25 November — historical job evidence deployed; remaining source statuses

PR #285 passed Actions run 45619121694 (127 root + 653 integration Python
tests, 9 JavaScript tests). Merged as 1c7fefde. Railway deployment
c1c38412-4044-4b57-8168-ff8b603ad940 reported SUCCESS at 14:05:17 UTC;
gunicorn startup and original 1024 MB /data volume
540528d1-3953-4737-9d92-3c861575c5d4 verified. One running replica,
no pending changes or service issues. No owner acceptance or production
historical import executed.

Fresh read-only workbook metadata confirms 48 tabs. Jobs status inventory
still contains 76 J-shaped rows: Paid 27, Declined 14, Quoted 12, Booked 4,
Completed 3, Enquiry 8, Awaiting Payment 8. Among the 22 Declined/Enquiry
rows, four have missing quoted price and three missing vehicle information.
These are source inventory counts, not import eligibility. Previously
identified duplicate J0057 remains a separate review requirement.

Proposed slice extends the same exact owner-approved historical creation
workflow to Enquiry and Declined. Both become native quote review drafts
with null native price, no appointments, payments, customer publication
or active operational status, and separately preserved source status/price.
Core status and financial promotion guards remain in force. All seven
observed source statuses now have draft representation in code, subject
to valid source, identity, vehicle, service, duplicate and snapshot checks.
Synthetic integration scenario expanded to cover both statuses, replay,
owner visibility, unchanged financial aggregates and guarded reversal.
CI and deployment of this slice pending. No actual import or source
mutation, recovery snapshot, customer publication or authority cutover.

PR #285 CI independently confirms customer service browser submission to
owner review, combined quote conversion, appointment acceptance/owner
confirmation, maintenance pricing privacy and customer isolation.
No public routes changed. Authenticated production browser acceptance
not established. Next: independent off-volume recovery and first bounded
owner-approved import, actual historical cost and status reconciliation,
settlement/fee and creditor/affordability editing. Do not equate supported
source statuses with migrated or reconciled records.


## 25 November — all historical statuses deployed; editable creditor cases

PR #286 full CI run 45630385704 completed successfully, including historical
nonquote evidence and customer isolation/quote/booking tests. Merged as
e636cf8c; Railway deployment fd52c746-3a9f-4af0-9494-9eda178c59b4 reports
SUCCESS; original 1024 MB /data volume remains attached. All seven historical
status categories now have draft representation, not actual migration.
Fresh read-only workbook metadata: 48 tabs. Jobs header confirms distinct
Actual Hours, Actual Materials £, Actual Consumables £ and Actual Extra
Costs £; no actual cost reconciliation or payment promotion in this slice.

This proposal introduces an editable native private creditor case register
in Finance Command Centre > Creditor cases & affordability inputs. The
Cashflow & Debt row-4 schema confirms separate Creditor, Balance, Current
Monthly Payment, Proposed / Agreed Monthly Payment, Committed Monthly
Payment, Liability Scope, Include in Affordability?, Account / Reference,
Review Date, Last Confirmed, Evidence / Contact Notes and Next Action.
Native owner-entered fields are intentionally not a historical import or
formula parity claim. Unknown amounts remain null; explicit zero is zero.
Claimed balances and proposed/committed amounts remain separate. Scope,
status, affordability inclusion, evidence reference and notes are editable.
Case ID, exact pence, revisions, durable event snapshots, duplicate guard,
CSRF, owner-only access, replay guard and reversible archive/restore are
implemented. No communication, payment, admission, hold confirmation,
bank balance, commitment totals or affordability capacity inferred.
Synthetic tests added; deployment and owner acceptance pending. Source
data and existing provider links remain untouched. No creditor record
was created in production, no production snapshot or import approved,
and no authority cutover.

Next: verify CI/deploy, map Creditor Casework and Creditor Affordability
fields and formula dependencies, reconcile actual creditor identities and
independent payment evidence before aggregating or deriving capacity.
Continue historical cost reconciliation and bank settlement matching.
Customer portal unchanged; PR #286 CI reverified isolated request-to-HQ,
quote approval and appointment acceptance/confirmation. Authenticated
production browser acceptance remains unverified.


## 25 November — creditor register live; native affordability scenario

PR #287 deployed as f676da54; Railway deployment
a73a7c2a-9434-41da-b0b9-cf2ce96d4a83 reports SUCCESS, original 1024 MB
/data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached, no staged
changes. Owner acceptance and historical creditor migration remain
outstanding. Fresh workbook metadata confirms all 48 tabs.

PR #288 implements a private editable monthly scenario at Finance
Command Centre > Affordability calculator, linked from creditor cases.
Read-only formula inspection reconfirmed Cash Engine E9, H9, E10, H10,
B11, E11, H11 and Creditor Affordability B14:B16. The native engine
models the arithmetic subset on explicit owner-entered monthly inputs,
with exact pence, conservative growth switch, critical director support
guard, reserve rebuild and protected creditor contingency. Full workbook
parity (including rolling transaction classification, date window,
settings, all registered commitments and actual data) is NOT established.
No automatic integration with verified bank totals or existing commitments;
current case comparison reports known partial subtotals and unknowns
separately. Capacity is an illustrative shared pool, not verified advice.

Implemented versioned persistence, owner auth, CSRF, input validation,
idempotent replay, stale revision rejection, no-store, revision history
and responsive server-rendered form. Synthetic integration tests cover
save/reload, edit, history, duplicate operation, conflicts, validation,
case comparison and public portal exclusion; CI/deployment pending for
the full UI revision. No customer-facing route modified. Production
browser acceptance, off-volume recovery and actual historical import
remain outstanding. No live finance, customer, debt, booking, Sheets or
payment records changed; no authority cutover.

Next: verify full UI CI and deployment; actual historical cost parity,
settlement/fee matching and approved bounded import, alongside independent
customer workflow acceptance. Preserve provider connections.


## 25 November — affordability live; single-payment settlement evidence

PR #288 final-head bbc2bdc3 CI run 45660486648 passed (127 root +
661 integration Python tests, 9 JavaScript tests). Merged as d555bfa2;
Railway deployment b0d8bb34-4c83-463f-b114-7b417f9d969a SUCCESS at
18:02:52 UTC. Owner acceptance and full workbook parity remain unverified.
Read-only metadata reconfirmed 48 tabs. Original persistent volume was
attached before merge. Native scenario and creditor register are planning
inputs, not reconciled actuals; no production historical migration approved.

Next proposed slice: owner-only single Square payment settlement review,
linked from the retained Square observation and Finance Command Centre.
Explicit exact source ID, independently documented fee and payout reference,
gross-minus-fee equality in pence, unchanged invoice/allocation revision,
retained completed zero-refund Square observation, fresh Monzo worksheet
read and separate approval. Private append-only proposal and withdrawal
history; stale source and duplicate active proposal checks. No automatic
expense, bank entry, invoice allocation, cash receipt, or verified settlement.
Cross-workflow match conflicts checked when creating, but no financial
reservation is created; revalidation required before any posting.
Batched payouts, refunds and independent bank/provider payout verification
remain outstanding. Synthetic route test added; CI and deployment pending.

Final-head PR #288 logs also confirm customer-to-HQ service review, owner
quote conversion, appointment acceptance and owner confirmation, maintenance
privacy and account isolation. No customer-facing route changed. Owner
production acceptance and historical authority cutover remain unverified.
No live finance, job, customer, booking, payment, Sheets or recovery records
changed by development. Next: test and deploy proposal, independently
verified payout batches and fees, historical actual-cost reconciliation,
and exact owner-approved first migration manifest.


## 25 November — single settlement live; combined payout proposal

PR #289 final-head 2598877679fb40ace370df2ccce852e6ae09a7c0 Actions run
45680511028 reports success. Merged as d59c7727; Railway deployment
798d4798-1d17-4d75-976e-7c27d8637b1b reports SUCCESS at 18:59:32 UTC.
Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4
is attached; no staged changes. Read-only workbook metadata still lists
48 tabs. Owner acceptance and historical cutover remain unverified.

Proposed new owner interface: Finance Command Centre > Settlement and fee
review > Review combined Square payouts. Accept 2–20 distinct existing
Square allocation IDs, one exact Monzo worksheet deposit ID, one documented
total fee and independent statement reference. Each payment retains its
invoice/allocation revisions, original provider observation and latest
recheck ID. Only completed GBP payments with explicit zero refunds qualify;
gross less documented fee must equal the positive deposit in exact pence.
Fresh source read, exact preview, explicit approval, atomic append-only
proposal and whole-batch withdrawal. Reject duplicate members and overlapping
active single/batch proposals. The fee is not arbitrarily apportioned across
jobs. No bank settlement or payout independently verified, no financial
reservation across all other workflows, no fee expense or new receipt
posted. Revalidate before future posting. Synthetic HTTP test added;
full CI, deployment and owner browser acceptance pending. DNA Payments,
refund-bearing batches and independent provider/bank payout checks remain
outstanding. No public route changed; no real record, Sheets cell, booking,
payment or recovery snapshot changed. Next: CI/deploy and historical actual
cost reconciliation, bounded approved migration and customer acceptance.


## 25 November — combined Square proposals deployed; direct bank-match conflict guard

PR #290 final head 8958c09bd7c7f1316c2daad612142781ed548bc4 passed
Actions 45691356004 (127 root + 663 integration Python tests, 9 JavaScript
tests). Merged as d06ec9b5; Railway deployment
1f4f413b-e67c-4a55-9b93-b8ef470b86c1 SUCCESS at 21:03:34 UTC.
Environment inventory confirms original 1024 MB /data volume
540528d1-3953-4737-9d92-3c861575c5d4 attached, no staged configuration.
Fresh read-only workbook metadata confirms 48 tabs; Jobs row 4 has
distinct actual inputs in AG:AJ (hours, materials, consumables, extra costs).

Combined proposals are deployed, not independently verified settlements
or fee expenses. Owner browser acceptance, actual payment reconciliation,
historical imports and authority cutover are unverified. CI confirms
customer service-to-HQ review, owner quotation approval, canonical vehicle
requests, product approval visibility and customer account isolation;
no public route changes.

New proposed slice closes the reverse direction of a source-ID conflict:
direct Monzo invoice match review/save and owner-reported allocation review
reject a bank deposit already covered by an active single or combined
Square proposal. Prior tables may be absent on older databases; latest
withdrawal releases the guard. Owner error links to the settlement
workspaces. Existing checks in the opposite direction remain unchanged.
Synthetic tests cover both proposal types, unrelated source, missing schema,
withdrawal and direct report guard. Not a global reservation across all
finance paths; no receipt or expense posting, no migration or data writes.
CI and deployment of this new slice pending.

Next: DNA payout evidence, historical actual-cost reconciliation, first
bounded approved import and independent off-volume recovery/owner acceptance.


## 25 November — reverse settlement guard deployed; historical actual-cost observations

PR #291 final head f29200aa passed Actions 45700938969 (root and integration
regressions, 9 JavaScript tests). Merged as 0d8be3fa; Railway deployment
c5329d75-4ef4-4d3e-b4f4-04e032263fea SUCCESS at 21:58:09 UTC.
Original 1024 MB /data volume attachment and 48 workbook tabs rechecked.
Jobs AG4:AJ4 confirmed Actual Hours, Actual Materials £, Actual Consumables £
and Actual Extra Costs £.

New slice: active imported historical work has an owner-only actual-cost
observation route linked from historical work history. Fresh literal source
values, exact decimal hours and GBP pennies are previewed, confirmed and
saved against the existing canonical work ID, original J reference, source
fingerprint and work revision. Blank and explicit zero are distinct.
Duplicate/replay protection and append-only withdrawal retain evidence.
No native cost ledger, stock, price, invoice, receipt or profit is changed.
No actual historical observation has been saved; this is code and synthetic
test coverage pending CI/deploy. Compare with native cost ledgers before
separate approved reconciliation; no authority cutover. Owner production
browser acceptance and off-volume recovery remain unverified.

Customer service-to-HQ review, owner quote conversion, vehicle creation
requests, product approval and customer isolation passed prior regression;
no public routes changed in this slice. Next: historical cost mapping into
native ledgers (without invented rates/stock), DNA payouts, customer
acceptance and bounded approved historical import.


## 25 November — historical actual-cost observations merged; native aggregate baseline

PR #292 final head f8f56357 passed Actions 45709295606 (664 integration
tests and 9 JS tests observed). Merged as a4ec4fc2. Original 1024 MB /data
volume and 48 workbook tabs verified; Jobs AG4:AJ4 confirmed again.

New proposed owner flow: Historical work > Review actual costs > Preview
native cost baseline > Approve and save native cost baseline. An immutable
retained observation becomes a separately versioned native aggregate with
explicit approval, exact source and work revision, overlap refusal for any
active detailed time/material/expense entry, replay protection and
append-only withdrawal. Native private costing overview displays current
historical baseline separately, or suppresses amounts if stale. Unknown
and zero remain distinct; known non-labour portion is not complete cost.
No invented material quantities, labour rates, stock, payment, fee,
profit or booking. Existing detailed allocations are not changed or added
to the historical baseline. Source observation withdrawal requires baseline
withdrawal first. CI, production UI acceptance and real data reconciliation
remain pending. No historical domain authority cutover.

Customer request/approval, combined quotes, booking acceptance and
confirmation, product deposit and maintenance account isolation passed
PR #292 integration tests. No public route changed. Next: DNA Payments
evidence, owner-approved bounded import and off-volume recovery, full
financial parity and customer production acceptance.


## 26 November — native historical cost baseline deployed; DNA payout evidence

PR #293 final head fb290e9842ffa3c5dc06232ad83bc8aa066a4e92 passed Actions
45717973273 (127 root + 664 integration Python, 9 JS tests). Merged as
bfa95cc6; Railway deployment 0210c88e-ff15-4d8d-ad02-5d9ec9ac0399
SUCCESS at 00:07:01 UTC, one running replica, no issues. Original 1024 MB
/data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached. Read-only
metadata confirms 48 tabs; Monzo Live Feed A7:I7 exact headings retained.
Historical aggregate baseline implemented and deployed, not owner-tested,
migrated, reconciled or authoritative. No historical costs adopted here.

Proposed DNA Payments workspace: Finance Command Centre > DNA payout
evidence. Exact owner-entered provider payout ID, documented gross and fee,
statement reference and original Monzo transaction ID; exact positive net
pence, fresh worksheet fingerprint, explicit preview/approval, persistent
append-only evidence and withdrawal. Duplicate payout IDs (including case
variants), source conflicts with Square single/batch and direct Monzo
invoice matching blocked under SQLite write transaction. Manual statement
evidence only: no DNA API, no customer payment identification, refunds,
chargebacks, verified settlement, receipt, fee expense or bank balance posting.
No live data or provider writes. CI and deployment of DNA slice pending.

PR #293 CI confirms customer service-to-HQ review, combined quote/appointment
handoff, owner approval and customer isolation, linked vehicle requests,
product withdrawal/approval and maintenance price isolation. No public
route change. Production authenticated UI acceptance remains unverified.
Next: independent off-volume recovery and bounded approved import, provider
payment evidence and fee accounting, financial parity and customer acceptance.


## 26 November — DNA evidence live; offline recovery verification

PR #294 final head 50a28732173e7def2b98c98d2e05a86d5f4a424e
passed Actions run 45726526347 (665 integration tests observed; dependency,
syntax and app update steps successful). Squash merged as 92a63043;
Railway deployment 616459d4-ec05-4dd9-80c4-e5bb41d7022a reports SUCCESS
at 01:07:40 UTC. Original 1024 MB /data volume and 48 workbook tabs
were checked before merge. DNA manual payout proposals now deployed;
independent provider/bank verification, actual fee posting and owner
acceptance remain unverified. No authority cutover.

New slice provides an offline verification command for the existing
encrypted SQLite export. The owner workflow describes how to run it on
a trusted separate computer. Passphrase is entered locally, bounded
regular files only, authenticated decryption and SQLite integrity checks
in memory, no database restore or network connection. Output contains
only hashes, byte count and check result, not records. Synthetic test
checks an exported snapshot after removing the temporary live source,
wrong password, tampering and unchanged snapshot. CI/deployment pending.
A locally printed result is not server-attested proof of off-volume
custody; retain it alongside the encrypted copy. No real snapshot,
download, import or workbook write was performed.

Owner action: Historical Jobs Migration > staged job > Private recovery
snapshot > Save private backup and check isolated restore; export using
owner-held public key and verify independently. Then prepare exact
bounded import manifest and separately approve it; do not apply if
source conflicts or missing fields remain. Production browser acceptance
and exact first import eligibility/counts are still unverified.
Customer service-to-HQ, canonical quote conversion, vehicle requests,
product approval and account isolation passed PR #294 CI. Public routes
unchanged. Next: bounded owner-approved historical import, actual
verified receipt/fee accounting and independent customer UI acceptance.


## 26 November — independent recovery verifier deployed; creditor outflow evidence

PR #295 final head 1dff2907fccb6eb95d3c9d7137bc2ef4c605c11f passed
Actions 45733655132 (127 root + 666 integration Python tests and 9 JS
tests, including authenticated offline recovery and tamper rejection).
Merged as 4030f2de; Railway deployment 0178c0ac-50f7-46cf-a260-9e6a9b2bf85e
reports SUCCESS at 01:59:11 UTC, original 1024 MB /data volume
540528d1-3953-4737-9d92-3c861575c5d4 attached, no pending work.
No real recovery copy, independent key custody or restore drill established.
Owner acceptance remains outstanding.

Fresh read-only Customers A4:C1000 inventory: 14 named rows, 14 distinct
normalized names, no repeated normalized name groups in this source range,
six missing postcodes, no missing type. All 48 tabs and Monzo A7:I7
headings verified. These are not live canonical match or conflict counts.
First bounded approval: select 1–5 independently identity-reviewed rows in
Historical Customer Migration > Create missing historical customers
(reviewed batch); leave postcode option off initially, select a current
verified private snapshot, prepare exact review. Exact preview must
confirm proposed IDs, source rows, names, no unresolved native/alias
collisions, before/after fields and unchanged other data. Reversal archives
only untouched newly created identities; dependency or later edit blocks
reversal. Keep an independently verified encrypted copy off-volume.
No production import is authorised by this inventory or development.
Exact eligible row IDs and counts depend on authenticated production
directory review; do not invent eligibility or request blanket approval.

New proposed owner workspace: Creditor cases > select case > Review Monzo
outflows and saved creditor payment proposals, or Monzo classification
review > negative source > Review creditor outflow / saved history.
Require existing current whole-transaction creditor payment classification,
non-archived native case, independent evidence reference and exact owner
approval. Source and legacy evidence, classification/case revisions and
history are bound to the preview. Durable append-only proposal and
withdrawal, replay protection, source conflicts across invoice and
settlement routes, and owner auth/CSRF/no-store. No balance reduction,
payment, bank verification, cash event, change to case, or source write.
No split creditor outflow or independently verified actual financial
posting. New synthetic route test submitted; CI/deployment pending.

PR #295 CI logs explicitly confirm customer service-to-HQ review,
canonical quote conversion, combined appointment handoff, owner booking
confirmation, maintenance pricing isolation, portal vehicle request and
customer isolation. Production HTTP probes to /book and owner creditor
workspace could not resolve DNS in the development environment.
No public route changed. Authenticated browser acceptance, exact approved
import, actual creditor reconciliation, verified receipts/fees and full
financial formula parity remain outstanding. No domain authority change.


## 26 November — creditor outflow proposals deployed; manual transaction edit history

PR #296 final head 36af5a0909b560f7b97e125b807cbcc312004d2f passed
Actions 45739558729 (127 root and 667 integration Python tests, 9 JS tests).
The exact reviewed head was merged as 5bbfdb597ace29bfb0064b0d13694d425ed4f0d8.
Railway deployment 460c027c-e008-4819-80b3-edfdf121110c reports SUCCESS at
03:00:54 UTC. Creditor outflow evidence is now deployed; it remains
non-posting, unverified and not owner-accepted. The existing source
classification, independent evidence and case revision are required.
All 48 Sheets tabs and original 1024 MB /data volume were rechecked
read-only before merge. No actual creditor outflow or other record changed.

New slice: owner Finance Command Centre > Transactions & reconciliation >
Transaction edit history. The previously metadata-only manual transaction
audit now retains observed date, signed pence, description, category and
reviewed flag in additive persistent snapshots. A previously existing
record's current state is captured immediately before its next edit,
without inventing old values or claiming the capture timestamp was its
original edit date. Repeated stale submissions remain conflicts and
cannot duplicate history; split history remains separate and active
splits still block parent changes. The latest 250 captured revisions are
shown in the private interface. Earlier missing history is not recovered.
No extra cash event, receipt, bank verification, source cutover or
classification totals from old versions. Synthetic persistence, stale
write, legacy capture, owner isolation and totals tests added; CI pending.
Native transaction archive and full per-record history pagination remain
outstanding. The 14 source customers and first 1–5 row bounded import
approval described above remain a source inventory only, not eligibility
or approval. No actual recovery snapshot or import executed.

PR #296 CI includes customer service-to-HQ review, canonical quote
conversion, accepted appointment handoff, owner confirmation and customer
isolation. No public routes changed; production owner/customer acceptance
still required. Next: actual approved recovery/import, provider-verified
receipt/fee accounting, full formula parity and native transaction archive.
No domain authority changes.


## 26 November — native transaction edit history deployed; reversible archive

PR #297 exact head 162f658739be8ffab9f07d5ef803c2f567be0014
passed Actions 45746251386 (127 root + 668 integration Python tests,
9 JS tests). Squash merged as 270b7e95d1a95663cfb5522932ccfb27f6129db8.
Railway deployment 0c7e7a4b-7dec-4d79-bc61-4d0503b5b851 reports SUCCESS
at 03:58:02 UTC. Original 1024 MB /data volume verified before merge.
All 48 workbook tab names confirmed with read-only metadata.
Transaction edit history deployed; owner acceptance remains unverified.

New proposed slice: Finance Command Centre > Transactions & reconciliation >
Archive / history; select Archived entries / restore to reopen.
Owner-only exact current revision, explicit reason and CSRF-protected
archive/restore form, append-only lifecycle history, unchanged original
manual transaction values, and native monthly report exclusion with a
visible count. Restore re-includes the original amount exactly once.
Active split blocks lifecycle changes; archived parent blocks ordinary
edits and new splits. Stale/replayed requests do not create duplicate
events. Existing transaction table schema retained. Separate from
read-only Monzo, verified receipts, payments, balances and Sheets.
Synthetic HTTP, isolation, persistence and totals test added; CI pending.
No real transaction archived or restored.

PR #297 CI includes service requests to HQ, canonical approved quote
conversion, customer appointment acceptance and owner confirmation,
maintenance pricing isolation, product approval and account isolation.
Public routes unchanged. Production authenticated UI acceptance still
unverified. Next: verified receipt/fee accounting, exact approved
historical import after independent recovery, formula parity and
remaining operational domains. No domain authority changes.


## 26 November — manual transaction archive deployed; monthly commitment schedules

PR #298 final head 3de6f94fe84963e35bda75895fe570060a4854a3 passed
Actions 45752313849 (127 root + 669 integration Python tests and 9 JS
tests), squash merged as f2fb1bdaffd0f91ce33491033ae7dc21f0e57f0c.
Railway deployment 86e4702f-4a7d-4c8a-9c5c-86b2b5b9d443 SUCCESS at
05:04:41 UTC, startup and original 1024 MB /data mount confirmed;
no pending infrastructure changes. All 48 workbook tabs confirmed by
read-only metadata. Manual transaction archiving and restoration now
deployed; owner acceptance unverified. No real transaction archived.

New proposed owner workflow: Finance Command Centre > Edit finances >
Manage monthly commitments and generate planned bills. Create/edit/archive
or restore a monthly schedule with amount and due day, retaining every
revision. Preview one month, clamp the due day to month end where
necessary, explicitly approve the exact amount/date and create one native
planned bill, with its normal editable bill history and original schedule
provenance. Schedule changes never rewrite generated commitments.
SQLite write transaction, current revision and unique schedule/month
prevent duplicate generation; same-name native bills in that month block
generation even when cancelled or archived. Different-name aliases
require owner review. No automatic generation, bank action, payment,
expense posting or Sheets changes. Synthetic HTTP tests include owner
isolation, CSRF, stale writes, duplicate conflicts, month-end dates,
archive/restore and save/reload. CI and deployment of this slice pending.

PR #298 regression confirms native archive totals and restore, customer
service-to-HQ review, native quote conversion, appointment acceptance
and owner confirmation, maintenance pricing privacy and customer
isolation. Public routes unchanged. Owner/customer production acceptance,
exact approved historical import after independently verified off-volume
recovery, verified receipt and fee posting, and full worksheet formula
parity remain outstanding. No domain authority changes.


## 26 November — recurring commitments deployed; month-wide atomic generation

PR #299 final head 78c034a894f606acf3fdd09121c4aa227946c6ee
passed Actions run 45759351864 (127 root + 671 integration Python tests,
9 JS tests). Squash merged as c1a94e4241c5928f46635f8f6614b6859d1fffc5.
Railway deployment 5fd09e93-a299-4014-bce0-38ff609e4c64 reports SUCCESS
at 05:58:10 UTC, one running replica, no issues or pending work. Original
1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 was checked
before merge. Read-only workbook metadata confirms all 48 tab names.
Recurring native schedule edits and approved individual planned bills
are deployed, not owner-tested, historically migrated or reconciled.
No historical source authority changes.

New proposed slice: Finance Command Centre > Edit finances > Manage
monthly commitments > Preview monthly batch. An owner reviews a selected
month's exact eligible rows, total and separately listed blocked rows
(up to 25 active schedules), explicitly approves the manifest, then all
eligible planned bills are generated atomically. Existing same-name
native bills and previously generated occurrences are excluded; other
duplicate naming still needs owner review. Changed schedules, newly
blocked rows, changed eligibility and replay reject stale confirmation.
The immutable approved manifest and resulting bill IDs are retained,
even after later edits, and shown in batch history. Synthetic test covers
CSRF, owner isolation, stale approvals, leap date, blocked row,
injected second-item failure and rollback, replay, and reopened
persistent native records. CI and deployment of this slice pending.
No automatic generation, payment, bank verification, source write or
real financial record was performed by development. Verified receipt
and fee posting and full formula parity remain outstanding.

PR #299 CI logs explicitly show customer service-to-HQ requests,
native quote conversion and approved customer status, appointment
acceptance/owner confirmation, combined quotes and customer isolation,
maintenance and product account isolation. Direct HTTP probes of /book
and monthly commitments failed DNS resolution from the development
environment. Owner/customer production browser acceptance unverified.
No public route modified. First 1–5 customer import remains subject to
exact production directory collision review, independently verified
off-volume recovery and explicit manifest approval; no import executed.
Next: verified receipt and fee accounting with provider evidence,
approved historical migration, remaining operational domains and
independent owner/customer UI acceptance.


## 26 November — bulk monthly commitments deployed; provider-confirmed receipt classification

PR #300 final head 9ac3488579644b850a08f9a7857e241550b44582 passed
Actions 45765089671 (672 integration Python tests and 9 JS tests; root
test step also passed). Squash merged as e4822c7106b200e17b6ef5725f5e20473ea202f3.
Railway deployment bd0a4d07-918e-4efb-bd01-ee8aaf51e7b5 reports SUCCESS
with the original 1024 MB /data mount and no pending work. Workbook
read-only metadata confirms all 48 tabs. Batch generation deployed,
not owner-tested, historically migrated or reconciled.

Proposed native slice: Finance Command Centre > Provider-confirmed
receipts. Owner selects an existing reported card allocation with retained
exact Square evidence, explicitly reviews fresh provider status, then
approves the exact existing allocation/invoice/payment classification.
Fresh provider evidence is checked again before the transaction; changes
to invoice, allocation, scope, evidence, duplicate references or approval
state block the save. Append-only recognition and withdrawal history;
latest locally known changes invalidate the recognition display. No second
receipt, income total, bank settlement, refund or customer status is
created. Provider-confirmed means exact completed GBP and explicit zero
refunds at the observation time, not current live status. Partial/refunded
payments require separate review. Bank posting and processing fee
accounting remain outstanding. Synthetic approval, stale-provider,
duplicate, refund recheck, withdrawal, storage and isolation test added.
CI/deployment of this slice pending.

PR #300 CI explicitly passed service request owner review, native quote
conversion and customer approval visibility, appointment acceptance and
confirmation, customer vehicle linkage, maintenance pricing isolation,
product approval and deposit visibility. No public routes modified.
Production owner/customer authenticated acceptance still unverified.
Historical import and independent actual recovery remain unapproved.
No authority cutover, live financial edits, messages or Sheets writes.


## 26 November — provider-confirmed receipts deployed; exact provider fee evidence

PR #301 final head f542838f45e5cff0c66556179b832616024b51e3 passed
Actions 45772138958 and merged as c509dcc92cc258315f2f586acdd9be492700f5f6.
Railway deployment fdcca90c-151c-47be-ac98-7ba4a3e84b0e reports SUCCESS
at 07:01:40 UTC, original 1024 MB /data volume
540528d1-3953-4737-9d92-3c861575c5d4 attached; no pending infrastructure
changes. Read-only workbook metadata confirms all 48 tabs.
Provider-confirmed existing allocation classification deployed, not
owner-tested or bank reconciled. No authority cutover.

New slice: Finance Command Centre > Provider-confirmed receipts >
Read and preview Square processing fees on an eligible recognition >
Save provider processing fees. The exact GetPayment read now optionally
validates explicit bounded GBP card processing fee entries, including
signed adjustments, while preserving the existing adapter output for
all other callers. Missing/empty fees are unknown; unsupported types,
ambiguous duplicate rows, inconsistent currency, timestamps or amounts
fail closed. One initial fee plus adjustments, with nonnegative bounded
net fee, is the first supported subset. Both payment and fee details
come from the same read. Approval binds the unchanged recognition,
payment and exact fee rows, re-reads on save, and checks local revisions
under the write transaction. Persistent original fee snapshots, review
time, withdrawal and stale receipt warnings remain private. No new
receipt, expense entry, payout/bank balance or aggregate financial
posting; payment processing fee observations may not include later
payout adjustments or other charges. No provider write or actual
financial record changed. Synthetic HTTP tests exercise signed fees,
unknown/malformed evidence, stale approvals, replays, reload and
withdrawal, owner/CSRF isolation and unchanged receipt totals. CI and
deployment pending. No public route modified by this slice.

Remaining: bank settlement and verified fee/receipt accounting in
financial totals, exact approved historical import after actual
independently verified recovery, formula parity, authenticated owner
and customer browser acceptance and remaining workbook domains.


## 26 November — processing fee evidence deployed; settlement fee cross-check

PR #302 final head 7935c9be66835c97049b1d8c0937e37b44a519d6 passed
Actions 45779492348 (127 root and 674 integration Python tests, 9 JS tests).
Merged as c3ef29833cadedac5e2cfa5369ece37cb4a69c8b; Railway deployment
62a423b0-1f18-4728-a111-9e02932b6b84 SUCCESS at 08:58:29 UTC, original
1024 MB /data volume attached, no pending environment changes. Read-only
workbook metadata confirms 48 tabs. Actual owner approval and provider/bank
reconciliation remain unverified.

New slice: Finance Command Centre > Settlement and fee review (single or
combined). On preview and save compare retained, approved current payment fee
revisions against the documented payout fee. Persist each matched manifest,
revision and exact pence in the existing proposal; changed evidence invalidates
an outstanding preview. All known fees must agree with the documented total;
missing or withdrawn fees remain unknown, and partial coverage remains a
manual statement proposal. Stale active fee evidence blocks save. Old proposals
remain readable and explicitly lack a fee comparison. No independent payout
API or bank verification, expense posting, income/balance inference or new
receipt. No provider writes. Synthetic regression coverage of fee mismatch,
unknown/partial coverage, persistent exact comparison and stale receipt/fee
review; CI pending. No public route changed; previous regression confirmed
customer service request and native conversion, vehicle linking, customer
status/deposit visibility and account isolation. Actual browser acceptance,
recovery snapshot and bounded historical import approval still outstanding.
No authority cutover; no real records, payments or Sheets cells changed.


## 26 November — settlement fee cross-check deployed; monthly card receipt evidence

PR #303 exact head 876ff60002ca4e62cd970f0f6aace2b1adad0be1 passed
Actions 45787811185 (674 integration Python tests and 9 JS tests, syntax
and dependency checks passed). Squash merged as 41353437129aa791795b190410f00b8f23611762.
Railway deployment bf87ae35-081d-43d7-aad1-040eb1731117 reports SUCCESS
at 10:05:30 UTC. Original 1024 MB /data volume checked before merge;
no infrastructure changes. All 48 workbook tabs and Monzo A7:U7 headings
read-only verified. Existing settlement fee comparisons are deployed,
not owner-tested, bank reconciled or authoritative.

New proposed owner workspace: Finance Command Centre > Monthly card
receipts & fee coverage (also linked from Provider-confirmed receipts).
Choose payment month in UTC; native persistent recognised receipts
and current fee approvals are joined by exact allocation/payment,
revision and evidence digest. One payment counted once, withdrawn or
locally stale recognition excluded and shown separately. Known fee
subtotal and included gross separate; net only when every included
payment has current retained fee evidence. Empty or missing amounts
are unknown. The bounded whole-register query withholds totals above
its safe limit rather than showing partial totals. Editing/withdrawal
uses existing owner approval screens; refreshed report reflects the
retained revisions. No provider calls, new cash events, bank balance,
expense posting, verified total income or profit inference. Fees are
grouped by payment month, not accounting effective date. Synthetic
route coverage for month selection, missing fees, stale/refunded
recognition, privacy and exact pennies; CI and deploy pending.

PR #303 CI includes public book request to canonical owner-approved
portal, quote conversion, appointment acceptance and confirmation,
maintenance pricing isolation, vehicle requests, product approval
and deposit visibility. No public route modified. Authenticated live
browser acceptance remains unverified; first historical 1–5 customer
import requires exact conflict-free manifest and independently
verified recovery, as previously recorded. No actual live records,
source writes, financial posting, or historical authority changes.
Next: independent bank settlement verification and fee effective-date
accounting, workbook formula parity, approved bounded imports and
owner/customer production acceptance.


## 26 November — monthly receipt evidence deployed; fee effective-date separation

PR #304 exact head fb6679458a56e6e13f3ea67e1cb3228de327c8fe passed
Actions 45798184862 (674 integration Python tests, nine JS tests;
dependency and syntax checks passed). Squash merged as
d4b68bafe9c8ad33bc35739d4d94bbd705cbffeb. Railway deployment
620d0d7f-378f-4c53-af09-dda7896322ab reports SUCCESS at 11:02:21 UTC;
original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4
remains attached and no pending infrastructure work. All 48 worksheet
tabs read-only reverified; Cash Engine formulas inspected. No live
database rows inspected or changed, no actual recovery or import
approved, no historical authority changes.

New proposed slice: monthly card evidence now separately reports signed
fee lines by provider effective month (UTC), including credits relating
to earlier payment months. Reuses persistent exact receipt and fee
approvals and checks the entire bounded register, validates retained fee
lines and total, rejects duplicate evidence and excludes stale or withdrawn
approvals. Missing/unknown effective dates are counted separately across
all retained classifications; no empty subtotal assumed zero. Payment-month
fee totals remain separate and must not be added to this view. No bank
settlement, verified expense posting, cash balance or business profit
inference. Existing approval/withdrawal paths remain editable. Synthetic
HTTP test changes an October payment to have a November fee credit and
checks both reports and stale-evidence exclusion. CI and deployment pending.

PR #304 successful logs explicitly cover customer-to-HQ browser request
review, itemised quote privacy, owner native quote conversion and customer
approval status, vehicle linkage and shop customer auth. No public routes
changed. Authenticated production UI acceptance not established. First
historical import and independent recovery remain separate owner approvals.
Next: independent bank settlement verification, native finance formula
parity and approved historical import; continue owner/customer workflows.


## 26 November — effective-date fees deployed; native finance plan history

PR #305 exact head 2f7f85821ffaca1fe06a13e24b8a3e9a8f900f93
passed Actions 45806996399 and was squash merged as
81e0d688006b43dfabcdeff673597282f926768d. Railway deployment
9a9bffee-641b-41c1-b7c9-c5f0ae1441b3 reported SUCCESS at 12:01:24 UTC.
The original 1024 MB /data volume was attached before merge and there
were no staged infrastructure changes. All 48 workbook tabs and Cash
Engine A6:I12 formula schema were rechecked read-only. No live records
or workbook cells modified; no new historical authority.

New proposed owner slice: Finance Command Centre > Edit finances >
Finance input history. Saving a balance snapshot or monthly target now
retains the previous observed values and new revision in the same native
SQLite transaction. Earlier unavailable revisions are not fabricated.
Concurrent/repeated stale submissions are rejected by existing revision
checks, with no duplicate history. The overview's next-30-day estimate
is now calculated server-side in integer pence, using the UK calendar,
including overdue planned commitments, excluding cancelled/archived
commitments, and withholding the estimate when the balance is missing,
future-dated or a reported bill payment on or after its snapshot date
makes the snapshot ambiguous. This is a planning estimate of recorded
commitments, not a verified bank balance or a reproduction of the Cash
Engine's expected receipts or full cash forecast. No payment or external
action. Synthetic owner route tests cover legacy record capture, reload,
revision conflict, CSRF, privacy, and exact forecast boundaries. CI and
deployment for this slice pending.

PR #305 successful regression logs cover public service submissions,
itemised quote privacy, native quote conversion, customer approval
status, maintenance pricing privacy, vehicle linking, and product
order/deposit visibility. No public routes changed. Authenticated live
UI acceptance remains unverified. Recovery snapshot and exact bounded
historical import approvals remain outstanding; no owner approval
inferred. Next: direct bank verification requires a supported independent
source; existing worksheet and owner-reported statements are not direct
bank verification. Continue native financial formula parity and editable
owner/customer workflows while migration approval remains outstanding.

### 26 November — finance plan regression correction

Actions 45815984881 failed exactly one source-continuity test (the old
client-side expression was asserted literally after forecast computation
moved to the server). The connected Sheets endpoint, source labels,
stale indicators and separate accounting remain unchanged. Replaced
that assertion with checks of server forecast rendering, missing-value
display and reasons; retained all source continuity assertions. Added
synthetic authenticated save/reload test for overdue commitments,
ambiguous reported payment date and fresh balance recovery. No
application logic change in this correction; fresh full CI required.
Main and Railway still at #305 at inspection, original /data volume
attached; all 48 workbook titles read-only confirmed. No actual import,
recovery operation or authority cutover.

## 26 November — finance plan history deployed; Business Affordability subset

PR #306 first failed the literal old client forecast assertion. After
correction and an added authenticated HTTP save/reload test, exact final
head ddf022d94a5e65caaac8c3af2b2ab5d7383d137b passed Actions 45825760512
(127 root + 677 integration Python tests and 9 JS tests). Squash merged
as 5766ea4f899442dfd5d5946690b6a85ee28218e7. Railway deployment
27c263d9-e713-499d-b5f6-918d7cf5b8de SUCCESS at 13:06:41 UTC;
original 1024 MB /data volume attached; no staged changes.
Synthetic save/reload, exact forecast, old history capture and conflict
tests passed. Authenticated owner production acceptance unverified.

All 48 workbook tabs, Cash Engine A6:I12 and Business Affordability
A1:I35 formula schema inspected read-only. New owner slice in existing
Creditor affordability scenario: editable optional observed monthly
director drawings and additional requested payment, with immutable
revision history and old record compatibility. Reuse existing saved
monthly inputs. Match Business Affordability H12/H18/H19/H25/H27/H29
formula subset: trading excludes director support, outgoings always
include growth and observed debt, net self-funded operating cash,
reserve shortfall, shared modelled safe capacity and requested excess.
The existing capacity model rounds down to whole pence. Missing optional
values remain unknown. No bank-derived verification, SEND STATUS,
creditor-specific statement readiness or full formula parity. No
communications, payment, creditor balance or actual financial change.
Synthetic calculation and owner save/reload/history tests submitted;
new slice CI/deployment pending.

PR #306 passing logs confirm public service request to HQ, canonical
owner quote conversion, approved customer PDF parity, customer account
isolation, combined-basket appointment handoff, product and maintenance
privacy. Public /book HTTP probe from development environment still
fails DNS; authenticated live acceptance outstanding. No public changes.
Recovery PRs #258 and #295 merged and original volume preserved;
actual encrypted off-volume recovery and exact reviewed 1–5 customer
manifest remain owner approval gates. No historical cutover.

### 26 November — affordability regression correction

Actions 45826138401 failed the authenticated save/reload assertion: the saved £400 request and £360 capacity rendered an incorrect missing-request message despite correct stored inputs and formula outputs. Replaced template boolean-identity branching with explicit missing-value and integer-pence comparisons. Extended the same HTTP regression to cover exactly-at-capacity, known zero, clearing an optional input and preserved historical revisions. Fresh exact-head CI required; no merge until green. Railway inspection confirms #306 still deployed, original 1024 MB /data volume attached and no pending changes. All 48 workbook titles independently rechecked read-only. No owner acceptance, data import or financial posting performed.


## 26 November — Business Affordability deployed; editable Cash Engine observation periods

PR #307 exact head 3cfb1e4f967ae33a4a637a359683e4b485936485 passed
Actions 45834594695 (127 root + 679 integration Python tests, 9 JS tests),
including the corrected authenticated request comparison, exact-capacity,
zero and blank cases. Squash merged as d8908e577e85dbf355af19a0de8fc47ea9bbe099.
Railway deployment af356714-d344-4b7f-a86f-d8c0c85854d3 SUCCESS at
14:01:21 UTC. Original 1024 MB /data volume attached; no staged changes.
All 48 workbook tabs and Cash Engine B4:I12 / Business Affordability H12:H29
formula schema rechecked read-only. Native owner production acceptance
remains unverified; no domain cutover.

New slice: existing editable affordability scenario gains an explicit choice
of direct monthly inputs or owner-reviewed totals for an inclusive 1–366 day
observation period, with the evidence date as period end. Cash Engine
B7/E7/H7/B8/H8/B9 arithmetic subset uses period total × 30.4375 / days,
rounded once to nearest penny at the native monthly-input boundary.
Derived monthly fields and original period totals/dates persist together
in the existing immutable revision history. Missing optional drawings
remain unknown; explicit zero is known. Switching input basis preserves
prior revisions. No automatic bank classification, lookback settings
parity, independent verification, premise subset E8, or actual posting.
Synthetic formula and authenticated save/reload, replay, stale revision,
validation and history tests submitted; CI and deployment pending.

PR #307 passing logs confirm canonical owner/customer quote PDF totals,
combined-basket appointment handoff, customer isolation and native quote
conversion with customer approval visibility. No customer route changed.
Direct HTTP probe of /book and /hq/finance/creditor-capacity failed local
DNS resolution; production browser acceptance remains unverified.
Recovery export and isolated verification code deployed earlier; actual
independent copy and exact bounded customer manifest remain separate owner
approval gates. No live business records, workbook cells or payments changed.


## 26 November — period observations deployed; native transaction evidence review

PR #308 exact head d4c0dbf4f10ff94e6cfceac50ed440dd5b612194 passed
Actions 45835022791 (127 root + 681 integration Python tests, 9 JS tests).
Squash merged as a835b9b2f5cd8e72af3ccc6a8ccbb65219365eb6; Railway
deployment 88c861f9-1299-4b94-90be-df31d6ff1e65 SUCCESS at 15:07:30 UTC.
Original 1024 MB /data volume checked attached before merge; startup
logs confirm mount, gunicorn worker, and status 1/1 running with no issues.
Read-only metadata enumerated all 48 tabs, Monzo A7:U7 and Cash Engine
A4:I12 / A14:P15 formula schema. No live database contents inspected.

New proposed slice: Finance Command Centre > Affordability calculator >
Prepare native transaction observation. Choose inclusive 1–366 day range;
reuses exact native split classification engine on a bounded 5000-row
snapshot. Only reviewed manual transactions with explicit supported
categories and sign enter partial suggested period totals. Splits replace
parents, archived excluded; transfers, loans, refunds, unsupported
categories, unreviewed and wrong-sign lines disclosed separately.
Missing categories unknown, including director funding (no explicit
native category). Owner edits or supplies all required totals, confirms
partial evidence, then saves the existing scenario. Under the same SQLite
write transaction, re-read source and compare digest covering IDs,
revisions, dates, classifications, amounts and exclusions; reject stale
preview. Retain original mapped subtotals and digest alongside owner
inputs in immutable history. Exact replay does not duplicate revision.
No automatic posting, provider verification, complete feed claim,
cash balance inference or historical cutover. Synthetic HTTP tests
submitted for preview/save/reload, split conservation, exclusions,
stale source and replay. CI and deployment of this new slice pending.

PR #308 passing logs confirm customer request to canonical owner-approved
portal, combined quote/appointment handoff, owner confirmation and
customer-visible status, owner/customer PDF parity, maintenance pricing
privacy and account isolation. No public route changed. Direct HTTP probe
of /book and /hq/finance/creditor-capacity failed DNS; authenticated live
UI acceptance still unverified. Actual independent off-volume recovery
and exact bounded historical import remain separate owner approvals.
Next: direct independent bank evidence and richer classification mappings
after explicit review, remaining formula parity, bounded migration and
customer production acceptance. No actual data, payments, bookings or
workbook cells modified.


## 26 November — native transaction observations deployed; explicit funding and refunds

PR #309 initially failed a synthetic split fixture with missing Flask application
context (Actions 45846169575). Corrected the fixture without weakening the
production checks; exact head 26abf31961bb2706ba0ef5c50534d006792679ba passed
Actions 45854652965 (127 root + 682 integration Python tests and 9 JS tests).
Squash merged as d337b6ac412d1fa352e97f0f6962047ac9341c5a; Railway deployment
e4ee1859-ce39-4c1c-97fc-21b09b955e46 SUCCESS at 16:01:59 UTC. Existing /data
volume 540528d1-3953-4737-9d92-3c861575c5d4 checked attached; 1/1 replica,
no pending infrastructure work. All 48 workbook tabs and Cash Engine A4:I12
and A14:P15 formula schema were read-only rechecked. No production database
rows or Sheets cells changed by development.

New proposed slice: Finance Command Centre > Transactions & reconciliation
supports explicit director funding, external funding, loan repayment,
non-trading refund, customer refund and director loan repayment. Existing
legacy categories remain unchanged and are never automatically reclassified.
New categories require the correct signed nonzero amount on parent and split
edits. Cash Engine native review mapping v2 includes reviewed director funding
as owner support (not trading) and loan repayment as debt outflow; other new
categories are explicitly disclosed as excluded amounts. Customer refunds are
not silently netted into gross trading suggestions; owner reviews and corrects
period totals before saving. Existing v1 saved provenance is preserved; new
previews use v2 and stale digests are rejected. No verified bank balance or
posting is implied. Synthetic HTTP regression covers editable classifications,
direction rejection, legacy ambiguity, excluded refund and funding totals,
owner-edited observation, persistence and replay. CI/deployment pending.

PR #309 passing logs confirm service and combined-basket requests, canonical
quote conversion, customer-visible approval, owner booking confirmation,
maintenance pricing isolation and private product quote workflows. No public
routes changed. Direct production HTTP probes for /book and creditor-capacity
still failed DNS in the development environment; authenticated live acceptance
unverified. Recovery export and exact 1–5 customer import require separate
owner approvals; no live snapshot or import executed. Historical authority
unchanged. Next: independent bank evidence, full formula parity (including
premises subset and remaining settings), approved bounded migration, customer
production acceptance and legal/operational workflow gaps.

### 2026-11-26 — persistent job timer implementation (pending exact-head CI/deployment)

- PR #310 advanced native funding/refund categories merged; Railway deployment db9930c3 succeeded. Workbook schema rechecked read-only (48 tabs).
- Replace new device-only timing with durable canonical-job server sessions, explicit start/pause/resume/finish and reviewed whole-minute atomic ledger save. Preserve existing device-only recovery and raw elapsed seconds. Allowance and correction reason retained; synthetic multi-day and cross-device tests added. No live timer or job creation, no price acceptance. No historical cutover or authority change.
- Owner production acceptance, persistent allowance editing, session history display and handling job closure with a running timer remain pending; no background alerts or independent bank verification claimed.
- CV Motors black Kia matching workbook job not confirmed; owner search canonical HQ before creation. No J-series ID guessed.

- Follow-up: restored the closed-work correction lock explanation after the existing regression detected its omission. Added transaction-bound guards to block closing/cancelling or archiving jobs with running, paused or review-pending timers, and a synthetic native-job regression proving that saving reviewed time unlocks closure. Exact-head CI and deployment are still required before claiming production availability.

### 2026-11-26 — timer follow-up

PR #311 merged; #312 sleep-display recovery and 90% warning and #313
cross-job running-session exclusion are included in production commit
328d26dcd310dfa1f682f485d4ff8f5e48ecada3. Railway deployment
cda4d4d9-de02-48e0-b1c9-ac1e9df9a5af SUCCESS at 18:27:08 UTC, same
1024 MB /data volume attached; no staged changes. #313 exact-head CI
45875802494 succeeded. Workbook metadata confirms all 48 tabs read-only.

Proposed follow-up: edit active or paused timer allowance with exact session,
revision and operation binding, without changing elapsed work, breaks, job
price or actual ledger. Show bounded session and action/correction history to
owner only. Synthetic regressions added; exact-head CI/deployment pending.
Owner browser acceptance, actual Kia job identity and reviewed intervals
remain unverified. Keep owner passkey active; isolated synthetic testing is
preferred to a production authentication bypass. No production record or
workbook writes, migration approval, external messages, bookings or payments.
No historical authority change. Public booking routes unchanged; production
customer-browser acceptance remains outstanding.


### 2026-11-26 — timer allowance and next-session context

PR #314 exact-head regression run 45881173227 succeeded (dependency, syntax,
integration/regression and app update checks); merged as
243e81e56cb7ba71d1d58fcc76af1e5c84dedd79. Railway deployment
2824c8b4-0af1-4258-b29c-33c5712d1ed7 SUCCESS at 20:05:02 UTC.
Prior production health confirmed attached volume, 1/1 replica, no staged
changes. All 48 workbook tabs confirmed by read-only metadata. No data
cutover or historical authority change.

Next-session context: show canonical customer/vehicle/service and saved
labour alongside the persistent controls; offer the most recent saved
session allowance as an editable suggestion, never a discarded session.
No automatic start or price/time changes. Synthetic regression covers
saved/discarded sessions and authenticated form rendering. Exact-head CI
and deployment pending. Owner browser acceptance and current Kia identity
remain outstanding; passkeys unchanged. Public Bookings routes unchanged;
customer browser acceptance remains outstanding.


### 2026-11-26 — persistent cumulative timer presentation

PR #315 exact-head CI 45888450862 succeeded and merged as 6229be48c6b55e372e9982c289cbafb61f7e36d9. Railway deployment d9b5d676-36d0-457c-adca-ac6ca00c3365 was BUILDING on first inspection; deployment verification separate. Existing /data volume confirmed and 48 workbook tabs read-only verified.
This proposal displays cumulative recorded labour plus current session, a separate live excluded break clock and allowance percentage in the persistent owner view. No ledger, customer price, timer state or authentication changes. Synthetic JS and authenticated route regression added. Exact-head CI and owner acceptance pending. No historical authority change, live import, external communications or customer booking changes.


### 2026-11-26 — cumulative timer deployment and unfinished-session recovery

PR #316 exact-head a37ef12abe2b6cb08bf88b2c1ef9155da4e1fa8d passed
Actions 45895273720 (dependency, syntax, integration/regression and JS
checks). Squash merged as e4257a1c3d9e9a2a128a740e7737efe502c8129c.
Railway deployment 5344b506-a37f-4b19-aa5f-bf03dadc6a04 SUCCESS at
22:03:34 UTC, original volume 540528d1-3953-4737-9d92-3c861575c5d4
mounted at /data, 1024 MB, no pending infrastructure changes.
Workbook schema rechecked read-only (48 tabs). Jobs A1:Z1000
Kia search returned J0014 (other customer) and J0073 (CV Motors
bonnet); current black Kia not identified. Native production job
identity unverified. No record created or timer started.

Next slice: authenticated /hq/timer lists unfinished canonical
sessions independent of job search, prioritizing running then
review then paused, with explicit recovery links and bounded
display. Merely viewing never resumes or starts a timer.
Synthetic regression exercises search exclusion, owner authentication,
running/paused/review ordering and removal after reviewed labour save.
Exact-head CI and deployment pending. No changes to authentication,
job prices, timer transitions, payment or public booking routes.
Existing customer service quote conversion, approval visibility,
account isolation and product quote regressions passed in #316.
Authenticated production browser acceptance remains outstanding.
Historical migration, formula reconciliation and authority unchanged;
actual off-volume recovery and bounded import still require owner
approval. No production database row contents inspected or changed.

### 2026-11-26 — recovery queue regression and reviewed timer correction

PR #317 exact head 38e4afff47082ead48069f243a8b388406c5b56f passed
Actions 45902350476 (dependency, syntax, full integration/regression and
JavaScript checks), squash merged as f78b08e2b99b5c80a001f11f9c65f233a5a85699.
Railway deployment 0a6e77ac-f665-485d-8252-cf9666d324e2 was BUILDING
on initial check. Original /data volume 540528d1-3953-4737-9d92-3c861575c5d4
(1024 MB) confirmed before merge. Workbook 48-tab schema reverified read-only.

Next slice: owner review can reduce measured timer minutes with a required
reason, preserving original active/break seconds and posting exactly one
linked ledger entry. An audit event retains original seconds, approved
minutes and correction reason. Increases, manual-entry misuse, missing
reasons and conflicting replays rejected; existing exact-post fingerprints
unchanged. Synthetic route and persistence regression included. No live
record edits, price changes, external actions or authentication changes.
No changes to public Bookings routes; exact-head CI and deployment pending.
Native domain implementation and historical authority/reconciliation
status remain unchanged. Current Kia native identity and authenticated
production acceptance remain unverified. Off-volume recovery and bounded
historical import require separately evidenced owner approval.


### 2026-11-27 — reviewed timer correction and owner-friendly labour cost entry

PR #318 exact head bd53dd4cce0ecc15de1e43b52a28bfa0d01615ee passed
Actions 45914722241 and squash merged as 65a04f9fc1f1d1b333d2456f6dff45662baac3e1.
Railway deployment 3a2ab356-348e-40e9-a922-4203c11375ba was SUCCESS at inspection; original /data
volume (1024 MB) verified before merge. Workbook schema rechecked read-only
(48 tabs); Jobs A1:Z1000 returned only J0014 (other customer) and J0073
(CV Motors bonnet), not the current black Kia. Native identity unverified.

Next slice: owner actual labour cost entry in pounds and pence with exact
integer-pence normalization, preserving legacy pence requests, unknown rates
and idempotent fingerprints. Reject ambiguous dual-rate submissions and
fractional pence. Synthetic authenticated timer review and replay regression
included. Exact-head CI and deployment pending. No production record writes,
customer price changes, public booking changes or new historical authority.
Production browser acceptance and owner-approved recovery/import remain open.



### 2026-11-27 — pounds-rate deployment and pre-save labour cost preview

PR #319 exact head 3516f0c3a930f53fdb935c4acbe37f5f290fc104 passed Actions
45919897747 (127 + 694 Python tests and 12 JavaScript tests) and squash merged
as 198f2b72b240118f539fb4d52c721ea33eed866d. Railway deployment
b8a2f280-3ae0-4d05-a48a-4e13d7960984 reported SUCCESS at 01:59:31 UTC.
Existing /data 1024 MB volume verified before merge. Read-only workbook
metadata confirmed 48 tabs; Jobs A1:Z1000 again returned J0014 and J0073,
neither matching the current CV Motors black Kia scope. Native job ID and
authenticated production UI not verified; no live job created or timer started.

Next slice: owner-only pre-save labour preview for reviewed or manual minutes,
with exact integer-pence half-up per-entry rounding, projected cumulative
recorded labour cost only if all previous rates and current rate are known,
and review-minute bounds. Preview is not a save, customer price, invoice,
receipt or profit. Tests cover initial owner HTML, live edits, explicit zero,
unknown/invalid rates and over-measured minutes. CI and deployment for this
slice pending. Customer-to-HQ service request, mixed-quote conversion,
appointment handoff and isolation passed in prior CI. No new historical
authority, reconciliation or production record writes; original owner
approval gates for encrypted recovery and bounded historical import remain.


### 2026-11-27 — labour preview deployed and complete activity cost ledger

PR #320 exact head ccbb48810c5b4638ed510d423b9b891ad268cefc passed
Actions 45925760558 (127 + 694 Python tests; 14 JavaScript tests).
Squash merged as 05720232984ec311307525aa98c42d381076e51d.
Railway deployment 5d7c5f10-711a-4d17-8fb7-dfe4af70341c SUCCESS at
03:04:54 UTC; one replica running, zero warnings or criticals, no
pending work. Original 1024 MB /data volume confirmed before merge.
All 48 workbook tabs confirmed read-only; Jobs A1:Z1000 Kia search
returned J0014 and J0073 only, neither matching current black Kia scope.
No native job identity confirmed, timer started or live data written.

Next slice: make saved activity minutes, entry counts and internal labour
costs visible in the persistent timer (not the hidden legacy cockpit).
Aggregate all active entries from SQLite, not the latest 100 visible
history rows; exclude reversals, preserve per-entry penny rounding and
unknown rates, disclose partial known-cost subtotals. Fix history truncation
detection when reversed entries reduce the active count below 100.
Synthetic regression covers 103 entries, owner-only page, unknown and
explicit zero rates, reversals and exact total parity. Exact-head CI and
deployment pending. No changes to public booking routes, prices, payments,
authentication or production data. Prior CI confirms canonical customer
service/combined quote conversions, approvals, appointment handoff and
customer isolation. Direct /book and /hq/timer HTTP probes again failed DNS
in this environment; authenticated production UI remains unverified.
Historical domain authority unchanged; approved actual recovery snapshot
and bounded historical import still outstanding.


### 2026-11-27 — full activity ledger deployed; auditable rate correction

PR #321 exact head afd5ad041c86631fcef59dec045f98bdb01e0c04 passed
Actions 45932125318 (127 + 695 Python tests, 14 JavaScript tests).
Squash merged as 4410b51d7630725e07ac4f0249d3627f373c9653.
Railway deployment 5ce440e1-2dea-42e2-92db-8e0bee19948d SUCCESS at
04:03:14 UTC. Original 1024 MB /data volume confirmed before merge;
workbook metadata read-only confirms 48 tabs. No historical authority
changed. Customer service request, canonical mixed-quote conversion,
approval/appointment handoff, and account isolation passed in CI.
Authenticated production browser acceptance remains unverified.

Next slice: allow owner to correct previously saved internal hourly cost
without changing the time, activity, note, customer selling price or
timer source evidence. Atomic revision-checked reversal and replacement,
original-to-successor audit link, mandatory reason, replay protection,
unknown and explicit zero rate handling. Synthetic HTTP/SQLite regression
also checks combined canonical cost report parity. Exact-head CI and
production deployment pending. Archived work remains locked; no
production job, price, payment, workbook or customer-facing write.
The current black Kia has no verified canonical native job identity.
Actual encrypted recovery and bounded historical import still require
separate owner approval; no domain newly reconciled or authoritative.


### 2026-11-27 — saved rate correction deployed; saved minutes correction

PR #322 exact head 2965ba182c31d2dc6cbd97f06b49e264e17a2b3b passed
Actions 45937801631 (127 + 696 Python tests, 14 JavaScript tests).
Squash merged as 3ebe3cbd6528c06eccafdf9c206812f9ab7f1e69.
Railway deployment a6aba68f-cbcb-4805-b84d-895a678fb78f SUCCESS
at 05:01:05 UTC; one running replica, no warnings, criticals, failures
or pending work. Original 1024 MB /data volume mount verified.
Read-only workbook metadata confirmed all 48 tabs. Customer service
request/owner conversion, customer-visible approvals, appointment
handoff, product requests and account isolation passed in exact-head CI.
Direct /hq/timer and /book probes failed DNS; production owner/browser
acceptance and actual native black Kia identity remain unverified.

Next slice: reduce an already saved time entry (not only pre-save timer
review) with a mandatory reason, atomic revision-guarded reversal and
replacement, original-to-successor audit evidence and exact replay
protection. Preserve measured session, activity, note, hourly rate
(including unknown), customer price, and canonical job ID. Mixed rate
and minute correction chains preserve evidence and cost parity without
double counting. Only positive reductions are permitted; existing
closed/archived locks and owner authentication/CSRF remain. Synthetic
HTTP/SQLite tests cover validation, replay, conflicts, audit, combined
cost calculation, and unknown rates. Exact-head CI/deployment pending.
No live jobs, times, prices, financial or customer records, Sheets cells,
or customer-facing routes changed. No domain newly authoritative.
Actual recovery snapshot and first bounded historical import still await
separate owner approval and verified mapping/reconciliation.


### 2026-11-27 — saved-minute correction deployed; integrated cost allocation editing

PR #323 exact head 11fb7c88b38e0b102fc76faf51a55c0be09fc433 passed
Actions 45943347557 (127 + 697 Python tests, 14 JavaScript tests),
squash merged as 6d036266a4de78bee4a07022e6a2a09365d7e739.
Railway deployment 1d9f6f2a-a9b2-4e44-b6db-d885c6e04901 reported
SUCCESS at 05:58:01 UTC; original /data volume 1024 MB remains
attached, no pending infrastructure work. Read-only workbook metadata
confirmed 48 tabs. Exact-head CI confirms service quote conversion,
customer-visible approvals, combined quote appointment handoff,
maintenance pricing privacy and customer isolation. Authenticated
production UI and current black Kia native job identity remain unverified.

Next slice: actual material and expense/overhead allocation forms accept
normal pounds and pence, with exact integer-pence storage and equivalent
legacy replay fingerprints, rejecting ambiguous dual amounts and fractions
of a penny. The owner-only timer links directly to these versioned editors
and shows a consistent three-ledger snapshot for the same work revision.
Missing allocations remain unknown, historical aggregates and unsaved
timer time are excluded, and approved selling price less recorded
allocations is expressly not final profit. Stale/unavailable costing is
withheld without disabling the timer. Synthetic authenticated save/reload,
validation, replay and combined-cost regression added. Exact-head CI and
deployment pending. No live record writes or Sheets changes; no historical
domain newly reconciled/authoritative. Actual recovery snapshot and bounded
import approval remain separate. Next owner acceptance: select existing
job, save actual labour, open Record materials and Record expenses, then
reload timer to verify corrected amounts and job revision.


### 2026-11-27 — integrated cost allocation deployment and recovery allowance warnings

PR #324 exact head 81a53c10ee29a3f7c1770840877fc63cfcfe69c8 passed
Actions 45948994634 (127 + 698 Python tests and 14 JavaScript tests).
Squash merged as e30ab8660d0d9dac14cdbfd453f08368adfdd22d.
Railway deployment b84d2a26-c52f-4415-8ea0-d87ea49cc8ea SUCCESS at
07:04:22 UTC. Existing /data 1024 MB volume verified attached, no
pending infrastructure changes. Read-only workbook metadata confirms
48 tabs. Synthetic authenticated timer cost allocation save/reload,
legacy replay, stale-cost withholding, customer request conversion,
customer approval status and account isolation passed in CI.
No production database contents or authenticated UI independently
verified; current black Kia native ID remains unverified.

Next slice: recovery list shows saved active ledger minutes plus
current server-measured session time and allowance remaining, approaching
at 80%, reached or exceeded. Paused and review states freeze active
time, voided labour excluded, missing allowance explicitly unknown.
Private recovery page is no-store; opening it changes no timer or job
state. Snapshot on page load, not a background push notification.
Correct stale material pounds-entry example. Synthetic HTTP and SQLite
regression covers threshold boundaries, multi-day break, review and
owner-only access. Exact-head CI/deployment pending. No live data
writes, customer app changes, price changes, auth changes, migration
authority changes or workbook writes. Actual recovery snapshot and
bounded historical import remain subject to explicit owner approval.


### 2026-11-27 — deployed recovery allowance warnings; cross-device clock verification

PR #325 exact head b7ed6db8f1fffe6fcc2b6553a579867b08414d49 passed
Actions 45956040531 (127 + 699 Python tests and 14 JavaScript tests),
including synthetic authenticated recovery threshold and customer
request/approval/appointment handoff/account isolation regressions.
Squash merged as 6193a780b2de9ffb1ab7a20dfb3d7050bfc1808e.
Railway deployment fe0f3542-33dd-411e-9c76-2283c935144c SUCCESS at
08:00:46 UTC; existing /data 1024 MB volume attached, no pending
infrastructure changes. Read-only workbook metadata confirms 48 tabs.
No authenticated production browser acceptance or database record
inspection; no new domain declared authoritative.

Next slice: private no-store minimal timer status endpoint reads current
timer and saved active ledger minutes in one SQLite read transaction.
Foreground timer rechecks every 15 seconds and on returning to the page;
uses monotonic local interpolation between server reads, labels failed
verification as an estimate, and freezes stale screens if a different
session, timer revision, or job revision is detected. Explicit reload
preserves the choice about unsaved form edits; no automatic resume/pause,
no live data changes, no external communication. Align 80% threshold
and exact/over-limit display with recovery queue. Synthetic HTTP and
JavaScript regression added; exact-head CI/deployment pending. This is
foreground verification only, not background push. Actual recovery
snapshot, bounded historical import, production job identity and
customer browser acceptance still require verification/approval.


### 2026-11-27 — cross-device timer deployment; durable private alert inbox

PR #326 exact head a4ec0aecb4f745d91845990e3d26bed70e57a3bd passed
Actions 45962597049 (127 + 700 Python tests and 16 JavaScript tests).
Squash merged as f73ced044bf056685b056ee16a3f85d3b6dea15c.
Railway deployment 9baf468b-927f-4051-9ffd-ee23f01282a5 SUCCESS at
09:05:28 UTC; one running replica, original /data 1024 MB volume,
zero warnings/criticals and no pending changes. Read-only workbook
metadata confirms 48 tabs. Exact-head CI confirms customer-to-HQ
service requests, quote conversion, customer-visible approval and
account isolation. Live database content and authenticated owner
and customer browser acceptance remain unverified. No new domain
reconciled or declared authoritative.

Next slice: private durable alert inbox with explicit Check for new
alerts and Acknowledge alert controls. Scanner uses an atomic SQLite
transaction, saved unvoided minutes plus active timer seconds,
excluding breaks, and deduplicates per session, allowance and threshold
(80% and limit); skips missing allowances and avoids retroactive near
alerts after detecting limit. Records detection time, not inferred
crossing time; acknowledgment preserves first owner and timestamp.
Historical observations remain visible after allowance changes or
session closure. CLI native_work scan-timer-alerts provides a local
one-shot worker entry point; no automatic scheduling, push credentials
or outbound messages enabled. Synthetic HTTP and SQLite tests cover
authorization, CSRF, thresholds, replay, paused breaks, CLI and
acknowledgment. Exact-head CI and deployment pending. No live job,
price, payment, spreadsheet or customer-facing route changes.
Actual recovery snapshot and bounded historical import still require
separate approval with verified mappings and reconciliation.


### 2026-11-27 — durable alert inbox deployed; local background scanner

PR #327 exact head 35806964b51f6b2725469c5682c1dbab1176994f
passed Actions 45970970456 (127 + 702 Python tests, 16 JavaScript).
Squash merged as 08a1d18f86031e557c4a5740ed2c2c2e05788b3f.
Railway deployment 19dce000-42a6-4943-853d-e6a6d5d69272 SUCCESS
at 10:05:19 UTC; Gunicorn boot, one running replica and original
/data 1024 MB volume verified. No pending changes, warnings or
criticals. All 48 workbook tabs verified through read-only metadata.
Customer/quote/shop/isolation regression passed; live authenticated
browser acceptance and live database record inspection remain
unverified. No historical domain reconciled or declared authoritative.

Next slice: run the existing idempotent local scan in the existing
Gunicorn worker after initialization, every 60 seconds, no new service,
no external delivery and no application-import side effects. Requires
configured persistent storage. Retries failures without logging private
data; interruptible shutdown. SQLite stores a last-successful automatic
scan heartbeat in the same transaction as observations. Owner alert
screen distinguishes recent, stale and never-verified scans; manual
checks do not mask background failure. Synthetic tests verify alert
creation without a browser, restart-readable heartbeat, stale detection,
retry and worker lifecycle. Exact-head CI, production heartbeat and
owner acceptance pending. Phone push remains unimplemented; no
new migration or live job/price/payment/booking changes.
Recovery snapshot and first bounded import still need separately
reviewed counts, mapping, conflicts and rollback before approval.


### 2026-11-27 — automatic private timer scan deployed; owner alert triage

PR #328 exact-head 7dd37999faaf1c8e214bb15a405802f7e40fe2fc passed
Actions 45979221255 (127 + 704 Python tests and 16 JavaScript tests).
Squash merged as 731238c0a8aa1200548cc413bc2f49befbe56552.
Railway deployment 54967706-6438-4130-8cef-1043dcf7f453 SUCCESS at
11:02:26 UTC, original 1024 MB /data volume attached, no staged changes.
Runtime log at 11:02:25 UTC confirms "Private timer alert background scan
operational" (first successful scan). Continuous heartbeat over subsequent
intervals and authenticated production browser acceptance not independently
verified. Read-only workbook metadata confirms all 48 tabs. Exact-head CI
confirmed synthetic customer request, quote conversion, customer approval,
appointment confirmation, maintenance pricing isolation, and product
deposit review. No historical reconciliation or authority change.

Next slice: owner timer landing displays exact count of all unacknowledged
observations (not just visible rows), distinguishes observations matching
open sessions and allowances from historical ones, prioritizes matching
limit observations, and lets the owner acknowledge directly with existing
CSRF-protected action. Alert storage failure does not prevent timer recovery.
Observations do not represent the current clock. No new external delivery,
real booking, job/time/price/payment edits, or workbook writes by development.
Synthetic regression covers >50 observations, prioritization, authenticated
acknowledgment and failure isolation. Exact-head CI/deployment pending.
Phone push requires separately verified private subscription and delivery
controls; owner consent before any real send. Current black Kia identity
remains unverified; no creation or start. Actual off-volume recovery and
bounded historical import remain subject to separate approved manifests.


### 2026-11-27 — alert triage deployed; private device enrollment proposed

PR #329 exact-head bb90c7613a353957fd1ce4439ed7364d7227a5a4 passed
Actions 45987305871 (127 + 705 Python, 16 JavaScript tests), squash
merged as 44ce1e805b3a089fee5453da3b0f2e0fe0b3ed31. Railway deployment
80074dae-95f7-436e-b39b-2d546d64347d SUCCESS at 12:03:41 UTC; original
1024 MB /data volume remains attached, no staged infrastructure changes.
Runtime log at 12:03:39 confirms first background scan of this deployment.
Continuous heartbeat and authenticated live acceptance remain unverified
(DNS failure for both /book and /hq/timer from the development environment).
Read-only workbook metadata still lists 48 tabs; bounded Jobs read contains
J0014 (bumper) and J0073 (bonnet), neither proves current black Kia identity.

This proposal adds owner-only Apple Web Push device enrollment and revocation
under Job Timer > Labour alerts > Private phone alert setup. Disabled unless
a valid P-256 VAPID public key is configured in HQ_TIMER_PUSH_PUBLIC_KEY.
No private key generated or configured by development. Owner must explicitly
prepare and enroll from the installed iPhone app; no permission is requested
automatically. No delivery implementation, no real subscription or test
notification, no additional infrastructure. Exact Apple endpoint allowlist,
valid P-256 keys, bounded input, CSRF, owner isolation, idempotent registration,
revision-protected revocation with address/key removal and immutable audit
events. The service worker is confined to the device setup path, has no fetch
interception, and only displays a generic lock-screen message if a future
sender delivers an event. No customer or finance information in messages.
Separate reviewed sender implementation, production key management, owner
delivery consent and actual device acceptance remain required. CI/deployment
of this proposal pending; do not describe phone notifications as operational.

No live job, time, financial or booking edits or workbook writes. Existing
customer booking routes unchanged; full regression and account isolation
checks required before merge. No domain cutover, no authorised live historical
import or actual independent recovery snapshot. Next: complete enrollment
validation, opt-in safe sender/outbox, and native reconciliation/import
execution. Do not bypass owner authentication to locate the Kia.

### 2026-11-27 — deployed private device enrollment; local alert preview

PR #330 exact head dc5ed24c52e7c6f7dd6d0d1c377b80c0a55cfb7a passed
Actions 45995996307 (127 + 706 Python tests and 19 JavaScript tests).
Squash merged as 22fa96617df8097b95c6ff8bed3fea348a6c501e.
Railway deployment d6531dba-753a-441e-8e82-d07dae960a09 SUCCESS at
13:06:46 UTC, original 1024 MB /data volume attached, no pending
infrastructure work. Read-only workbook metadata confirms 48 tabs;
bounded Jobs read still does not establish current CV Motors black Kia
identity. Direct /book, /hq/timer and device setup HTTP probes failed DNS.
Synthetic customer profile, vehicle, service request, quote conversion,
appointment handoff, product order and account isolation passed in CI.
Authenticated production acceptance and live database contents unverified.

Next slice: owner-only device-specific consent to local future-alert
preview (not permission to send), revision-checked enable/disable controls
and immutable consent history. After successful background scan, a separate
transaction queues eligible new unacknowledged open-session observations
within 15 minutes, after a consent watermark; deduplicates per device
registration and alert. Cancels stale, acknowledged, superseded, revoked
or disabled entries. Preview failures do not block timer scanning. The UI
shows saved preview counts, not sent/delivered notifications. No transport,
credentials, external communication or customer data payload. Separate
explicit delivery consent and secure key configuration remain required
before any real send. Synthetic authenticated regression added; exact-head
CI and deployment pending. No live job, time, customer, finance or workbook
record changes. Recovery snapshot and first bounded historical import
still need separate owner approval and verified mappings; no new historical
authority or domain reconciliation.

### 2026-11-27 — local preview deployed; canonical timer job lookup

PR #331 exact head 01e88636a7e8e099ef086d47851824d729666b77 passed
Actions 46004448015 (127 + 707 Python tests; 19 JavaScript tests).
Merged as b387ada2fa209ba4caf315d741ddd05ca9b32292; Railway deployment
825d25b5-ed86-4ffb-896b-7ad9daf76e8e SUCCESS at 14:01:09 UTC.
Original 1024 MB /data volume attached, one running replica, no staged
changes; timer background scan startup confirmed in logs. Actual phone
delivery remains disabled, pending secure transport configuration and
separate owner consent. Read-only workbook metadata confirms 48 tabs;
bounded Jobs A1:Z1000 Kia search returned J0014 and J0073, neither
establishes the current repair identity. Direct /book, /hq/timer and
/hq/timer/alerts/push/ probes failed local DNS resolution. CI synthetic
customer vehicle, service request, quote conversion, owner approval,
customer-visible product order and account isolation passed.

Next owner-facing slice: opt-in combined-term lookup on /hq/timer searches
customer, vehicle, literal registration (including compact form), service,
repair notes and canonical ID on the same record; existing historical
J references remain searchable if linked. Results display repair scope
and full canonical ID to distinguish similar work. Existing generic
search semantics remain unchanged. Owner-only no-store route and synthetic
regression verify scope, no wildcard expansion, escaping and no timer
start or labour write. No identity inference, live job creation or
migration. Exact-head CI and deployment pending. Recovery and bounded
historical imports remain separate approvals; no domain authority changed.


### 2026-11-27 — canonical lookup deployed; paginated lookup and native draft entry

PR #332 exact head 8d51f114a0f96c288fdfaa6458b52b4a438dbe75 passed
Actions 46012325577 (127 + 708 Python tests; 19 JavaScript tests).
Squash merged as d9420107223646dd55de3b2e4b52235181b9b09f; Railway
deployment e4ffce87-3ac8-4b14-af93-a3b9968965cc SUCCESS at 15:00:29 UTC.
Original 1024 MB /data volume attached and no pending changes.
Read-only workbook metadata confirms 48 tabs; Jobs read again finds
J0014 and J0073, not verified current black Kia identity. Synthetic
combined quote appointment handoff and customer account isolation passed.
Authenticated live acceptance and database record inspection remain unverified.

Next slice: owner timer search can page through all bounded matching records
and explicitly enter the existing native job draft creation workflow, with
job preselected across customer lookup. Same-customer duplicate nonblank
registrations (ignoring case and spaces) are rejected atomically rather than
silently cloning the vehicle; existing vehicle selection permits subsequent
work. Preserve selected customer when recovering from a validation error.
Draft creation does not approve a price, book work, start timing, or write to
Sheets. Synthetic tests cover save/reload, collision rollback, reuse, access
control and pagination beyond 50. Exact-head CI and deployment pending.
No new historical domain reconciled or authoritative. Actual recovery and
bounded historical import still require separate owner approval; phone
delivery requires secure transport and explicit consent. No production job
creation, timer start, customer communications or workbook writes by this run.


### 2026-11-27 — native draft creation deployed; direct draft price and approval

PR #333 exact head 8dd5f3a18f7b41f10a827f2b6589d79bfa316edf passed
Actions 46021167703 (127 + 710 Python tests; 19 JavaScript tests).
Squash merged as 2a0ece880370c27de83292355ee86076293d3944; Railway
16684d1d-299a-4d07-91d2-339a5fdebc89 SUCCESS at 15:58:18 UTC.
Read-only workbook metadata still lists 48 tabs. Existing customer portal
service request, combined quote appointment handoff and account-isolation
regressions passed. Live authenticated acceptance remains unverified.

Next slice adds a private exact-record draft review page reached from the
native work editor and native draft job timer search. Save GBP proposed price
and planned deposit via existing canonical revision-checked operations; mark
ready, explicitly confirm approval, and open the same job timer without
starting it. Existing financial validation, historical reconciliation blocks,
archive checks, audit trail and Sheets link boundaries remain in force.
Synthetic HTTP tests exercise save/reload, price validation, stale edits,
owner-only access, same-ID quote conversion and no automatic timing.
No actual job, customer, payment, appointment, message or workbook write;
no recovery or migration approval granted; no domain authority changed.
Exact-head CI and deployment of this slice still pending.


### 2026-11-27 — exact-record price approval deployed; workshop estimate handoff

PR #334 exact head 3e7899f75fc2675bad9ca1ee04dee88c84c6fb0e passed
Actions 46029722541 (127 + 712 Python tests; 19 JavaScript tests).
Squash merged as 033417e437738eae2d1a76a3c702ea6529aaa560; Railway
20d5c0aa-0dbc-4acb-b970-a99fff081325 SUCCESS at 17:01:12 UTC.
Original 1024 MB /data volume attached; no pending environment changes.
Server listening and private background timer scanner startup confirmed.
Read-only workbook metadata returned all 48 tabs. CI includes synthetic
customer service requests, quote approval, appointment handoff, maintenance
price privacy and account isolation. Authenticated production data and
current Kia canonical identity remain unverified.

Next slice: exact native draft review saves estimated total minutes,
estimated materials in GBP and planned hourly sale rate separately from
customer price, actual time, internal hourly cost, actual materials, invoices
and receipts. Optional unknowns remain null. Explicit zero is distinguishable.
Canonical work revision and immutable audit protect changes, identical replay
is a no-op, archived/approved/historical drafts are protected. First timer
suggests saved planned minutes; subsequent saved session allowances take
precedence, including an intentional blank. Opening the timer does not start
work. Synthetic authenticated tests added; exact-head CI/deployment pending.
No live records, financial entries, bookings, messages, workbook cells or
authority mapping changes. Off-volume recovery snapshot, bounded historical
import, actual reconciliation and opt-in push delivery still outstanding.

### 2026-11-27 — workshop plans deployed; saved-work variance

PR #335 exact head ef314bdb1d219d4156338bb9fac1f0fd737673bd passed
Actions 46038627825 (127 + 714 Python tests; 19 JavaScript tests).
Squash merged as 7f3e4d50d08563f4c91f6d52f1ffd8a663a65274; Railway
229fcbc6-3615-4985-b8e0-a861810129f4 SUCCESS at 18:05:18 UTC.
Original 1024 MB /data volume attached; no pending environment changes.
Gunicorn listening and private timer scanner startup confirmed. Workbook
metadata read-only verified 48 tabs. No live records or workbook writes.

Next slice compares saved plan against active recorded minutes and material
allocations in the same private cost snapshot. Distinguishes planned sale
rate from internal cost and approved/proposed price from receipts. Unknown
and absent actual entries do not become zero, unsaved timer time is excluded,
and no final profit or migration reconciliation is inferred. Direct links to
existing editable ledgers. Synthetic HTTP access and calculation regression
added; exact-head CI and deployment pending. Customer Bookings unchanged;
owner and customer authenticated production acceptance remains unverified.
No domain newly authoritative. Independent recovery copy, bounded historical
import approval and reconciled native finance remain outstanding.


### 2026-11-27 — saved-work comparison deployed; exact transaction classification

PR #336 exact head 6b26e80238dc762827350dc349a28881be7f6a36 passed
Actions 46046895472 (127 + 715 Python tests; 19 JavaScript tests).
Squash merged as a32eeb9bc9a7ad4acb46b223d6d7d269db5b0e67.
Railway deployment 58f1e12d-0f03-4de9-8cc7-7b6ef3c4a76c SUCCESS at
18:59:08 UTC. Original 1024 MB /data volume attached, no staged changes.
Gunicorn and private timer scanner startup confirmed. Workbook metadata
read-only still lists 48 tabs. Synthetic customer service request, quote
conversion, appointment handoff, maintenance pricing and customer isolation
tests passed. Direct /book and /hq/timer probes fail DNS; authenticated
production acceptance and current Kia canonical identity remain unverified.

Next slice: finance monthly classification report exposes a private exact
record category/review editor for any active unsplit manual transaction,
including records outside the latest 200 in the command centre. Date, amount
and description cannot be changed by this action. Existing revision, archive
and split guards, explicit direction validation, immutable before/after
history and audit; immediate identical retry is non-mutating. No new
transaction or bank evidence, no settlement or workbook write. Synthetic
HTTP regression added; exact-head CI and deployment pending. No historical
domain becomes authoritative. Actual recovery copy, bounded import approval
and verified allocation reconciliation remain outstanding. No live job,
timer, price, financial or customer record edited by development.


### 2026-11-27 — exact classification deployed; outstanding review queue

PR #337 exact head 0eb71c102c3ca9f7f00125b83792dd5e9f90255b passed
Actions 46053528675 (127 + 716 Python tests, 19 JavaScript tests).
Squash merged as 45769e5069b5ace3af90817dab0859c5d3c67ffc.
Railway deployment 4f6a86ce-fca9-444f-bc01-57771b6be292 SUCCESS at
20:04:08 UTC. Existing /data 1024 MB volume remains configured, no staged
infrastructure changes. Read-only workbook metadata confirms 48 tabs.
Synthetic customer service request to native work, approved combined quote
appointment handoff and customer isolation passed. Owner/customer production
acceptance and actual database record inspection remain unverified.

Next slice: monthly manual transaction report includes a filter for
outstanding classifications (unreviewed unsplit entries or any unclassified
line) and stable ordering with 50-entry pages. Full month totals remain
unfiltered, so no hidden or duplicated amounts. Exact-record classification
editor now displays its latest 100 captured transaction states, original
description/date/signed amount, category, review flag and revision; direct
return to outstanding review queue. Fully categorised splits remain proposals,
not verified receipts or a parent review. Synthetic HTTP tests cover
pagination, persistent edit, stale/replayed saves in existing tests,
unclassified split review semantics and exact history. CI and deployment
of this proposal pending. No live data or workbook writes; no domain
authority change. Actual bank settlement, reconciled receipt allocations,
recovery snapshot, bounded historical import and owner acceptance still open.


### 2026-11-27 — classification queue deployed; duplicate allocation guard

PR #338 exact head 0fc2d52045284d3600a7f0e908c41349efcf1671 passed
Actions 46061133079 (127 + 717 Python tests and 19 JavaScript tests).
Squash merged as 0f869e1adfd506d11b94db6b5afc4a366f42e2ca.
Railway deployment 02e466a0-e794-4a72-9d11-2804d3d9cda7 SUCCESS at
20:59:45 UTC; existing /data 1024 MB volume attached, no pending infrastructure
changes. Runtime confirms timer alert scan operational at 20:59:43 UTC.
Read-only workbook metadata confirms 48 tabs. Synthetic owner/customer quote,
appointment acceptance and isolation tests pass. Direct production /book and
/hq/timer checks could not resolve the hostname in the development environment.
Authenticated production acceptance and canonical current Kia ID remain open.

Proposed next slice: owner-reported invoice allocation save rejects another
active allocation on the same invoice with matching date, exact pence and
nonempty evidence reference (case-insensitive ASCII; surrounding spaces ignored).
Atomic check inside existing BEGIN IMMEDIATE; idempotent operation replay,
reversal and correction, distinct instalments, and provider-specific guards
remain separate. Existing historical duplicates are not rewritten. No-reference
payments and nonidentical records still need review; this is not bank verification.
Synthetic HTTP and concurrent distinct-operation regressions added. CI/deployment
pending. No new historical import or domain authority, no actual jobs, payments,
financial data or workbook writes. Recovery snapshot and first bounded import
still require exact preview and owner approval.


### 2026-11-27 — exact receipt guard deployed; uncertain browser-save retry

PR #339 exact head 083f3a18e0ba6a1782f4ab753f8f76f6bd7036f2 passed
Actions 46067425291 (127 + 719 Python tests and 19 JavaScript tests).
Squash merged as bd6dc2dddc672a9bbe2136f84ca2143d01f2a5b0.
Railway deployment 00dbbb59-78f8-41b9-8b0e-b2ce8c1f2711 SUCCESS at
21:58:35 UTC; original /data 1024 MB volume attached, no pending work.
Workbook metadata confirms 48 tabs, read only. Synthetic owner/customer quote,
appointment handoff and account isolation, job timer pause and device sleep
regressions passed. Direct production /book and /hq/timer still fail DNS from
the development environment. Current Kia identity and authenticated acceptance
remain unverified.

Next proposed slice: keep an identical allocation ID and operation token in
memory if a browser save has an uncertain response, including a lost response
after successful server commit and no-reference claims. Lock edits while
outcome unknown; retry same request; distinguish confirmed save with failed
refresh and require reload instead of resubmission. No personal information is
persisted in browser storage; cross-page/restart recovery still requires
checking saved entries before retrying. Synthetic JS and SQLite replay tests
added; CI/deployment pending. Owner-reported entries remain unverified; no
new domain authority, historical data import, payment or workbook writes.
Next: actual source-evidence matching and approval-gated recovery/import.


### 2026-11-27 — uncertain allocation retry deployed; full-ledger private search

PR #340 exact head ad447d4f43b205722769072bac88bc106dfe247b passed Actions
46073801911 (127 + 720 Python tests, 22 JavaScript tests). Squash merged as
ebebcf267042496340e2640cbaa5b675e98f0e1d. Railway deployment
cf05e27e-2c81-4c29-b706-f84189306add SUCCESS at 23:04:24 UTC; existing
1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 mounted, no staged
infrastructure changes in environment inventory. Workbook metadata remains
48 tabs, Monzo Live Feed A7:U7 schema confirmed read-only. Synthetic timer
server-time, breaks, multi-day replay, saved correction and customer-to-HQ
quote/vehicle/product review and isolation tests passed. Direct production
/book, /hq/timer and allocation page still fail DNS in this environment.
No confirmed identity for current Kia, authenticated acceptance or actual
snapshot/import approval; no new domain authority.

Next proposed slice: owner-only private search across all native invoices,
allocation references and IDs before display limits, including older entries.
Search uses POST + CSRF + no-store, not a URL containing customer names or
references. Full invoice totals are calculated across every active reported
allocation, independent of filtered display; matching history and bounded
results are labelled. Search preserves unresolved saves and prevents
discarding an unsaved edit. Older entries remain editable with existing
revision and reversal guards. Synthetic fixture tests cover older record
lookup outside the recent 500/200 limits, literal wildcard handling,
security, full totals and persisted edit. CI/deployment pending.
Reported claims remain unverified, no actual finance record, booking,
external message, payment, workbook or historical import performed.
Next: actual source-evidence reconciliation, bounded historical approval and
off-volume recovery; customer authenticated acceptance still open.


### 2026-11-28 — payment search deployed; direct provider evidence review

PR #341 head b306efc40b1e11d5f27b3ff9e91b9d8f75424886 passed Actions
46080506350 (127 + 721 Python tests, 22 JavaScript tests). Squash merged as
7ffc1e1b6ee1eeece7f5bf9f0cde913e465b7446; Railway deployment
bc182098-9e34-40c5-93d8-f1be616b96a2 SUCCESS 00:02:00 UTC. Railway inventory
retains the existing 1024 MB /data volume and no staged infrastructure changes.
Read-only workbook metadata returned all 48 tabs and Monzo Live Feed A7:U7
headers. Customer quote/appointment handoff and account isolation tests passed.
No new domain authority or live historical import; authenticated UI, current
Kia identity and independent recovery snapshot approval remain outstanding.

Next slice: direct navigation from any saved card allocation to its exact
provider recognition and fee review, including records beyond recent display
limits. Filter all local candidate/recognition/fee/history queries by the exact
opaque allocation ID before limits, retain focus after save or withdrawal,
and keep owner-only access, CSRF and live provider preview/approval guards.
Opening the focused page makes no provider requests. No bank-settlement or
new cash claim. Synthetic route assertions added; CI and deployment pending.
No live business records or workbook cells modified. Next: evidence-based
settlement and bounded historical approval; authenticated customer acceptance.


### 2026-11-28 — provider review deployed; exact settlement proposals

PR #342 exact head 047a9ce07aaea41449b7342b5e8f5195b8ecba1c passed
Actions 46085783618 (127 + 721 Python tests, 22 JavaScript tests). Squash
merged as f061361c3f8f5540a6730321f550409e9d3597fb; Railway deployment
53181b2f-7f59-44a3-b2b6-ffc918da6e48 SUCCESS 01:05:54 UTC.
Environment inventory before merge retained original 1024 MB /data volume
and no pending changes; read-only workbook metadata returned all 48 tabs.
No actual job, timer, financial record, payment, booking or historical
import performed; no new domain authority.

Next slice: direct owner-only single-payment settlement proposal navigation
from any saved card allocation; scope retained proposal history by opaque
allocation ID before the 50-event display cap; preserve focus after approval
and withdrawal. Independent withdrawal tokens per active proposal. Opening
a focused review does not call the source or provider; original explicit
approval, source evidence digest, replay and conflict protections remain.
Reject a documented combined fee total below the subtotal of already known
non-negative provider fees, even if other member fees are missing. Synthetic
HTTP and fee evidence regression assertions added. CI/deployment pending.
Settlement proposals remain unverified, never bank cash or a new receipt.
Authenticated customer and workshop acceptance, current Kia canonical ID,
first bounded import and independent recovery snapshot remain outstanding.


### 2026-11-28 — settlement focus deployed; active combined settlement queue

PR #343 exact head 48da88a3a38f73074e98c569315ef0dac07214b9 passed
Actions 46091441785 (127 + 721 Python tests, 22 JavaScript tests). Squash
merged as 9d522d5d7d0bc3fa62be53e55d00f9bf5b9c083a; Railway deployment
255f57d9-0a73-4f8c-a7bb-70b9429b4343 SUCCESS 01:58:30 UTC. Runtime logs
confirmed worker and private timer scanner startup. Environment inventory
retained the 1024 MB /data mount; read-only workbook metadata returned 48 tabs.
No actual historical import, recovery snapshot or domain authority established.

This slice adds owner-only active combined Square settlement proposal queue
and cursor-paged history beyond 50 events, using only local retained records
on GET. Older active proposals remain withdrawable even after later unrelated
history. Replaying an original single or combined save after explicit
withdrawal now returns a conflict rather than false success; new preview
and operation required. Synthetic HTTP regression assertions cover the
older active record, pagination, authorization, source isolation and replay.
CI and deployment pending for this slice. No new cash/receipt verification,
real job, working time, financial record, booking or Sheets mutation.
Authenticated production acceptance, current Kia identity, independent
recovery snapshot and exact bounded import approval remain unverified.

### 2026-11-28 — active settlement queue deployed; editable timer allowance removal

PR #344 initially failed Actions 46095795167: the synthetic withdrawal test
selected an arbitrary history row after inserting unrelated events. Scoped
the fixture lookup by exact source and proposed state; no production
validation weakened. Corrected exact head cbf35bc13cf0499ce51122c18f4d865fd1f844a0
passed Actions 46100667361 (127 + 721 Python tests, 22 JavaScript tests).
Squash merge 8f1e88b65ad02b759f4170ac7987280c728cee16 deployed to Railway
78479524-e989-40c9-b5fd-30599fb911ae SUCCESS at 03:00:33 UTC.
Read-only workbook inventory still 48 tabs; Jobs and Monzo schema checked.
Synthetic customer request, quote/appointment handoff, account isolation,
multi-day timer and cross-device tests passed. Direct /book and /hq/timer
HTTP probes failed DNS; authenticated owner acceptance is not established.

Next slice: explicitly clear a mistaken active timer estimate to unknown,
with a required correction reason, optimistic session revision and replay
guard. Running and paused sessions retain their original clock, accumulated
time and breaks, original workshop plan, actual cost and customer price.
Existing alerts become historical; no new allowance alerts while unknown.
Owner-only existing CSRF-protected route; no new external requests.
Synthetic HTTP regression covers running/paused clears, invalid reason,
CSRF, reload, replay, alert history and re-entering an estimate.
CI/deployment pending. No real job/financial record, booking, or workbook
mutation, snapshot or historical migration; no domain authority change.
Next: evidence-based bank reconciliation and owner-approved bounded import.


### 2026-11-28 — audited allowance deployed; unfinished timer recovery pagination

PR #345 exact head c1cb883cc2f5f7916c87e7df61542bfec7ebae14 passed
Actions 46100841083 (127 + 722 Python tests, 22 JavaScript tests).
Squash merge 1bd3f0c30d696dcfd9794b659ffdfa766c0b8196 deployed to Railway
a3569a5c-41c5-4485-9271-66d037841d6d SUCCESS at 03:02:29 UTC.
Read-only environment inventory verified original 1024 MB /data volume
540528d1-3953-4737-9d92-3c861575c5d4, no staged changes; runtime worker
startup confirmed. Workbook metadata still 48 tabs, Jobs title row and
Monzo Live Feed A7:U7 schema read without modification. No open PRs at
start of run.

This slice exposes independent unfinished timer recovery pages on the
existing owner-only /hq/timer screen. Total count and page results use
the same database read transaction; running/review/paused ordering and
existing allowance calculations remain unchanged. Older unfinished
sessions can be found without knowing the customer, vehicle or job ID.
Navigation preserves the current job search and does not start, resume
or post labour; results remain no-store. Synthetic HTTP regression
covers 51 paused sessions, exact older record recovery, independent
search, out-of-range and malformed offsets, and unchanged persisted
timer/ledger state. CI and deployment pending for this slice.
No actual job, working time, price, payment, customer request, booking,
workbook or domain authority changes. Authenticated production acceptance,
current Kia identity, independent recovery snapshot and bounded historical
import remain outstanding. Next: verified settlement reconciliation and
approval-gated reversible import, alongside customer acceptance.


### 2026-11-28 — unfinished timer recovery deployed; active Monzo invoice candidate queue

PR #346 exact head 591af73074f990586a3b534247541c17ca4b859d passed
Actions 46105629636 (127 + 723 Python tests, 22 JavaScript tests).
Squash merge 5b62aa4c46eea0393b30aadb9af6e4a6b36788a1 deployed on
Railway b7f67806-7a14-4b94-a12e-b83d7498ee9d SUCCESS at 05:05:50 UTC.
Read-only Railway inventory confirmed original 1024 MB /data volume
540528d1-3953-4737-9d92-3c861575c5d4 and no pending changes. Workbook
metadata still contains 48 tabs; Jobs and Monzo Live Feed headings read
without modification. CI includes customer-to-HQ request/quote and
appointment handoff and account isolation regression; authenticated
production acceptance is not established by this evidence.

New slice: owner-only active Monzo invoice candidate queue, 50 per page,
available directly from the existing match screen without a new Sheets
read. Latest status per source/invoice pair excludes withdrawn or consumed
proposals; full count and list share one read transaction. Open a saved
source to use existing withdrawal or evidence-gated report workflow.
Candidates remain private proposals and do not establish receipts or
bank cash. Synthetic coverage exercises >50 candidates, older recovery,
withdrawal, auth, malformed offsets, no source calls and unchanged
financial records. CI and deployment pending. No production data import,
recovery snapshot, domain authority change or customer/financial record
mutation. Next: independently evidenced receipt/settlement matching and
bounded owner-approved historical imports; owner browser acceptance and
current Kia identity remain outstanding.


### 2026-11-28 — Monzo active candidate queue deployed; reversal-aware retry and history

PR #347 exact head 2f8c63d633b7fac0bbccc12410811064621c9572 passed
Actions 46110590624 (127 + 724 Python tests; 22 JavaScript tests).
Squash merge 242a945b7c2da2d58bd337ff66bd85981597a384 deployed on
Railway 608a4db9-cc33-4d24-aa1a-72872e86f687 SUCCESS at 06:04:52 UTC.
Read-only inventory confirmed original 1024 MB /data mount, no pending
environment changes, 48 workbook tabs and Monzo Live Feed schema.
Synthetic customer-to-HQ quote review, customer account isolation,
persistent timer breaks/reload and multi-day regression passed.

New slice: Monzo saved candidate submission replay now requires the
original candidate to remain active; replay of an owner-reported allocation
after reversal is rejected rather than showing stale success. Existing
active retries remain idempotent and withdrawals retain their history.
The owner source view lists the latest 100 reversed linked allocations
separately from active reported amounts, with evidence reference and
ledger navigation. No new bank verification or cash entries.
Synthetic route regression tests extend existing withdrawal, reversal,
idempotency and ledger assertions. CI and deployment pending.
No live financial/job/customer data or workbook mutation, no domain
authority changes. Independent recovery snapshot, bounded import approval,
authenticated production acceptance and current Kia identity remain open.
Next: evidence-backed reconciliation and reversible historical import.


### 2026-11-28 — Monzo reversal guards deployed; cross-device timer review recovery

PR #348 exact head 1594ebb5211ec893612c2e46d75736d6e7467bde passed
Actions 46115002566 (127 + 724 Python tests and 22 JavaScript tests).
Squash merge 36cbee316251944a63e650ee16ca4de8f13b7e10 deployed to
Railway c409b584-a71c-4aef-b467-5bd2b66486b2 SUCCESS, updated
07:03:33 UTC. Existing 1024 MB /data volume retained, no staged changes.
Read-only inventory reconfirmed 48 workbook tabs, Jobs title and Monzo
Live Feed headings. No bank verification or historical authority change.

New slice: when a stale manual time form is submitted after another
owner device finishes a persistent timer, return an explicit conflict
and a fresh review form bound to the actual finished session. Do not
reuse the old activity, rate, minutes or note. Nothing is posted until
the owner reviews and submits again. Error page is no-store. Added
synthetic HTTP regression for conflict, exact measured minutes, explicit
save and replay without duplicate labour. CI and production deployment
pending for this slice. Owner browser acceptance and current Kia identity
remain unverified. No actual job, financial, customer, booking, workbook
or authentication mutation. Independent backup and exact bounded import
approval remain outstanding; next priority is reversible historical
execution and independently evidenced bank reconciliation.


### 2026-11-28 — Cross-device recovery deployed; obsolete labour form handling

PR #349 head c53c946595694ac33380f0a32abbf5a5eb4afd84 passed Actions
46119496859 (127 + 725 Python tests and 22 JavaScript tests). Squash merge
02deaf9bdb90f42f982dba547898721a79908571 deployed to Railway
 d44c35b8-ad49-40b5-8fce-dd50ca6c08ad SUCCESS at 08:01:31 UTC; original
1024 MB /data volume attached and worker boot logged. Read-only metadata
returned all 48 workbook tabs and Jobs header. Synthetic customer request,
quote approval, appointment approval and isolation tests passed. Direct
production /book and /hq/timer checks failed DNS; owner acceptance and Kia
identity remain unverified.

New slice: replay of a corrected or reversed labour entry no longer reports
a new successful save. Changed details on an already-used operation or an
obsolete discarded timer require a fresh ledger review with a clear warning;
no stale form is automatically repurposed as a fresh manual time entry.
Exact replay of an active saved posting remains idempotent. Synthetic HTTP
tests cover correction, reversal, discard, and unchanged measured evidence.
CI and deployment pending. No historical authority changes, live record
writes or workbook edits. Independent recovery and first bounded import
approval remain open; next focus reversible historical execution and finance
settlement evidence.

PR #350 initial Actions 46123940290 failed two HTTP regressions: changed
operation replay returned redirect instead of the existing 409 contract,
and the discarded-session fixture omitted owner identity. Corrected the
route to return a no-store 409 with a fresh operation and blank manual
fields (or exact current review minutes), preserving the existing stale
submission contract; corrected fixture to supply owner identity. No weakened
validation. Exact corrected head CI and deployment pending. Railway
inventory at this iteration confirms original 1024 MB /data mount and no
staged infrastructure changes; workbook metadata still 48 tabs, read only.


### 2026-11-28 — obsolete labour replay protection deployed; older labour editor

PR #350 exact corrected head d78d128afdc31788f5261424c45646aefa8cc758
passed Actions 46128350903 (127 + 727 Python tests, 22 JavaScript tests).
Squash merge 3adee6e56558a9c820a80a426eb09dda56dfec35 deployed to Railway
5bdf575b-a4c2-4b8c-85f2-52b70f581c19 SUCCESS at 10:01:17 UTC. Runtime
volume mount, worker startup and private timer alert scanner observed.
Environment inventory before merge: original 1024 MB /data volume
540528d1-3953-4737-9d92-3c861575c5d4, no staged changes. Read-only
workbook metadata returned 48 tabs. No actual migration or backup approval.

New slice: existing owner-only time ledger can page past its original
100-entry display limit, retaining full active totals across all history.
Each page carries current canonical revision and existing correction and
reversal forms; older active entries can now be corrected without guessing
their IDs. Counts and history share a SQLite read transaction; invalid
offsets are rejected and oversized valid pages clamp to the last page.
Synthetic HTTP regression covers 101 entries, older entry correction,
full totals, unknown evidence semantics preserved, auth and no-store.
CI and deployment of the new slice pending. No live labour, customer,
job, finance, booking, workbook or infrastructure records changed.
Historical authority, independent recovery, current Kia identity and
authenticated production acceptance remain unverified. Next priority:
bounded reversible historical import and verified bank settlement.


### 2026-11-28 — older labour editing deployed; atomic material cost correction

PR #351 exact head bed037b597a6b3b05c61b84be5023e73b0cf8dc5 passed
Actions 46133240834 (127 + 728 Python tests, 22 JavaScript tests).
Squash merged as e78adf6fbc03eb95e648a5200845fb752bd4828e.
Railway deployment 7adb8dd9-c65d-4dc4-b4da-023c51cd40b9 SUCCESS at
11:04:51 UTC; original 1024 MB /data volume mounted, no pending changes.
Workbook metadata confirms 48 tabs and Monzo Live Feed header read-only.
Customer-to-HQ quote conversion, appointment approval and isolation tests
passed, as did older labour correction through owner HTTP routes.

New slice: owner can correct actual allocated material cost without
re-entering measured quantities. A single SQLite transaction reverses
and replaces an active entry, links original and replacement, records a
required reason, advances the shared job revision and preserves the
original material, quantity, unit, source note and customer price.
Blank cost explicitly means unknown; verified zero remains zero.
Replay of an active correction is idempotent; superseded material
submissions cannot restore old costs. Archived jobs are locked for edits.
Added synthetic owner HTTP regression including customer-price invariance,
CSRF, unknown/known transitions, stale forms and audit evidence.
CI and deployment pending for this slice. No actual customer, payment,
job, working hours, booking, stock or workbook modification.
No newly reconciled domain or authority; actual recovery snapshot and
bounded import need exact owner approval. Authenticated owner/customer
production acceptance and current Kia canonical ID remain unverified.
Next: reversible import execution and independent receipt reconciliation.


### 2026-11-28 — material cost correction deployed; older usage editing

PR #352 exact head 9a93beb7e2f4400fe61341994ce0e75a42086765 passed
Actions 46138261893 (127 + 729 Python tests and 22 JavaScript tests).
Squash merged as 67bf98029e020b82ca51b39a13443e90d2f43105.
Railway deployment 1a51d843-1bcb-492f-b69d-d3fa8b4903df SUCCESS at
12:07:32 UTC. Owner HTTP material correction, customer-to-HQ quotation
conversion, appointment handoff and account isolation passed synthetic CI.
Workbook metadata read-only confirms 48 tabs; no workbook writes.

New owner UI slice: material usage history now has validated bounded pages
with correction and reversal controls on older entries. Totals include all
active entries regardless of page; unknown costs and original quantities
remain distinct. Added synthetic 101-entry HTTP regression for old cost
correction, authorization, invalid offsets, full totals and audit retention.
CI and deployment pending for this slice. No live business record writes.
Historical reconciliation/authority unchanged. Independent recovery,
exact import approval, canonical Kia match and authenticated production
browser acceptance remain unverified. Next: reversible historical import
execution and independently evidenced bank reconciliation.


### 2026-11-28 — material history deployed; independent recovery entry point

PR #353 exact head 4adc2c8d920d44464a152ac5c6585bd7d73c20ec passed
Actions 46143168700 (127 + 730 Python tests, 22 JavaScript tests).
Squash merged as 408695d789d6fda3edfc40949a2b47bcb10a5d2f.
Railway deployment 78151aa2-63d1-456e-99a3-d62db857ac4a SUCCESS
at 12:58:31 UTC. Original 1024 MB /data volume confirmed attached
before merge; all 48 workbook tabs and Customers A4:AF4 confirmed read-only.
No live canonical data or actual backup was accessed or written.

Owner priority now shifts to finishing full workflows. See
[hq-unfinished-work-backlog.md](hq-unfinished-work-backlog.md) for
the actionable cross-domain checklist and evidence requirements.
The existing backup/export controls previously required a staged Jobs
mapping. Proposed standalone owner-only /hq/migration/recovery UI
makes private snapshot creation, isolated restore check, persisted snapshot
list and encrypted download accessible without Sheets or a staged job.
The existing bounded snapshot and encryption implementation is reused.
Explicit confirmation, CSRF, idempotent operation replay, no-store and
synthetic owner HTTP/export tests included. CI/deployment pending.
No actual snapshot, off-volume transfer, live restore, or import authorised.
Next: independently retained and verified owner recovery copy, exact bounded
customer manifest, and independently evidenced financial reconciliation;
authenticated owner/customer acceptance and current Kia identity remain open.

### 2026-11-28 — independent recovery deployed; native monthly target progress

PR #354 exact head 2bdf8267d05bf84aa06fd8f0d7587646cc0b2e8f passed
Actions 46147434961 (127 + 731 Python tests and 22 JavaScript tests).
Squash merge 3342d6f652c1a544c8f3f3118730813186251133 deployed on
Railway e8f22066-9120-4f53-80ee-70ef9dda0c1f SUCCESS at 13:58:51 UTC.
Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4
attached; runtime mount and worker startup logged, no staged changes.
Read-only workbook metadata and Jobs/Monzo headings rechecked. Owner-only
synthetic backup save/reload/replay/export/isolated decryption and customer
request/quote conversion/appointment approval/isolation tests passed.
Owner can open /hq/migration/recovery independently of Sheets or Jobs.
No real backup, independent retention, offline verification, or import
was executed by development. Actual recovery and exact bounded manifest
approval remain owner gates; no historical authority change.

New finance slice: native current-month target scenario uses the latest
saved owner target and active reviewed manual customer inflows less explicit
customer refunds, including saved classification splits once, excluding
future entries, transfers and funding. Pending/ambiguous classifications
withhold the recorded-only gap and rounded-up calendar daily requirement;
missing evidence remains unavailable. Planned current-month and earlier
overdue commitments and owner-reported paid bills stay separate. No blending
with invoice totals, provider receipts, Sheets, profit or bank balance. The
existing native editing flows are linked; no new financial writes on viewing.
Synthetic tests cover the actual owner HTTP save/reload flow and arithmetic.
CI, deployment and owner acceptance of this slice pending. Full formula
parity, independent bank reconciliation and actual historical import remain
open. No actual jobs, financial records, customer records, bookings, workbook
cells or authentication settings changed by development.

## 28 November — native monthly target deployment and statement evidence register

PR #355 exact head 02836d6323386936ef24b2c173fcde75789845ac passed Actions [46152469794](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46152469794) (127 root + 733 integration Python tests and 22 JS tests), merged as 4e9f081a8d937b274d9dbed3a3a655ab3a79ee31. Railway deployment cff1d273-373e-49f9-89cb-4b6901a64185 reported SUCCESS at 14:58:27 UTC. Original 1024 MB /data volume remained attached. Workbook metadata again listed 48 tabs, read-only. Customer-to-HQ quote approval, itemisation and isolation regression passed. Owner browser acceptance not established.

This branch adds a private Finance Command Centre > Transactions & reconciliation > Review and save bank statement evidence workflow. An explicitly mapped GBP Monzo CSV (up to 500 rows), exact account/period and opening/closing balances yield an exact manifest; arithmetic mismatch, duplicates, period overlaps, changed approval and conflicting historical transaction values block saving. An explicit owner confirmation is required to retain mapped evidence; exact repeat is idempotent and withdrawal retains history. Original raw CSV is not retained; its digest and mapped signed amounts, references and timestamps are retained. This is owner-supplied evidence only, not independent bank verification, canonical cash import, customer allocation, bank balance, income or settlement. No source or live record was saved by development. Synthetic regression and deployment of this branch pending. Next: separately authenticated bank evidence, exact allocation and statement-to-native reconciliation, with explicit owner approval. Historical imports and off-volume recovery remain unapproved; no domain cutover.


### 2026-11-28 — retained statement evidence deployed; continuity review

PR #356 exact head 603702ff4b6a389f0bf68b9826880dea1d95d44b passed Actions [46157519494](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46157519494), including 736 integration Python tests and 22 JS tests. Squash merge 4f8d09c2f317bc5853277d55b1665962e408fffb deployed on Railway bfa263a0-2f03-44f7-b0b6-0734308ca13f SUCCESS at 15:58:33 UTC. Read-only environment inventory before merge confirmed original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 and no staged changes. Workbook metadata still 48 tabs; Monzo Live Feed A7:U7 headings rechecked read-only. CI customer-to-HQ request, quotation, order/deposit and isolation regression passed. Authenticated production UI acceptance remains unverified.

New finance reconciliation slice: retained statement review opens previously saved exact transaction IDs, signed pence and timestamps without re-upload, reconstructs canonical evidence and verifies the retained manifest, count, digest and rollforward against stored values before showing them. For the same account, adjacent active periods identify missing calendar coverage and opening/closing discrepancies separately; withdrawn records are excluded from continuity but remain inspectable. Missing/corrupt evidence is not treated as zero. The new owner-only no-store detail screen and synthetic HTTP tests are pending CI/deployment. This is arithmetic and retained evidence integrity only, never independent bank authentication, payment allocation, bank balance, or canonical reconciliation. No live statement or historical import executed. Independent recovery custody and exact import approval remain owner gates. Next: independently authenticated bank evidence and canonical settlement matching; parallel customer acceptance and other incomplete workflows. No domain cutover.


## 28 November — deployed statement continuity and durable payout evidence links

PR #357 exact reviewed head b4c815e3ba5f1ab9fce4f171383053e1722ba371 passed Actions [46162729557](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46162729557) (737 integration Python tests, 22 JS tests; dependency and syntax checks green). Squash merged as 65a99b0e9d626ca94a20ed3356f1c52e4c903093; Railway 323d64b9-c81e-4ea6-99d5-ffd5f41f6bf4 reported SUCCESS at 17:00:40 UTC. Before merge the original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 was attached and no staged changes existed. Read-only workbook inventory again listed 48 tabs; Monzo A7:U7 headings checked. CI includes synthetic customer request to native job conversion, approved quote and customer isolation, vehicle linking, product approval and deposit visibility. Authenticated production acceptance and actual SQLite contents were not accessed.

New proposed owner UI slice: a retained positive statement transaction can be explicitly linked to one existing active single/combined Square or DNA settlement proposal if exact ID, signed net pence, UK date and retained proposal digest agree. The same SQLite write transaction revalidates statement integrity and exact proposal before approval; append-only link and withdrawal history, replay and duplicate guards, CSRF and owner auth, stale/withdrawn evidence indication. No provider requests, new cash entries, payment allocations, invoice balance or customer status change. This is agreement between retained evidence sets, not independent authentication of either source. Direct bank/provider consent, authoritative settlement, actual source reconciliation, first bounded import and independent encrypted retention remain outstanding. Synthetic route test and CI/deployment of this slice pending. No actual business record changed by development.


## 28 November — settlement link deployed; customer correction feedback

PR #358 exact head 8ff239a03c29d50da8795624e20c2578350a95cc passed Actions [46168348159](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46168348159), including dependency, syntax, integration/regression and app-update steps. Squash merged as 69a6c1aa43feefcc963f2576e1a555cfa8b9cceb; Railway deployment 6a3df2c5-2173-4069-b0ec-9a34faf58a2f SUCCESS at 18:06:31 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 remained mounted before and after merge, no staged changes. Workbook inventory 48 tabs and Monzo A7:U7 headings rechecked read-only. Retained statement-to-payout proposal linking is deployed, not independently bank authenticated or allocated. No actual reconciliation or historical cutover.

Customer profile correction requests previously vanished from the customer UI after owner resolution/decline. This branch completes the decision feedback loop: the authenticated profile returns its own last 50 completed requests and review dates in the same SQLite read transaction as canonical details and pending requests; it distinguishes historical resolution from current details and decline from an applied change. All profile render paths include feedback. Synthetic HTTP regression exercises owner decisions, customer reload, a second authenticated customer, validation errors and unchanged canonical registration. Existing owner edit/approval controls, customer auth and no-store headers preserved. CI, deployment and owner/customer browser acceptance of this slice pending; no actual profile corrections, bookings, payments or workbook writes executed. Recovery custody, first exact historical import approval, provider authentication and financial reconciliation remain open. Next: canonical approved import where authorised, remaining native finance and customer workflows without repeated refinements.


## 28 November — customer correction feedback deployed; creditor evidence timeline

PR #359 exact head 29874db2d179e4c7336b29e847c1fe046a5c46b6 passed [Actions 46174160824](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46174160824), with dependency, syntax, integration/regression and app-update steps successful. Squash merge aa69c898fb1b6d4b917d985b1a05dac95476db22 deployed on Railway e8f2cbae-24f9-4f4f-b0df-b118a9200483 SUCCESS at 19:04:48 UTC. Existing 1024 MB /data volume remained attached, workbook inventory 48 tabs and Monzo A7:U7 headings rechecked read-only. Customer correction decisions are deployed; authenticated production acceptance remains outstanding.

The native creditor case register previously had a current notes field and case-revision snapshots, but no dedicated chronological correspondence and document-reference register. This branch implements owner-only per-case evidence entries for received/reported-sent correspondence, received documents, reported calls and owner reviews; append-only correction links preserve original records. Explicit confirmation, case revision checks, CSRF, scoped correction validation, idempotency and archived-case locking are covered by synthetic HTTP regression. Entries are owner-reported evidence references and summaries, not document storage, legal conclusions, external communications, verified payments or case status changes. No actual creditor record or workbook cell was edited. CI, deployment and owner acceptance of this branch remain pending. Actual encrypted recovery custody, exact historical import approval, authenticated bank evidence and customer/owner browser acceptance remain unresolved. No historical domain cutover.


## 28 November — creditor evidence deployed; independent recovery verification command

PR #360 exact head 4a9965282d4cbd21a139aae50e7745921b77bc20 passed [Actions 46179381955](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46179381955), including dependency, syntax, integration/regression and app-update checks. Squash merged as 4faec5468b2d08c9d3c6f5ed74ebbb2500f42163. Railway deployment 729c7eb3-6802-4388-9265-1aa65fe5fb0a reported SUCCESS at 20:07:35 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 confirmed mounted before merge, no staged changes; workbook metadata confirmed all 48 tabs read-only. PR #353 already merged; no open PRs remained after #360. No actual creditor case evidence or workbook record written. Customer profile decision feedback remains deployed from #359; authenticated owner/customer acceptance remains unverified.

New recovery slice: the existing offline decryption helper previously required custom Python snippets and imported POSIX-only fcntl even for offline reads, blocking a normal Windows Python installation. Move the unchanged server lock import into snapshot creation, and provide a standalone local verifier with bounded file reads, masked passphrase prompt, authenticated decryption and SQLite integrity/foreign-key checks in memory, generic failure output and encrypted-file SHA-256 on success. Synthetic tests cover encrypted key success, wrong/empty password, tampered envelope, read size limits and unchanged original files with no plaintext output. CI and actual Windows-device acceptance pending. No new live backup, download, private key, restore or historical import authorised.

On a trusted computer with Python 3.12, compatible SQLite deserialize support and the cryptography dependency installed, use the checked-out verified repository version. Run:

```sh
python verify_hq_recovery.py tommy-tints-hq-recovery.tthq recovery-private.pem
```

The passphrase is prompted locally, never supplied as an argument. Retain the encrypted file separately from its encrypted private key and record the successful verification output and ciphertext digest privately. Do not send the private key or passphrase to HQ, GitHub, chat or Railway. A successful synthetic test is not evidence of an actual production backup; this tool checks only the canonical SQLite snapshot, not all application files or full disaster recovery. First exact bounded historical customer import, independent bank evidence, real payment allocation and owner/customer browser acceptance remain open. No historical authority change.


## 28 November — portable recovery deployed; provisional maintenance change requests

PR #361 exact head 661bb6c2f4954130e71e7358bd4728a0a3bec5b0 passed [Actions 46184832652](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46184832652), including dependency, syntax, integration/regression and app-update checks. Squash merge 30c0e5c42a3aaf774bb64c77b9d1b1d68a1a1aba; Railway deployment 972ba9d0-dd4a-4f8b-ab5f-7d36b014eb3c SUCCESS at 21:04:06 UTC. Original 1024 MB /data volume confirmed before merge; read-only workbook metadata 48 tabs. Offline verifier code is merged/deployed, not actual Windows-device acceptance or independent recovery custody.

Customer maintenance visits previously had no direct customer change-request path. This branch adds customer-scoped request/withdrawal for explicitly shared future provisional planned native visits and a private owner review/history page. Owner approval is explicit, revision-checked and atomic with canonical visit date/time edit and audit; duplicate requests, other customer/hidden visits, stale revisions and coincident native start times are rejected. The customer sees decision and current visit separately. No confirmed appointment, Google/Square booking, package allowance, fee, receipt, external message or real record changes; complete diary and travel availability must be reviewed separately. Synthetic route and storage regressions added, CI/deployment and authenticated acceptance pending. No historical domain authority change. First bounded import, independent bank evidence and verified allocation remain blocked on real recovery/manifest approval and provider evidence respectively. Next: complete customer/maintenance acceptance, outstanding finance and operational workflows.


## 28 November — provisional maintenance rescheduling deployed; native staff/work allocation

PR #362 exact head faefb8b6bb916685acc468d4798078415c8a1002 passed [Actions 46189831079](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46189831079), including dependency, syntax, integration/regression and app-update checks. Squash merge 2c94bfe3b5c2fe84ba9007f03bd4dbd49afd1569; Railway deployment ea881b0c-8194-46e2-9b0e-2477fefd2cf5 reported SUCCESS at 22:04:52 UTC. The original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 was verified attached before and after merge; no staged changes. PR #353 confirmed merged. Read-only workbook metadata confirmed 48 tabs. Customer change requests, owner decision, canonical provisional visit edit and isolation are covered by CI; full diary/travel availability and authenticated device acceptance remain open.

The native staff/work allocation requirement had no dedicated registered staff workspace in app/native work routes. Proposed owner-only /hq/staff and /hq/work/<work_id>/allocation now support display-name staff creation, rename, archive/restore, open-job lead selection and reassignment/clearing with stable canonical work IDs, separate allocation revision, exact operation replay and persistent private event history. Archive is blocked while the staff member leads an open unarchived job; existing history is retained. Jobs, prices, actual hours, wages, payment and confirmed bookings are not edited. This is planned single-lead allocation only, not staff accounts, employment records, actual attendance, multi-person schedules, availability or payroll. New synthetic HTTP tests and deployment pending. No actual staff, job, customer, finance or workbook record modified. Independent recovery custody, exact owner-approved migration manifest, provider evidence and full authenticated acceptance remain outstanding; no historical domain authority change.


## 28 November — native staff allocation deployed; workshop material stock and purchasing

PR #363 exact head 16e35277488e7bc4e164208da54bc76db4ad2cf0 passed [Actions 46195116423](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46195116423), with dependency, syntax, integration/regression and app-update checks successful; job log confirms 746 integration Python tests and 22 JavaScript tests, including staff lifecycle and customer appointment, quote and maintenance isolation. Squash merge 9e08cad3c6df7d0718f5f2df2aabbd47f22b89db deployed on Railway e89d3511-ae61-42d8-8cb5-21c0d2b205b0 SUCCESS at 23:02:04 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 verified attached before and after; no staged changes. PR #353 confirmed merged; no open PRs found after #363. Read-only metadata confirms 48 workbook tabs. Staff display-name directory and planned single job lead allocation available at /hq/staff; actual hours, staff availability, multi-person planning and payroll remain separate.

Existing Cost Library is service-cost assumptions and existing shop stock is for products. New proposed private /hq/workshop-stock closes a distinct workshop physical-material record-keeping gap: create material with explicitly counted opening quantity and fixed unit, rename, record received purchases (optional reported total cost, unique reference per item), usage optionally linked to exact existing canonical job, waste, physical stocktake, reverse latest quantity movement with reason, and archive/restore empty items. Exact thousandth-unit quantities and penny costs, no negative balances, revision checks, idempotent operations, explicit owner consent, no-store and immutable movement history. Synthetic owner HTTP lifecycle test added. No supplier order, invoice, cash/payment, job cost, historical stock import or external communication is created. Usage link is not a costing posting; physical count accuracy, inventory-to-job costing integration, older correction beyond a new physical count, valuation, actual purchasing/financial reconciliation and historical migration remain outstanding. CI/deployment and owner acceptance pending. No real records or Sheets cells modified. Actual encrypted backup retention and first precise import approval, independent bank/provider evidence and authenticated customer/owner acceptance remain the principal gates; do not declare a domain authoritative or add speculative timer refinements.


## 28 November — workshop stock deployed; combined job material usage

PR #364 exact head f6482cdfed31725b459717f0a3c7f25a0fa836c6 passed [Actions 46199803962](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46199803962), including dependency, syntax, integration/regression and app-update checks. Squash merge ac12dc852fd3c696f1c868ef03573e602acb90fa deployed on Railway 2085f655-5cec-4219-801a-6d00e91dafb6 SUCCESS at 23:58:17 UTC. Original 1024 MB /data volume confirmed attached before merge; workbook metadata listed 48 tabs read-only. PR #353 confirmed merged. Owner physical material stock and purchase register now deployed; actual physical count, purchase evidence and owner device acceptance unverified.

Proposed combined usage workflow explicitly records new measured stock consumption and its actual allocated job material cost (or unknown) in one SQLite transaction against an approved/in-progress native job. Stock and job revisions, operation replay, matching manual usage check, owner confirmation and coordinated reversal preserve both ledgers. Existing material cost corrections retain the stock link; direct material-only void of linked active entry is blocked. Stock-only usage remains available. Synthetic HTTP regression covers posting, replay, stale revisions, cost correction, reversal and unknown cost. No automatic purchase-price inference, stock valuation, creditor liability, bank payment or live record mutation. CI/deployment and owner acceptance of combined usage pending. Existing manual entries and historical stock still need reconciliation; closed-job corrections and broader inventory valuation remain outstanding. Historical import and financial authority unchanged. Customer Bookings unchanged in this slice; authenticated owner/customer acceptance remains unverified. Next: complete verified financial allocation and recovery/manifest gates, customer acceptance and remaining native workflows.


## 29 November — combined workshop costing deployed; job agreements and sign-off register

PR #365 exact head a632afeecda3e8f47192ff3312127f02cedc5760 passed [Actions 46204295504](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46204295504), including dependency, syntax, integration/regression and app-update checks. Squash merge e40922fd2259a6011a962f109cf491315860bd65 deployed on Railway a92acd85-1fdd-4fa2-a656-42ddb5504d0e SUCCESS at 01:03:06 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 confirmed before and after, no staged changes. PR #353 confirmed merged. Workbook metadata 48 tabs and Customer Agreements launcher A1:Q5 checked read-only. Combined usage and allocated job costing deployed; automatic purchase valuation and historical stock reconciliation remain open.

New proposed native agreement register: the workbook has a job-linked agreement and sign-off launcher, but the existing native customer work document route did not retain job agreement terms and separate sign-off evidence. Owner-only /hq/work/<work_id>/agreements linked from job document supports multiple agreements, draft terms/risk instructions, explicitly owner-reported sign-off date and original evidence reference for approved work, versioned corrections and archive/restore. Exact replay, stale/cross-job edits, CSRF and archived/cancelled work protection; changed signed terms must first be saved as draft. Synthetic HTTP regression added. No electronic signature, public acceptance, automatic agreement recommendation, original file storage, legal conclusion, sending, booking, price/payment update or live historical import. CI/deployment pending; owner acceptance and actual original evidence capture remain outstanding. Customer Bookings unchanged; electronic customer agreement approval and sharing require separate scope and authenticated acceptance. No real record or Sheets write. Next: exact owner-approved recovery/import, independently authenticated bank evidence and allocation, and customer workflow acceptance; no domain cutover.


## 29 November — agreement regression repair

Rechecked main and Railway before any merge: #353 closed/merged, #366 the only open PR, production remains #365 commit e40922fd2259a6011a962f109cf491315860bd65, deployment a92acd85-1fdd-4fa2-a656-42ddb5504d0e SUCCESS; original 1024 MB /data volume attached, no pending infrastructure changes. Workbook metadata confirmed 48 tabs read-only. #366 initial exact head 418dee7c failed [Actions 46209566418](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46209566418): 749 integration tests ran with one failure, agreement route returned 404 for a valid native job before CSRF validation. The ID regex had a double-escaped end anchor; corrected in d1199db103b2eb74219e392ac13cfdcb29395067 and extended HTTP coverage in 95182d6d7347b1a08fbb90a0d498879e9beb36c0 to assert valid authenticated GET, malformed ID and absent job. No weakening of authentication or expected CSRF result. Merge only after current exact-head regression passes, then verify production deployment; no claim of deployment for #366 before that evidence. Existing combined stock/job cost remains deployed, owner acceptance unverified. No new historical authority, no actual data writes. Next after closing #366: independent bank evidence and allocation, or complete customer agreement acceptance where independent of recovery approval. Recovery custody and exact bounded import manifest approval remain separate owner actions.


## 29 November — job agreement release verified; customer agreement response proposed

PR #353 and #366 independently confirmed merged; no open PRs at start. Main f87c05531532b8b8f66cc8bdf60618b937c32d6e matches Railway deployment e0cccbf0-ac03-4faa-a84b-bb63562c9791 SUCCESS at 02:01:20 UTC; original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached, no staged changes. [Actions 46213701153](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46213701153) job conclusion success. Workbook metadata enumerates 48 tabs read-only. Owner job agreements deployed, owner acceptance unverified.

Proposed customer vertical slice: owner explicitly reviews and publishes exact active draft title/terms for an approved or in-progress native job via /hq/work/<work_id>/agreement-publications. The linked authenticated customer sees only the publication in /customer/agreements, can accept or decline once, and owner can review dated response and withdraw without destroying history. Revision changes, archived or cancelled/ineligible work, withdrawal and changed customer relationship suppress customer visibility; customer revocation rechecked in the transaction. Exact replay and CSRF checks; no private evidence fields, internal costs or notes automatically exposed. Synthetic HTTP regression covers both decisions, account isolation, stale revisions, no automatic inheritance, withdrawals and unchanged job price/status. CI, deployment and actual device acceptance pending. Account response is not an electronic signature; original evidence storage and customer historical receipts remain separate. No actual job, customer, payment, booking, communications or workbook record changed. No historical domain cutover. Next: independent bank evidence and verified allocation, recovery and exact first import manifest, authenticated acceptance; no further timer refinements absent a demonstrated defect.


## 29 November — customer agreement acceptance deployed; native staff affordability

PR #367 exact head c841c31ec88e0ab9f3b2ab3c7c3ff43f5a99e481 passed [Actions 46218625018](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46218625018), including dependency, syntax, integration/regression and app-update steps. Squash merge a4abaf7a644c0115c9d3c13126ffeff86879bc1a deployed on Railway 20933bac-90b7-4562-8e98-10fcf648d01e SUCCESS at 04:03:15 UTC. PR #353 confirmed merged; only #367 open before merge. Original 1024 MB /data volume confirmed mounted before merge, no staged changes; workbook metadata enumerated 48 tabs read-only. Owner publication and linked-customer exact revision acknowledgement deployed, authenticated device acceptance not verified.

Staff Affordability worksheet A1:H25, A22:C42 and Cash Engine A9:I11 formulas inspected read-only. Existing native creditor/business scenario supplied a shared planning baseline but lacked the staff loaded-cost and added-revenue model. Proposed owner-only /hq/finance/staff-affordability saves explicit employee pay-band/hours/weeks, NI allowance, pension, other costs, contingency, extra sales assumptions and safety surplus in revisioned private records with immutable baseline revision/state and calculation history. Implements subset H7:H17 and B22:B29 using workbook 2026/27 assumptions, rounding cost upwards, contribution downwards, unknown break-even if denominator zero, and blocking cash-funded budget under critical owner dependency. No statutory eligibility check, contractor recommendation, cash verification, maximum-hours lookup, hiring decision, simultaneous commitment, payroll, historical import or live staff/finance mutation. Stale baseline and scenario rejection, owner auth, explicit confirmation, CSRF and replay tested in synthetic fixtures; CI and deployment pending. Direct bank evidence, full financial parity (including premises, director pay and remaining staff formulas), independent recovery custody, exact import approval and authenticated owner/customer acceptance remain outstanding. No historical domain cutover.


## 29 November — staff affordability release verified; premises replacement scenario

PR #368 exact head 35f7bae214e692c38ce10b89210b81b1506d267b passed [Actions 46223302645](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46223302645); dependency, syntax, integration/regression and app-update steps all succeeded. Squash merge 8d2f7c8f13776b1e25671b7e0ae8b928fa87141c deployed on Railway d6f34fd4-3e15-495d-b5e9-927be6cd1b88 SUCCESS at 05:01:28 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 confirmed before and after; no staged changes. PR #353 confirmed merged, #368 only open before merge. All 48 workbook tabs enumerated read-only. Staff scenario deployed; actual saved owner inputs and device acceptance not verified.

Premises Affordability A1:H35 inspected read-only (B13, B16:B26, F5:F13). Proposed native /hq/finance/premises-affordability saves a replacement occupancy scenario against the retained shared native finance baseline. Explicit rent/rates/energy/water/internet/waste/insurance/other, current occupancy included in baseline opex, target profit and sales stress rate; calculates survival, sustainable and healthy ceilings, max rent and stress outcome. Current occupancy cannot exceed baseline opex, known zeros explicit, no false healthy outcome when pre-existing cash deficit makes zero-cost scenario unaffordable. Uses conservative max observed/registered debt and exact reserve rebuild before flooring; differs deliberately from worksheet live-bank indicator and zero-ceiling classification in unverified or deficit conditions. Revision-bound baseline, private saved history, idempotency, stale input and CSRF guards, synthetic formula and HTTP regression added. CI/deployment pending; owner acceptance, bank authentication, complete formula parity and joint commitment modelling remain outstanding. Customer Bookings unchanged this iteration; prior customer agreement publication/response deployed and synthetic regression passed, authenticated device acceptance still not verified. No actual finance, staff, jobs, bookings, or workbook records modified; no historical domain cutover. Next: independent bank evidence and allocation or next remaining native finance/customer workflow; actual offline recovery custody and first exact import manifest still owner-controlled.


## 29 November — premises affordability deployed; director cash protection planning

PR #353 independently confirmed merged. PR #369 exact head 922666f531661f543c1f0e5ac78cfafa55e7ad2b passed [Actions 46227481947](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46227481947), including dependencies, syntax, integration/regression and app-update checks. Squash merge 75a25b621e4500fe27e6d1d0145ade5518b83f5a deployed on Railway ed2a3fc0-a97d-4c83-a1e7-4c5c46d8ec72 SUCCESS at 06:04:27 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 confirmed attached before and after, no staged changes. Workbook metadata enumerated 48 tabs read-only. Premises planning is deployed; authenticated owner acceptance remains unverified.

Director Pay Planner A1:H35 and A48:D65 read-only formula inspection: B10:B22 and B59:B64 include immediate protected cash, cash recycling and run-rate capacity. Proposed /hq/finance/director-pay uses saved shared reported cash once (no duplicate pots/other balances), explicit 14-day commitments, annual target, reviewed 90-day gross/returned cash, forecast buffer and extra commitments. Retains exact baseline, revision, inputs, results, actor and timestamp. Model combines immediate, forecast, sustainable and target constraints, conservative maximum debt and growth, no expected receipts, rounds weekly model down to whole pounds; verified weekly recommendation stays zero without independent bank evidence. This is deliberately not full worksheet parity: rolling transaction classification/history, verified source balances, personal minimum, statutory remuneration/loan treatment and combined hiring/premises commitments remain open. Synthetic arithmetic, zero-cash, negative retention, owner HTTP authorization, CSRF, replay, stale baseline and persistence tests added; CI and deployment pending. Customer Bookings unchanged; customer agreement acceptance remains deployed from #367, authenticated customer/owner acceptance remains unverified. No live business, staff, bank, payment, bookings or Sheets records changed. Recovery custody and exact first approved historical manifest remain separate gates. Next after CI: independent bank evidence and canonical allocation, or remaining native workflow not blocked by approval. No historical domain cutover.


## 29 November — director pay planning deployed; Smart Pots planning proposed

PR #370 exact head 5806e34f0028adb68591c9dbaf013e6572aa36df passed [Actions 46232026179](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46232026179); all dependency, syntax, integration/regression and app-update steps successful. Squash merge fca7033f310f060779205113572c6984220a4313 deployed on Railway 3dcc8112-5953-4fe6-9adf-ee1d4cd0e5bb SUCCESS at 07:04:51 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 remains mounted before and after; one running replica, no recent failures or staged infrastructure changes. PR #353 confirmed merged, #370 only open before merge. Workbook metadata confirmed 48 tabs read-only. Director pay scenario code deployed, actual owner inputs and authenticated acceptance not verified.

Smart Pots Planner A1:H50 formula subset B20:B31 inspected read-only. Proposed /hq/finance/smart-pots persists editable pot targets, reported balances and review dates, exact retained baseline and director protection scenario revisions, append-only history, explicit owner confirmation, CSRF and replay/stale guards. Known zero tax differs from unknown tax, which holds all allocations. Earmarked balances are subtracted from accessible cash once and both director protection constraints cap illustrative allocations per hypothetical £1,000 receipts; no implied new cash, no bank authentication or transfer instruction, no verified director withdrawal. Stricter than workbook where ring-fenced cash or unknown tax may otherwise allow allocation. Rent/tax dates are review context only; no live pot feed or full liability scheduling. Synthetic calculation and owner HTTP regression added; CI/deployment pending. Actual independently verified bank/provider evidence, settlement allocation and complete finance reconciliation remain unfinished. Customer Bookings unchanged; actual owner/customer acceptance remains unverified. No real record or Sheets writes, no authority change. Next prioritize verified bank reconciliation and approval-gated historical import once exact recovery and manifest evidence exists, rather than repeat planning calculators.


## 29 November — Smart Pots deployment verified; statement-to-native transaction comparison

PR #371 exact head e374f4883d08d4030af46b5c9d0159906f27683f passed [Actions 46236596203](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46236596203), including dependency, syntax, integration/regression and app-update steps. Squash merge 40e6b04a864c0820b3c221c796c7f34b32db34b2 matches Railway deployment 7f31932e-16e0-4ab5-8e9d-5352bf31e194 SUCCESS at 08:04:02 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached; no staged changes. PR #353 confirmed merged and no open PRs at initial inspection. Read-only workbook metadata 48 tabs. Smart Pots deployed; actual owner acceptance and bank evidence not verified.

Found existing unmerged branch hq/statement-native-reconciliation-20261129 and reviewed its owner-only statement-to-native comparison implementation instead of duplicating it. Proposed workflow selects exact same UK date and signed amount against existing active native transactions, explicit owner approval, globally one-to-one source/native link, retained revision and withdrawal history; unmatched and changed evidence visible. Fixed stale operation replay falsely reporting success after a changed native record or withdrawn statement. Added synthetic HTTP authorization, CSRF, approval, save/reload, stale replay and no duplicate cash entry tests. CI/deployment pending. Comparison of owner-supplied evidence is not independent bank authentication; no verified receipt, cash posting, allocation or bank balance change. Actual provider evidence and canonical settlement, native account attribution and full reporting parity remain open. Owner recovery custody and exact manifest approval remain separate gates. Customer Bookings unchanged; authenticated acceptance unverified. No live record or workbook modification, no historical authority change.


## 29 November — native statement reconciliation deployed; explicit account attribution proposed

PR #353 confirmed closed/merged. PR #372 was the only open PR; exact head 88a0358c04f0d79eeede1c77b31b28e6c481c313 passed [Actions 46243209391](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46243209391), including dependency, Python syntax, integration/regression and JS update checks. Squash merge 6e41d253680146eecc8c6c0453af3babfc363681 deployed on Railway 0b92c607-9149-4ab9-8cee-bc99752d8ee0 SUCCESS at 08:59:13 UTC. One running replica, zero recent failures and no pending/staged changes; original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 still attached. Read-only workbook metadata enumerated 48 tabs. The owner can now review exact signed-amount/UK-date candidates against retained statements, save/withdraw one-to-one comparisons and review changed evidence. This is owner-reviewed evidence, not bank authentication, verified receipts or actual reconciliation of live accounts. Owner-device acceptance unverified.

The existing native transaction schema lacks bank account attribution. Proposed private /hq/finance/transaction-accounts supports choosing an active retained statement account for an existing active transaction, correcting or clearing attribution with an explicit reason, preserving append-only revision history, exact transaction/assignment revision checks, owner authentication, CSRF and replay protection. Statement comparison now excludes explicitly mismatched or stale account attribution; new approval snapshots retain assignment revision, and edits invalidate affected saved comparisons without altering old history. Previously unassigned transactions still require explicit owner evidence review; they are never promoted to verified cash. Synthetic cross-account, stale revision, replay, persistence, authorization and no duplicate cash tests added; CI and deployment pending. No provider authentication, transfer pairing, actual settlement, bank balance adjustment, payment, booking, live record or workbook write. Recovery custody and exact first import manifest still require owner approval; customer Bookings unchanged, authenticated acceptance remains unverified. Next: finish this PR, independent provider evidence and allocation; bounded historical migration once approved. No domain declared migrated/reconciled/authoritative.


## 29 November — native account attribution deployed; internal transfer pairs proposed

PR #353 independently confirmed merged. PR #373 exact head f9a4f128328bb32070a94a74b5a1fb6901b76892 passed [Actions 46245471522](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46245471522), all dependency, syntax, integration/regression and app-update steps. Squash merge b6879e015680b0cc0e296239018537097349b31b matches Railway deployment cc7100e0-3469-4f54-a058-46f065b4272c SUCCESS at 10:02:05 UTC. Original 1024 MB /data volume attached; workbook metadata read-only 48 tabs. Account attribution is deployed, not bank authentication; owner acceptance unverified.

New private /hq/finance/transfer-pairs links existing reviewed, unsplit internal transfer records with current explicit distinct account attribution, equal opposite signed pence, dates within three days, and current owner-reviewed statement comparisons for both legs. Exact preview, explicit confirmation, write lock, unique operation and one active pair per leg; retained history, withdrawal and stale evidence detection. No cash transaction, classification, allocation, or bank balance mutation. Fees and complex transfer amounts remain separate. Synthetic service and HTTP regression tests added; CI/deployment/owner acceptance pending. These are owner-reviewed pairs, not independently authenticated bank movements. Provider authentication, verified settlements, finance reporting parity, separately retained recovery and exact bounded historical manifests remain open. Customer Bookings unchanged; no authenticated device acceptance, real records or workbook edits. No historical authority change.


## 29 November — transfer pairing release verified; direct reported bank receipt evidence links

PR #353 confirmed closed/merged. #374 was the only open PR at start; exact head 3414078c4b95bbdab94c19caf73f4dc2d367ec75 passed [Actions 46250526736](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46250526736), including dependency, syntax, integration/regression and app-update steps. Squash merge 41211887af724c6291d291a0686706879c42bac6 deployed on Railway 03b93c69-ae63-45cd-9922-04f89965698e SUCCESS at 11:02:03 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before and after; no pending changes. Workbook metadata enumerated all 48 tabs read-only. Transfer pairs now deployed; actual owner acceptance and independent bank authentication remain unverified.

Proposed private /hq/finance/receipt-statement-links connects an existing active bank-reported allocation against an issued invoice to an existing positive reviewed unsplit customer-income transaction with exact UK date and pence, explicit current account attribution and current retained statement comparison. Partial invoice instalments qualify only where each allocation matches a whole bank movement. Explicit preview, confirmation, revision snapshot, one active link per allocation/transaction, exact replay, withdrawal and retained history. Refuses existing Monzo/Square source-linked allocations; no cross-provider deduplication claim. No new cash, receipt, invoice allocation, job payment change or bank verification. Synthetic regression covers exact instalments, duplicate use, stale evidence, no mutation, owner auth and HTTP save/reload. CI and deployment pending. Independent bank authentication, multiple allocations per movement, refunds/fees and settlements, reconciliation of actual source records, owner acceptance and reporting parity remain outstanding. Recovery custody and first exact bounded import manifest require separate approval; no historical authority change. Customer Bookings unchanged; previous synthetic coverage does not establish authenticated device acceptance. No live financial, legal, job or workbook record modified.


## 29 November — individual receipt evidence deployed; grouped invoice receipt review proposed

PR #353 independently confirmed merged. PR #375 was the only open PR; exact head 2eecb620b321ebec3c9c848eac2515127b44d59b passed [Actions 46255500425](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46255500425) (dependencies, Python syntax, integration/regression, app update). Squash merge 1cab0538f2ddada4f2e9d6ae4bb675f427e98b32 deployed on Railway 9881cf36-23c6-4f5c-9586-90169ef837f7 SUCCESS at 11:59:40 UTC; original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before and after, no staged changes. Workbook metadata enumerated 48 tabs read-only. Individual reported receipt links now deployed; actual bank authentication and owner-device acceptance are not established.

Proposed extension of /hq/finance/receipt-statement-links: review one exact positive unsplit, account-attributed, statement-compared customer-income transaction against two to ten existing reported bank allocations, distinct issued invoices of one customer, same date, full sum in integer pence. Explicit confirmation, transaction-wide duplicate exclusion across single/group paths, per-allocation exclusion, immutable group history and atomic withdrawal, current source/record/revision comparison and exact replay. No new payment, invoice allocation, cash posting, verified bank receipt or balance change. Synthetic service and owner HTTP tests cover exact sum, duplicate, different customer, stale revisions, reversal, replay and unchanged native records. CI/deployment pending; actual owner acceptance, cross-customer remittances, unapplied balances, refund/fee and processor settlement reconciliation and independent provider authentication remain open. Customer Bookings unchanged; authenticated owner/customer acceptance outstanding. Actual encrypted recovery custody and first exact bounded historical import approval remain distinct owner-controlled gates. No live data or workbook edits, no historical domain authority change.


## 29 November — grouped receipt release verified; customer refund evidence proposed

PR #353 independently confirmed closed/merged. #376 was the only open PR at start; exact head 05213192fa80ffb0a1d9108b18811b4c1f02be82 passed [Actions 46260229182](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46260229182), including dependency, syntax, integration/regression and app-update steps. Squash merge b57a1253c24b374b4821ab3621df98a5e45ae654 matches Railway deployment be3025f3-a5d2-4e14-89d5-6dee1686756a SUCCESS at 13:02:16 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 confirmed attached before and after; no pending changes. Workbook metadata enumerated all 48 tabs read-only. Grouped receipt links now deployed, authenticated owner acceptance unverified.

Proposed refund evidence extension of /hq/finance/receipt-statement-links: select a current single/grouped reviewed receipt and an existing negative reviewed unsplit customer-refund transaction on or after receipt date, with same current account attribution and exact current statement comparison. Explicit preview/confirmation, duplicate and cumulative cap in integer pence, conservative reservations for stale links, exact revision/evidence snapshots, replay checks, reversible append-only history and authenticated owner HTTP tests. Grouped refunds link to receipt level only, not individual invoices; no new cash, refunds issued, credit notes, invoice balance changes, job payment changes or independent bank verification. CI/deployment and authenticated acceptance pending. Actual provider authentication, canonical refunds/credit notes, processing fees, settlement allocation and financial reporting parity remain open. Historical recovery custody and first exact manifest remain separately owner-approved. Customer Bookings unchanged; authenticated acceptance unverified. No live financial, customer, job or workbook records modified. No historical authority change.


## 29 November — refund evidence deployed; native processor settlement bridge

PR #353 independently confirmed merged; #377 was the only open PR at start. Exact head 7458a4b2f5a6cb771f6c68aceda5ca79014cd79b passed [Actions 46265537729](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46265537729) including dependencies, syntax, integration/regression and app-update checks. Squash merge 796cdba93558f6a81b02e24c52d306d52c1d225c matches Railway deployment 91a0f86f-dd80-41b8-a890-3cd96b441169 SUCCESS at 14:03:26 UTC. Read-only workbook inventory confirms 48 tabs. Refund evidence now deployed, not actual refund issuance, credit-note allocation or authenticated owner acceptance.

The new branch connects the existing retained payout proposal approval and statement-to-native comparison in the owner statement detail workspace. Exact documented gross less withheld fee must equal positive net pence. Current native net agreement requires same statement event, current explicit account attribution, unchanged reviewed unsplit settlement classification, and exact net amount. Native settlement and separately debited processor fee categories are now editable, with explicit positive/negative direction checks. The owner sees the three distinct amounts and links to the existing edit and comparison workflows; changed evidence requires fresh review. No duplicate cash debit for a withheld fee; no automatic revenue, expense or receipt posting, provider authentication, invoice allocation or balance change. Synthetic HTTP and calculation regression added; CI/deployment pending. Full provider evidence, actual canonical settlement allocation, accrual/profit reporting parity and authenticated owner/customer acceptance remain open. Customer Bookings unchanged. Actual encrypted recovery custody and exact first bounded manifest remain separate approval gates; no real data or workbook writes, no historical authority change.


## 29 November — processor bridge deployed; monthly cash and settlement reporting

PR #353 confirmed closed/merged. #378 was the only open PR at start. Exact head 0dad07eefabe190b2018361cc4c7656c65e0e481 passed [Actions 46270998855](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46270998855), including dependency, syntax, integration/regression and app-update checks. Squash merge f1276d855768bae2ef6d1ad68b0e0e9c35bce588 matches Railway deployment f02d783f-52b7-443c-bc6e-be485b2d2107 SUCCESS at 15:08:07 UTC. Original 1024 MB /data volume confirmed attached, no staged infrastructure changes observed; all 48 workbook tabs enumerated read-only.

Proposed owner monthly target report now shows recorded incoming/outgoing/net cash movement exactly once per active native transaction, plus distinct matched-subset gross receipts, withheld fees, net settlements and separately debited reviewed processor fees. Current exact native comparison, account attribution and retained payout manifest are revalidated in the same read transaction; stale and missing links are explicitly listed. No gross evidence is added to direct customer income or cash, and settlement ambiguity continues to withhold target gap. No bank balance, actual profit, verified revenue or sales-date allocation is inferred. Synthetic tests added for exact agreement, stale revisions, missing evidence, no double counting, and private HTTP. CI/deployment and authenticated owner acceptance pending. Remaining finance gaps: independent provider authentication, canonical allocation/refund/credit-note accounting and actual reporting parity, including cashflow vs profitability and liabilities. Customer Bookings unchanged; full authenticated acceptance still unverified. Recovery custody and first exact historical import remain separate owner gates. No production business data writes or authority change.


## 29 November — monthly cash reporting deployed; current native receivable exposure

PR #353 independently confirmed closed/merged; #379 was the sole open PR at start. Exact head 4bafaa43c25e9fc127802ef9163ca9c92a13ed31 passed [Actions 46276894864](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46276894864), including dependency, syntax, integration/regression and app-update checks. Squash merge c4a58ec275bcf52438899d0a3958202cc563df0e matches Railway deployment 49f14a81-7ea4-4327-90a9-3bea64698320 SUCCESS at 16:00:52 UTC. Original 1024 MB /data volume confirmed attached; 48 workbook tabs enumerated read-only. Monthly cash/settlement reporting deployed, not bank-verified or owner-accepted.

Customer Debt Recovery worksheet H11:J12 formula subset inspected read-only: remaining face amount less payments and nonnegative days past due; no interest or compensation parity claimed. Proposed monthly-target extension computes complete current native issued/disputed invoice exposure less active owner-reported allocations through today, excluding drafts/void and future-dated invoices, flagging future payment allocations, keeping archived open and disputed balances visible separately rather than treating them as extinguished. Ordinary issued balances are aged in 0, 1–30, 31–60, 61–90, 91+ day bands; complete totals precede bounded 100-row review display with links to native invoice/payment/evidence editors. Same read transaction as cash and commitments; no cash/revenue/profit addition, automatic credit note or collection. Tests cover partial/reversed/future allocations, status boundaries, complete totals beyond display limit, invalid arithmetic, owner HTTP. CI and deployment pending. Current lifecycle records cannot reconstruct a historical as-of ledger; actual source migration, provider authentication, allocation/refund accounting, profitability and reporting parity remain unfinished. Customer Bookings unchanged and authenticated device acceptance outstanding. Actual recovery custody and exact first import approval remain separate owner gates. No actual records or workbook writes; no authority change.


## 29 November — receivables deployed; owner-session migration checkpoint; creditor exposure

PR #353 confirmed closed/merged. Main advanced independently during #380 CI: PR #381 exact head 6d231714baf27c72bcce4c5d991f1fd39a4fe48a passed [Actions 46285405682](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46285405682) and merge bf17f8ae908d2691721538a093bfc9760c70c565 deployed SUCCESS at 16:42:45 UTC (Railway 6523bc9b-2a3f-43c8-9aa9-0da0c40b4ab9). It permits explicitly unknown owner contact/model details without fictional values; preserves idempotency and duplicate checks. The separate authenticated owner work session reports seven Customers-tab identities and six postcodes imported with source history, and an existing native Kia job recorded with the proposed price, without starting or backdating actual labour. These are reported partial acceptance/migration milestones, not independently inspected DB rows in this run. The exact import manifests, recovery custody, source/native reconciliation and timer device acceptance still need evidence; do not re-import these rows or duplicate the job. No global authority promotion.

The earlier #380 head passed, but #381 changed main. Combined merge head 4f1edc1a8af7bc2cc2fe22ed2ee90f40d9cb1381 passed [Actions 46287479304](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46287479304), all dependency/syntax/regression/app-update steps; then #380 squash merged as dad6b9e5df5c73e804d479b36ec5cdb34b374380. Railway e1efc7c3-44bd-460e-82e1-5e94f6fe580b SUCCESS at 17:05:32 UTC matches main. Existing 1024 MB /data volume attached, 48 workbook tabs re-enumerated read-only. Direct /hq/timer and /book checks could not resolve production DNS from this environment. Owner/Customer device tests were not performed in this run.

New proposed creditor report joins all canonical native cases in the monthly financial snapshot, separating business/personal/joint/unknown scopes, disputed, reported-closed and archived exposures from ordinary open cases. Shows partial claimed, committed and proposed monthly figures with explicit missing counts, review/evidence-date flags and direct links to existing versioned case editing; no case totals added to bills, cash, profit or affordability. Tests cover save/reload/update, known zero vs unknown, lifecycle, >250 cases and no duplicate cash, plus owner access/public privacy. CI/deployment pending. No live records or Sheets changes in this run. Next: actual job cost/contribution and remaining finance/provider parity; complete customer Bookings vertical acceptance and bounded migration in parallel. Preserve the reported first migrated identities; independently reconcile exact manifests before further import.


## 29 November — creditor report deployed; completed-job contribution review

PR #353 independently confirmed closed/merged; #382 was the sole open PR at start. Exact head cce2bca7384d79361f3a4af551368659fcf97885 passed [Actions 46287872446](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46287872446), including dependency, syntax, integration/regression and app-update steps. Squash merge 3d6f4e1165495547c7022f1e90aa7317a97fe48a matches Railway deployment c00f2dec-dea8-4db6-99d2-65891b4db2a3 SUCCESS at 18:05:33 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 confirmed attached before and after; no staged infrastructure work. All 48 workbook tab titles verified read-only. Creditor reporting deployed; live legal/financial figures and owner acceptance not independently verified.

Proposed current completed-job contribution review in monthly-target workspace is explicitly all recorded history, not a monthly accrual report. Reuses the existing per-job costing calculation in the same SQLite read snapshot, includes completed jobs only, separates archived records, excludes historical baselines and unpriced or absent ledger categories from comparable totals, preserves explicit zero, negative differences and links to existing private cost editors. No selling price or recorded cost added to cash, income, receipts, bills or liabilities. Synthetic regression covers completed/quote/in-progress boundaries, archived losses, missing and zero costs, changed costs, private owner HTTP and no public exposure. CI/deployment pending; final profit, accounting/period parity, source completeness and independent bank/provider evidence remain unfinished. Customer Bookings unchanged this run; authenticated owner/customer end-to-end acceptance still open. Reported seven customer identities and six postcodes from separate owner session remain unreconciled: do not duplicate them or the reported Kia job. Exact retained encrypted recovery evidence and approved manifest needed before further production import. No live business record or workbook writes, no authority promotion. Next: finish this PR; close customer vertical acceptance and remaining expense/financial reporting and historical migration gates rather than invent new calculators.


## 29 November — authenticated native adoption and Cost Library parity checkpoint

Authenticated production browser verification confirmed seven imported real Customers-tab identities (six source postcodes), the separate new native Kia job selectable in the native timer, and J0013/J0066 saved as editable historical **review drafts** preserving original references. J0066 has a separately adopted historical aggregate labour baseline; missing material costs remain unknown. The review batch retains all 94 source columns as evidence, not verified receipts or active lifecycle reconciliation. Historical source Paid status has not been promoted to verified money received. Kia commencement remains an owner-reported note: actual intervals/breaks are required before backdated labour can be posted. Do not duplicate these records. This supersedes the earlier uninspected-session checkpoint for these limited UI observations; full domain reconciliation remains unfinished.

PR #384 exact head c16f4d50e14e0e38aeb6f5d24b4e98832c472b8c passed 919 Python and 22 JavaScript tests in Actions 46298166369. Merge 913adbfa0386ccd3e8fe30022da19b86f6b77010 deployed SUCCESS on Railway 0b4f974b-6f2b-4242-9c9b-ba79b191a313 at 19:01:34 UTC. A fresh checked on-volume snapshot preceded the exact preview/apply: **103 literal Cost Library services were imported**, without overwriting native entries or changing the workbook. Reopening the catalogue and an imported service editor confirmed persistence, values and multipliers. Selecting an imported baseline on a historical draft prefills the native estimate; no estimate was saved against that real job during acceptance. The other 14 services were deferred because their material allowances depend on the film input, rather than freezing formula outputs. Independent encrypted recovery custody, complete history/finance/maintenance migration and calculator/tariff parity remain outstanding.

This follow-up implements only the verified material dependency: exact supported source ROUND(metres * Settings!$F$21, 2), source film-input label/type, and all independently read source outputs must match native penny rounding. A separate checked preview/import creates the remaining recipes in the same catalogue and adopts a native film-cost setting. Owner edits to film cost or individual metre allowances atomically recalculate linked catalogue baselines with revisions, replay protection and append-only audit; direct material overrides are blocked. Archived recipes recalculate without being restored. Existing frozen job estimates, approved selling prices, actual cost ledgers, public Bookings and the workbook are unchanged. This is **material-assumption parity only**, not full quotation or financial parity. CI/deployment and live recipe adoption pending for this follow-up.


## 29 November — reconcile concurrent tint deployment with pending recovery safeguards

Independent repository inspection: PR #353 closed/merged. PR #385 exact head 28bfee5014dce7b56a2dbdfe3e383847fbab7521 passed [Actions 46298958808](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46298958808), but it is now conflicting with newer main. PR #386 exact head d9a08cda2fb1b6ca7a3da142048ac4f0bf6ab436 passed [Actions 46299409620](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46299409620), including dependencies, syntax, integration/regression and app-update tests. Merge a641724862d136e721fb15fcbdcba14696ffdc56 matches Railway deployment df59ff92-6f0c-4048-82f1-90013fc23193 SUCCESS (19:12:20 UTC). Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached, no pending infrastructure work. Read-only workbook metadata independently confirms 48 tabs; bounded Cost Library A4:L150 and Settings E21:F21 inspection confirms 117 named source services, 14 formula-dependent, matching headings and literal film input £10/metre.

Main's authenticated-session ledger documents 103 literal services actually imported, seven source customer identities/six postcodes, two historical job review drafts (J0013/J0066), a separately adopted historical labour baseline for J0066, and the Kia job visible in timer. These observations were recorded by that session; this run did not independently access the authenticated production database. No repeat import or timer changes. Live tint-recipe adoption not independently established. #386 implements calculated film material allowances, not full customer tariff or quotation parity.

Replacement branch preserves #386's tint functionality and carries forward #385's bounded literal batches (25 new services), exact values/provenance review, matched offline SQLite digest and encrypted file digest attestation, reversible untouched literal batch archiving, and portable verifier output. Tint recipe import now requires the same offline recovery evidence, shows all imported assumptions and source formula, and rejects sets above 25; linked film-setting batches are deliberately excluded from the literal reversal mechanism. Dedicated linked-setting rollback remains open; old imported 103-service batch retained as historical evidence and no prices are overwritten. New synthetic regression covers mismatch, changed approval and cross-kind reversal protection; all previous tests must pass against this exact combined head before merge. Owner-reported independent custody is not independently proven by the checksum alone. This is a code proposal, not a backup or live import. No live customer, job, price, finance, booking or Sheets write. No new historical domain authority. Direct production HTTP checks for /book, /hq/timer and /hq/cost-library/tint-settings failed DNS resolution in this environment, so owner/customer live acceptance remains separate.

Next: complete exact combined-head CI and deployment; verify actual offline backup retention before further imports; reconcile exact already-imported records and validate native quote calculation/tier pricing against source; close customer enquiry → owner quote → customer acceptance → approved booking/status vertical workflow and outstanding finance expense/period parity. Do not repeat completed film or timer functionality unless a defect is demonstrated.


## 29 November — bounded recovery controls deployed; linked tint reversal proposed

PR #353 independently confirmed closed/merged; #387 was the sole open PR at start. Exact head a02756ef44e525b8e915c6b35610664f53c8e08f passed [Actions 46304348796](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46304348796), all dependency, syntax, integration/regression and app-update checks. Main was unchanged before merging; squash merge 3740cbcb27473b66d4e2fbb7b8a801916e6ed371 matches Railway deployment cfb236c0-271c-45b1-b625-9635fb435fe1 SUCCESS at 21:04:14 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 still attached; no pending infrastructure changes. Workbook metadata again enumerates 48 tabs read-only. Bounded literal and calculated recipe import recovery gates and literal batch reversal are deployed. The checksum attestation is not independent proof of owner custody; actual encrypted recovery retention, verification and exact import approval remain outstanding.

Proposed extension to private /hq/cost-library/import-history provides explicit calculated tint batch archival. Reuses atomic existing reversal and verifies exact batch provenance, all recipe IDs/source rows/formulas/metres, original unchanged film input revision and cost, unedited active catalogue records, and absence of current or historical job planning references. Exact preview and owner-bound confirmation, replay, cross-kind rejection and audit history retained. Archives all untouched linked services, retains the original film setting and recipes for audit/individual restoration; does not delete records, reset the film input, permit repeat import, or restore a database. No active catalogue services remain from that batch after reversal. Synthetic tests cover state, used service, settings change, owner identity, CSRF, confirmation, reload and audit. CI/deployment pending. This is a code proposal, not a live reversal or import. Previously recorded 103 literal services, seven customer identities, six postcodes and two historical job review drafts remain reported partial adoption; no independent live reconciliation or further import in this run.

Next: close this PR, then address customer Bookings end-to-end workflow and quote/tariff parity (not additional isolated migration controls unless a defect is shown). Owner action remains: /hq/migration/recovery retain and verify encrypted export on trusted offline storage, then /hq/cost-library/tint-settings preview exact recipe import; separately approve any further historical records. Independent bank authentication, expenses/financial reporting parity, maintenance and legal migration, iPhone notifications and authenticated owner/customer acceptance remain open. No authoritative domain promotion, production record modification or Sheets writes.


## 29 November — linked tint reversal deployed; customer service quote response

PR #353 confirmed closed/merged. PR #388 was the sole outstanding PR; exact head 9a32dfab27ce5ca97929621e8ac8cc1f6f8718f5 passed [Actions 46310217817](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46310217817), including dependency, syntax, integration/regression and app-update steps. Unchanged main and mergeable exact head verified; squash merge 842bb28adcddc419fb7cbda1c5f0c856168716e5 deployed on Railway 409379f5-acde-4f6e-b998-f9d6accef0be SUCCESS at 22:03:11 UTC, matching main. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before merge; no staged changes. Workbook metadata confirms all 48 tabs read-only. Calculated tint reversal is deployed, not exercised on actual records.

Audit of hq_service_quotes.py and customer/HQ enquiry templates found owner review and conversion but no explicit authenticated customer response to the reviewed price. New proposed workflow at /customer/service-enquiries saves one immutable accepted/declined response per exact owner-reviewed enquiry revision, amount and note with canonical customer ID, UTC timestamp and audit. Owner sees current response and prior-response count at /hq/service-enquiries; changed terms require fresh response; explicit declined current terms block conversion; existing manual owner conversion remains available when no online response is recorded, without inferring acceptance. Once a native quote exists, online response to the old enquiry is closed (exact existing response replay remains safe); revised native quote acceptance remains a separate gap. No automatic conversion, job approval, calendar booking, payment or external message. Synthetic browser regression covers CSRF, account isolation, replay, stale/change of terms, decline blocking, acceptance persistence and native work/availability handoff. CI/deployment pending; full authenticated production acceptance, acceptance of revised native quote terms and consolidated customer booking journey remain unverified. Existing appointment offer/accept/owner confirmation has separate synthetic coverage. No live records or workbook cells modified and no historical authority change.

Next: pass exact-head CI, deploy, finish customer-to-HQ-to-booking synthetic lifecycle and revised native quote acceptance if missing, then expense/payables and tariff parity. Owner recovery and exact historical approval remain separate gates; prior recorded 103 literal services, seven customer identities, six postcodes and two job review drafts not re-imported or independently reconciled. No timer changes without demonstrated regression.


## 29 November — reviewed enquiry acceptance deployed; revised native quote publication proposed

PR #353 independently confirmed merged. Sole open PR #389 exact head c8b8bfb9e5d1ebedc31be9d1679e936263b86138 passed [Actions 46315823772](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46315823772), including dependency, syntax, integration/regression and app-update steps. Unchanged base confirmed before exact-head squash merge 42f79d895b316c5cb2a5317d07faa3c01c5d35ed. Railway deployment 678ef5ae-6cee-4dcd-a781-23a61b33460f SUCCESS at 23:07:17 UTC matches merged main. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained; no staged infrastructure changes. Read-only workbook metadata again lists 48 tabs. Actual historical records and independent backup custody not revalidated in this run.

Previously converted native quotes could be repriced while the customer could only respond to the original enquiry terms. Proposed branch adds explicit owner publication from /hq/service-enquiries of the exact ready-for-review native quote revision, price, planned deposit and separately entered public scope/terms. Customer sees only their own publication at /customer/service-enquiries; original enquiry terms are distinguished from new publication. One immutable decision per revision, CSRF, customer and vehicle ownership, archival and stale-revision guards; private work notes and costs are not published. Once a native quote has been explicitly published, canonical status transition to approved requires current accepted publication (same revision, price, deposit, customer and vehicle), not prior enquiry acceptance. Existing unpublished manual flow is preserved; no inferred acceptance. Later edits require fresh publication and response. Synthetic regression covers decline, revised price, duplicate response, isolation, approval guard and approved work availability handoff. CI and deployment of this branch pending. Itemised allocation/PDF parity for revised prices, full appointment offer/accept/confirm combined regression and authenticated owner/customer device acceptance remain outstanding; no confirmed appointment or payment. No live records or workbook writes, no historical authority changes.

Next: verify exact-head CI and deploy; complete revised itemised quote/PDF reconciliation and end-to-end booking lifecycle, then expense/payables and tariff parity. Existing owner action: retain/verify offline encrypted recovery at /hq/migration/recovery, separately approve exact source manifests before further imports; independent bank evidence and historical reconciliation remain unresolved. Do not duplicate prior imported customers, service entries or Kia job; no demonstrated timer regression.


## 30 November — revised native quote acceptance deployed; itemised revised quote and PDF reconciliation

PR #353 independently confirmed closed/merged. #390 was the sole open PR at the start. Exact head 532125c03c383873b648ebc289d08b3256197c3c passed [Actions 46321765653](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46321765653), including dependency, Python syntax, integration/regression and app-update checks. Base/main 42f79d895b316c5cb2a5317d07faa3c01c5d35ed unchanged before squash merge 305a5bc3bf2d5b4ec15e8cce62458e63f824b7e5. Railway d06d125b-fd25-438a-9754-f62027e889bc SUCCESS at 00:01:26 UTC matches main; original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 still attached, no pending infrastructure changes. Read-only workbook metadata confirms all 48 tab titles. Direct HTTP /book, /hq/timer and /customer/service-enquiries failed DNS resolution in this environment; authenticated device acceptance and live database contents not independently inspected in this run.

Proposed branch closes a demonstrated contradiction: existing item allocation editor and PDF required the old original enquiry total even when #390 permits explicit new native quote terms. Explicit revised-draft allocation acknowledgement enables balanced current line prices without rewriting the original enquiry or draft price. Publishing freezes only balanced customer-visible service categories and selling prices in an additive revision-linked table; no owner scope notes, tariffs, costs or deposit receipts. A line edit increments native work revision; customer cannot approve outdated terms, and owner cannot promote a published stale revision into work. Customer view and approved PDF use shared reconciliation against accepted publication, canonical ownership, current approved price and line evidence; mismatched allocations fail closed. Original-price manual flow remains supported; older total-only publications are not retroactively itemised at revised prices. Unallocated publications remain total-only; their itemised PDF is unavailable unless appropriate evidence already exists. No automatic booking, payment, price change, import or Sheets write.

New synthetic HTTP regression covers revised allocation acknowledgement, penny mismatch, private draft, customer publication, account isolation, changing allocations after acceptance, exact second revision acceptance, approved PDF and stored-line drift. CI/deployment of this branch pending. Combined actual appointment offer/accept/owner confirm regression and authenticated owner/customer device acceptance remain open. No production business data modified and no historical authority promoted. Previously recorded 103 literal services, seven customer identities/six postcodes and two historical job review drafts remain partial adoption, not newly reconciled. Next: close this PR and complete combined customer booking lifecycle, then expenses/payables and tariff parity. Owner action unchanged: retain/verify encrypted recovery at /hq/migration/recovery, then approve exact bounded historical manifests; independent bank authentication remains outstanding. No timer rework without demonstrated regression.


## 30 November — itemised quote/PDF deployed; service quote to appointment handoff

#353 independently confirmed closed/merged; #391 was the only open PR at start. Exact head 5cfcf39caed2fa1d85ae1b5f2476c5f1a89893f0 passed [Actions 46326704104](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46326704104), including dependency, syntax, integration/regression and app-update checks. Squash merge af5fcd66bc0fac25b54ee56de6bab916ffde43c6 matches main and Railway deployment 59dfe52e-f2cf-45cc-b0cf-c726367286d8 SUCCESS at 01:04:40 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 remains attached; no staged changes. Read-only source metadata still lists 48 tabs. Direct HTTP /book, /hq/timer and /customer/service-enquiries failed DNS resolution; no live database or authenticated device acceptance verified.

This branch closes an actual customer navigation gap: service enquiry history previously showed work approval but had no direct appointment preference link or status, although combined baskets already did. Join only the canonical customer/vehicle-scoped, nonarchived approved work ID to the existing tenant-filtered availability snapshot. Display requested, tentative, customer-accepted but unconfirmed, confirmed and cancelled states; link to existing appointment workflow. No payment, external calendar write, inferred booking or duplicate ledger. New synthetic integration regression exercises HTTP service submission, owner review and conversion, revised item prices, publication and acceptance, canonical approval, PDF, availability request, offer, premature confirmation rejection, cross-account response rejection, owner confirmation replay, cancellation, one work/booking and no Sheets link. The draft price/status steps use the existing native domain API. CI/deployment pending; actual owner/customer device acceptance still outstanding.

Remaining closure sequence: independent encrypted recovery and exact approved bounded import manifests (no automatic imports), reconcile previously recorded 103 literal services, seven customer identities, six postcodes and two historical drafts before claiming migration coverage; tariff/formula parity, actual expense/payables and finance reconciliation with independent bank evidence; customer product/maintenance acceptance, stock/staff/agreements, legal evidence and iPhone notifications/integrations. No domain authority promoted; no demonstrated timer regression. Existing owner action: retain/verify offline encrypted backup at /hq/migration/recovery and separately approve specific import manifests. No actual business records or workbook cells modified.


## 30 November — service booking lifecycle deployed; actionable expense/payable review

#353 confirmed closed/merged; sole open #392 exact head 1b7ee08ab5a1e5e22d776ee5e0be006b65a9161f passed [Actions 46332942826](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46332942826), dependency, syntax, integration/regression and app-update steps. Patch and review threads inspected; exact head and unchanged base checked before squash merge eb9c29d15f4aacf4428165a9aed1f9aac271f10f. Railway 21dbd8eb-961c-43c1-adaf-1dfc044564d6 SUCCESS at 02:04:58 UTC; original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached and no staged changes; no remaining open PRs immediately after merge. Read-only workbook metadata confirms 48 tabs. Service enquiry -> revised itemised quote -> acceptance -> approved work and PDF -> availability -> tentative offer -> customer acceptance -> owner confirmation -> cancellation is now deployed and combined synthetic regression passed, including replay and cross-account checks. Live owner/customer device acceptance is distinct: direct HTTP /book, /hq/timer, /customer/service-enquiries and /hq/finance/monthly-target again failed DNS resolution here. No actual appointment or payment made.

Finance audit: existing native commitments can be edited and archived with revision history but monthly report only grouped planned amounts by due month, omitted archived unpaid exposure and grouped reported paid by due date rather than actual reported payment date. Existing classified cash movement lacked a dedicated reviewed expense-debit versus unresolved/other outflow breakdown. Proposed branch adds current payable review (all recorded bills, actual overdue/due today/future, archived unpaid, paid this month/earlier by reported date, missing/future date, cancelled/unknown separately) and direct link to exact existing bill editor, plus reviewed expense-category debit breakdown including valid split lines, separately classified other cash outflows and unresolved debits. Reconciles to recorded cash out without adding bills, job allocations, creditor claims or withheld settlement fees; positive credits are not netted. No inferred accrual expenses, bank receipts, verified payments, partial settlement, legal liabilities or profit. New synthetic HTTP/API regression checks create/edit/reload, stale revision rejection, date/archival separation, split conservation, owner access and absence of duplicate cash. CI/deployment pending; direct device editor selection unverified. Historical finance and formula parity, partial payable allocation and independent bank evidence remain open.

Next: close this PR, then complete outstanding editable finance reconciliation (including partial supplier settlement where demonstrably missing) or customer product/maintenance journey. Owner gates unchanged: /hq/migration/recovery independent encrypted retention and offline verification, exact individually approved historical manifests, reconcile previously reported 103 literal services, seven identities, six postcodes and two review drafts without duplicate imports; independently authenticated bank evidence and real device acceptance. No live data, Sheets writes, new authoritative domain, timer changes or external actions.


## 30 November — expense/payable review deployed; supplier instalment allocation

PR #353 independently confirmed merged. Sole open #393 exact head 4482327cc707703a5daa5ac70857a8652fee1848 passed [Actions 46338918575](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46338918575), dependency, syntax, regression and app-update checks; reviewed diff and no review threads/changes requested. Squash merge 3b4d550d1ef0ee1486bc8c521156a0906d2a1d5c; Railway deployment a3f6e4ec-360a-44f4-9fe6-cb14661028fb SUCCESS at 03:06:43 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before merge; no staged changes. All 48 workbook tabs independently enumerated read-only. Current expense and payable review is deployed; no verified bank settlement or owner acceptance.

Previously canonical finance_bills had only planned, reported_paid or cancelled states, without partial payments. This branch proposes owner-only /hq/finance/bills/<bill_id>/allocations linked from the commitment editor and monthly report: record dated positive penny amounts against exact existing active planned bill, mandatory unique evidence reference, revision-checked and idempotent creation, reversal with reason and permanent history. Reject over-allocation, stale revisions, duplicate active evidence references and incompatible legacy status/amount edits. Original face amount and legacy status are preserved; remaining balance after reported allocations displayed separately, full allocation can show zero without asserting bank verification. Native 30-day balance planning uses remaining amounts and withholds forecast if a reported instalment occurs on or after the saved balance date. Existing monthly original-commitment and other planning aggregates remain gross (not fully reconciled); actual independent bank outflow matching, cross-ledger payment/refund evidence, complete affordability and Sheets parity remain open. No payment, refund, external message, transaction posting or change to real records. Synthetic HTTP regression added, CI and deployment pending.

Core customer service booking lifecycle was deployed in #392; no change to customer app in this slice. Authenticated owner/customer device acceptance and maintenance/product workflows remain open. Recovery retention/offline verification and exact approved import manifests remain separate gates; previously reported 103 literal services, seven identities, six postcodes and two drafts require reconciliation, not repeated import. No new historical authority. Next: close this PR after exact-head CI, then link supplier allocation to independently retained bank evidence or complete customer product/maintenance acceptance, preserving source-of-truth and no real payment or booking.


## 30 November — supplier instalments deployed; monthly balance reconciliation

Independently confirmed #353 merged and #393 production baseline. #394 initial [CI 46345287681](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46345287681) failed the new supplier test because the deliberately nonpersistent temporary fixture returned 503 before CSRF validation. Corrected only the synthetic fixture; explicitly tested the unavailable-storage rejection separately, without weakening production persistence. Exact head 9a0900543162da4a206faa0abb85b65778b6959e passed [CI 46351026194](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46351026194): 127 root Python, 818 integration Python and 22 JS tests. Squash merged 9661a733cc5b6882861d28c8b6f1dca6017db2e8; Railway deployment 85a1a4cf-28ef-4129-9996-b025ea6f7ee6 SUCCESS 04:06:51 UTC. Verified original 1024 MB /data volume remained attached, no staged changes. All 48 source workbook tabs re-enumerated read-only. Supplier instalments, revision checks, reversal and remaining 30-day forecast are deployed; no actual bank settlement, owner-device acceptance or historical adoption verified.

This follow-up closes the monthly report balance gap: preserve original due-month commitments, separately show current remaining due-month and earlier balances after active allocations, archived planned balances due through month-end, and active reported instalments by actual payment date regardless of bill due month. No cash posting or change to actual bank balance; no historical as-of claim. Synthetic regression exercises saved payments, archived bills, full allocation, reversal, null versus zero and owner-only report. CI/deployment pending. Next substantive finance gap: match supplier payment evidence to independently retained bank movements with exact account/date/amount and cross-ledger duplicate controls; independently authenticate bank evidence before declaring reconciliation. Core service booking #392 unchanged; maintenance/shop and authenticated acceptance remain open. Direct HTTP tests for /book and /hq/finance/command again failed DNS resolution in this environment, not proof of production outage. Owner recovery and exact import manifest gates remain unchanged; no live records, workbook edits, imports or payment actions performed.


## 30 November — monthly supplier reconciliation deployed; exact retained bank evidence

#353 independently confirmed merged. #395 was the sole open PR, exact head 24dd36e08cb1c64f22e4fbcf1ecf9a32f3b634e7 passed [Actions 46351321824](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46351321824) including dependencies, Python syntax, integration/regression and app-update checks. Squash merged e4759fc813c838ddb9252a9c4450db18d29753e2. Railway deployment 11051e53-bd0a-40e0-be90-4cee77b4d851 reported SUCCESS at 04:58:35 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 confirmed attached before merge, no staged changes. Read-only workbook metadata independently enumerated all 48 tabs. The monthly view now separates original commitments, remaining due-month/earlier/archived amounts and reported instalments by payment date. This is not independently verified cash or historical as-of parity.

New proposed owner-only bill allocation > **Review reported payments against retained statement evidence** workflow links one existing active reported supplier instalment to one whole negative reviewed unsplit native expense, exact UK date and signed pence, current explicit account assignment and unchanged retained statement comparison. Explicit preview/confirmation; append-only withdrawal and history, operation replay, revision/evidence checks; reserves stale source/native identifiers and prevents reuse by native receipt/group/refund/transfer reviews and replacement of the underlying comparison until withdrawal. No financial transaction, payment, bill balance, source or provider mutation. Synthetic service and authenticated HTTP regression added; CI/deployment pending. Not independent bank authentication or global provider deduplication; split supplier remittances, non-expense liabilities, worksheet/provider reconciliation and full reporting parity remain open. No actual records or workbook writes; no historical domain authority change. Core service booking #392 unchanged; maintenance and product acceptance and actual owner/customer device verification remain open. Fresh direct HTTP checks for /book and /hq/finance/command failed DNS resolution in this development environment. Actual independent encrypted recovery custody and separately approved exact import manifests remain owner-controlled gates. Next: finish exact-head CI/deployment, then close outstanding finance and customer maintenance/shop workflows without repeating implemented features.


## 30 November — supplier statement matching deployed; customer maintenance plan feedback

PR #353 independently confirmed merged. Sole open PR #396 head 7818e4949f391303fb515f91acc01f2ee76c0d19 passed [Actions 46356887881](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46356887881), including dependencies, syntax, integration/regression and app-update checks. Reviewed patch; squash merged dfab2e9c64385336d8ee971b7951ef2cf3f2a60b. Railway deployment 9c2753ab-12cb-43d4-b644-dd79bb4a2c2b SUCCESS at 06:03:01 UTC matches merge; existing 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before and after, no staged changes. Read-only source metadata independently enumerates 48 tabs. Supplier allocation > Review reported payments against retained statement evidence now deployed; not actual independently authenticated bank reconciliation. Whole, unsplit expense debits only; grouped/split remittances, independent evidence and financial parity remain open. Production DB contents and authenticated device acceptance not inspected.

Audit of customer maintenance plan route and templates found owner editing, explicit sharing and visit entitlements, but no way for the customer to confirm displayed service/cadence/vehicle/allowance details or flag incorrect details to the owner. This branch adds customer-scoped **Confirm details / Request review** for shared non-ended plans, bound to canonical plan/customer, revision and digest of only displayed details (including vehicle), persistent immutable exact-response replay and owner-visible current response/history. Changed plan revision or vehicle details require fresh review; hidden, archived and other-account plans reject response. Owner can review the feedback and edit the existing plan; no automatic change to the plan, package usage, prices, contract terms, bookings, payments, or external communications. Private price and notes remain excluded. Synthetic isolated HTTP test exercises real invite/login, scope, CSRF, duplicate, revision, persistence, owner visibility and archive. CI and deployment pending; authenticated live acceptance and actual maintenance history parity remain open. This is detail acknowledgement only, not a priced maintenance agreement or full customer maintenance workflow. No historical domain authority change. No actual records, Sheets cells or infrastructure configuration changed. Next: finish exact-head CI and deploy, then remaining customer package/purchase acceptance and outstanding financial/tariff parity; independent encrypted recovery custody and exact approved import manifests, independent bank evidence, iPhone and authenticated owner/customer acceptance remain separate gates.


## 30 November — customer maintenance feedback deployed; product handover receipt and issue reporting

PR #353 independently confirmed merged. Sole open PR #397 exact head 59cdc21e8dd23426ef51c9ab7e90e13f4648db58 passed [Actions 46364533253](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46364533253): 127 root Python, 823 integration Python and 22 JS tests; dependency, syntax, regression and app-update steps passed. Reviewed patch; squash merged f63b3757ec357e40599b202b316d0e641aad1a16. Railway deployment 4bf651e1-ca16-434a-a121-d225a76906c1 SUCCESS at 07:01:13 UTC matches merge. Existing 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 confirmed attached, no staged changes. Independently enumerated all 48 workbook tabs read-only. Customer maintenance detail acknowledgement and owner review are deployed, not a priced contract or live acceptance.

Product order audit found owner-approved native orders, preparation, planned deposit acknowledgement and owner handover evidence, but no customer receipt or handover issue reporting path. Proposed branch adds scoped **Confirm products received / Report a handover issue** in the existing basket history for recorded noncancelled orders. Persistent responses bind exact canonical customer, order and handover revision; replay is idempotent, issue can supersede earlier receipt report, owner sees both events and can use the existing dispute workflow. Stale revisions, unauthorised customers and CSRF failures are rejected. No independent delivery verification, payment, dispatch, stock change, order-status change, external message or live record writes. Synthetic authenticated HTTP regression exercises actual login, receipt, issue, replay, owner dispute and private evidence exclusion. CI/deployment pending. Order stock reservation/deduction, actual payment verification and authenticated customer/owner acceptance remain open; no historical domain authority change.

Owner action: retain and independently verify encrypted recovery at /hq/migration/recovery, separately approve exact historical manifests, reconcile previously reported imports rather than duplicate them. Independent bank authentication, complete tariff/reporting parity, maintenance history, product stock linkage, legal migration and iPhone notification/real device acceptance remain outstanding. No production DB contents accessed, no workbook mutations. Next: close exact-head CI/deployment, then address demonstrated product stock linkage or outstanding financial formula parity; no timer rewrite absent a defect.


## 30 November — product receipt deployed; explicit order inventory allocation

PR #353 independently confirmed merged. Sole open #398 exact head 3a1db18a43571ad0e03994161adfb763988566cc passed [Actions 46371602715](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46371602715), dependency, syntax, integration/regression and app-update steps; patch and review threads inspected. Squash merge 17e25fde479905e8d99e912a592235a019fefac8, Railway deployment 79dac9cf-cc32-4c46-a5df-1d3f8f80eda0 SUCCESS at 08:06:13 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 remains attached, no staged changes. Workbook metadata independently enumerated all 48 tabs read-only. Customer reports of receipt and handover issues now deployed; actual authenticated owner/customer acceptance remains unverified.

New branch addresses a genuine gap: approved canonical product orders previously had no linked inventory allocations. Explicit owner reserve uses the current exact approved quote product IDs and quantities under the canonical order lock, atomically reducing existing available stock and journalling all lines plus one versioned order event in commerce.sqlite3. Release restores the saved quantities only after owner confirmation they are physically available; recorded handover blocks release until disputed. Fulfil after recorded handover finalises the reservation without a second deduction. Cancellation with an active reservation is blocked until resolved. No automatic allocation on quote approval/order creation, customer receipt, external payment or dispatch. Stock remains available quantity, not independently reconciled physical count. Existing manual count/stock movements remain owner-controlled; completed order returns need separate reviewed correction, historical stock reconciliation and payment readiness remain outstanding. Synthetic HTTP regression covers owner/CSRF, stale revisions, duplicate submission, reserve/release/fulfil, cancellation and insufficient stock. CI and deployment pending. No actual records, stock movements, imports, Sheets writes or new authority. No demonstrated timer regression; no further timer code changes.

Next: exact-head CI and deployment, then outstanding pricing/finance parity or independent recovery and precise approved historical manifest. Owner action remains /hq/migration/recovery: save approved private backup and check isolated restore, retain encrypted copy separately and verify offline before further historical import; separately approve exact manifests. Independent bank authentication and live owner/customer iPhone acceptance remain unresolved.


## 30 November — product order inventory deployed; native Price Resolution scenario

#353 independently confirmed merged; sole open #399 exact head 28a28078d49f077af12b71c70ce12c883736c7c3 passed [Actions 46379310892](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46379310892) (dependency, syntax, integration/regression and app-update checks). Reviewed patch, no unresolved review threads, base/main 17e25fde479905e8d99e912a592235a019fefac8. Squash merge ca9f997860f9e0aae87ca761f5c7e5d23e6542b7 matches main and Railway deployment ab1729cb-d865-4243-b77a-70cc4ff219ea SUCCESS at 09:07:29 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before/after; no staged changes. Read-only workbook metadata enumerated all 48 tabs. Product order reservation, release and fulfilment are now deployed; inventory physical count and migrated stock parity, actual payment and authenticated device acceptance remain unverified. Fresh direct HTTP /book, /hq/timer and /hq/finance/command failed DNS resolution; production database contents not inspected.

Audited read-only source Price Resolution A4:H20: B14/E14 round reviewed hours times preferred/floor hourly rates plus non-labour recovery up to the configured increment; B15/E15 clamp commercial reference less settlement at zero; H8 adds travel-time recovery unless separately approved. Existing job negotiation calculator protects margin but does not persist a native per-job worksheet-equivalent settlement scenario. Proposed owner-only /hq/work/<id>/price-resolution, linked from recorded costs, saves exact canonical work revision, explicit reviewed hours, material/consumable/extra/vehicle/travel recovery, rates, rounding and evidence basis, calculates with integer arithmetic and preserves immutable versioned history, explicit confirmation, revision and replay guards, no inferred zero inputs. Current canonical price is the scenario reference, not verified equivalence to all Quote Breakdown E7/H8 inputs. No actual price, customer quotation, job cost, payment, invoice, agreement or workbook is altered. Synthetic HTTP/formula tests added; branch CI/deployment pending. This is limited formula parity, not full sheet pricing parity, automatic tariff adoption, break-even or customer agreement. Original worksheet settings/Jobs inputs and travel reconciliation remain open, as does owner acceptance. Existing margin calculator remains intact.

Next: close exact-head CI/deployment, then reconcile tariff inputs and remaining affordability/finance formula and provider evidence gaps; independent recovery retention/offline verification at /hq/migration/recovery and separately approved exact manifests remain gates. Reconcile previously reported imports before any further import. No timer regression established. No real records, inventory quantities, external actions, infrastructure configuration or workbook cells changed; no historical authority promoted.


## 30 November — concurrent workshop deployment and Price Resolution integration

Independently verified #353 merged; #401 merged as 991d266a54ee8860d0963e3a43a2e833a3044c20, [CI 46392560296](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46392560296) successful, Railway 7f43a48b-81b0-47ec-a904-f9cc788c13a1 SUCCESS at 09:40:56 UTC. Existing 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached; no staged changes. All 48 workbook tabs enumerated read-only. Earlier-work interval capture and customer labour valuation/PDF deployed; actual authenticated owner acceptance, historical labour completeness, and automatic tier tariff parity not verified. No actual Kia time or price inferred. #400 original CI 46388322608 passed but the concurrently merged #401 changed the same module registration. Preserve both registrations and all earlier-work code, rerun CI against the combined exact head before merge. No customer app or actual production data changed; independent recovery and migration approvals remain outstanding. No domain authority promoted.

## 30 November — 11:06 UTC integration checkpoint

Independently checked #353 merged and #400 sole open PR. #400 head a8c2d8ee24088076e9d4117f10f20d7c05a87ede passed [CI 46395675478](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46395675478), but main advanced 12 commits and the PR is unmergeable. #405 residential tinting estimate and #406 duplicate-field correction both merged with successful CI 46402621117 and 46403063546; Railway deployment bc8c8e47-f60c-469e-bc30-5ebc16428ab9 SUCCESS at 10:47:40 UTC matches main b47c7c94e15ae6b9ca862548eb7f2234f2e07ae8. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached, no pending changes; workbook metadata again enumerates 48 tabs read-only. Residential estimate preview/save/PDF, linear-metre film and existing mobile rules, and public property enquiry intake are implemented per #405; property-specific canonical quote approval, job conversion, workshop/timer and customer quote acceptance are explicitly not yet complete. Do not create fictional vehicles. Owner-device acceptance and independent migration/reconciliation remain separate. Integrate #400 on the exact newer main tree, preserving every concurrent change and both route registrations, then require new exact-head full CI before merging. No production data, payment, booking or source workbook changes authorised or performed. Next highest-value independent slice: complete property enquiry-to-approved canonical quote/work handover without a vehicle, after checking existing schema and tests. Independent encrypted recovery verification and separately approved exact historical manifests remain prerequisites for further import.

## 30 November — Price Resolution deployed; property enquiry provenance

#400 combined exact-head 5e635310bddb5cbe02ba40e4a93ddfef2d1b9936 [CI 46406433842](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46406433842) passed dependencies, syntax, integration/regression and app-update steps. Squash merged d975445328e949aacca5ce8dd5e87ddbc5653113; Railway deployment 7be743c6-43e7-468f-9be5-e180e13d85d6 SUCCESS at 11:09:47 UTC matches main; original /data volume attached and no staged changes. Private scenario workspace deployed, not actual price agreement or full workbook parity. Read-only Settings confirms retail 85, trade 70, free one-way mobile miles 10, dynamic mileage 0.56; source Price Resolution B14:E15 and H8 formula structure independently rechecked. Direct HTTP /book and /hq/residential-tinting DNS failed in development environment. No real owner device acceptance inferred.

Residential estimates from #405 were private saved snapshots disconnected from public enquiries; canonical hq_work_records still require vehicle_id NOT NULL, so no fictitious vehicle or unsafe schema rewrite. Proposed explicit owner-only exact source-enquiry link/withdrawal from saved residential estimates, strict matching customer name/email/phone and residential service/open status, reviewed snapshot digest, idempotent revision history, stale and cross-customer rejection. No publication, agreement, booking, payment, vehicle or work creation, no change to original estimate or enquiry status. Synthetic HTTP regression tests pending CI/deployment. Next: design safe property-aware canonical work schema and all dependent queries before quote approval and job/timer conversion; customer-visible authenticated acceptance remains outstanding. Recovery retention/offline verification, exact approved historical manifests, independent bank evidence and full finance parity remain open. No actual records or workbook cells changed; no authority promoted.


## 30 November — residential enquiry provenance deployed; property quote publication and response

#353 independently confirmed merged. Sole open #407 exact head 5f5dba2ced73c9c5acfd89e68e7e7d04f41a0adb passed [Actions 46407023289](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46407023289) (dependency, syntax, integration/regression and app-update checks); patch reviewed and no review threads. Squash merge abe80074d36e2f3c4452c163f09b5339434042c0, Railway deployment 51c0826a-9cc3-43ca-8547-780ba98a88f6 SUCCESS at 11:58:27 UTC with matching commit; existing 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before/after, no staged changes. All 48 source workbook tabs independently enumerated read-only. Saved residential estimates can be explicitly linked to exact reviewed enquiries, withdrawn with history. No production DB contents or authenticated live UI inspected.

This branch addresses missing authenticated customer quote publication/response: owner reviews exact saved residential estimate, canonical recipient and current reviewed enquiry link, explicitly publishes immutable property/film description/selling total snapshot, and can withdraw while retaining response history. Customer account navigation leads to scoped estimate view with explicit accept/decline, permanent response visible to owner; current customer session is rechecked inside the SQLite transaction. Stale source revisions, changed identity/scope, duplicate publications, cross-account access and operation replay are guarded. No private source notes, calculation inputs or margins published. Synthetic HTTP regression uses real invitation/login and tests isolation, stale source, replay and unchanged job/vehicle counts. CI and deployment pending. This is a recorded customer estimate response, not owner job approval, confirmed appointment, payment, or final measurement; property-aware canonical work schema, conversion, timer and actual costing remain open (vehicle_id is mandatory in hq_work_records; never create fictional vehicles). Existing automotive work, finance and maintenance untouched. No actual records, workbook, migration or infrastructure configuration changed. Independent encrypted backup retention/offline verification and exact owner-approved import manifests remain prerequisites; prior reported import reconciliation, independent bank evidence and full authenticated owner/customer device acceptance remain unverified. No historical authority change. Next close exact-head CI and verify deployment, then property-aware canonical work integration or another high-value unfinished finance/recovery slice.


## 30 November — residential publication deployed; explicit installation scope and evidence

Independently checked #257, #258 and #353 merged, #408 sole open, main abe80074d36e2f3c4452c163f09b5339434042c0 matched successful Railway baseline before merge. Exact #408 head b44f7f81db03da5cb99b900391639b44644e06c1 passed [Actions 46414684423](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46414684423), including dependency, syntax, integration/regression and app-update checks; diff and review threads inspected. Squash merge 2a997caadbdcfbcf5e8a86a4f6c5fe62cf055465; Railway deployment f5a2934c-e876-4e2e-aca3-480c2bff7564 SUCCESS at 13:01:49 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 verified attached before and after, no staged changes. Source metadata independently enumerates 48 workbook tabs; read only. Customer residential publication and response deployed, live authenticated device acceptance unverified.

New branch completes a specific missing part of the residential quote workflow: owner explicitly records the customer-visible installation scope (included windows/rooms, exclusions, assumptions), frozen with exact publication and customer response; historical publications retain unknown scope, not retroactively inferred. Both owner and eligible authenticated customer can download exact publication/response PDF rather than a current calculator output. Owner historical PDF labels withdrawn or stale evidence; customer PDF follows same scope, freshness and account rules as portal view. No job, booking, invoice, payment, actual record or communication created. Synthetic tests extend authenticated publication lifecycle, cross-account PDF rejection, stale/withdrawn evidence, operation replay, private field allowlist and additive legacy schema. CI/deployment pending.

Property-aware canonical work conversion remains unfinished: hq_core_records.py _schema requires vehicle_id NOT NULL; list_work_records, search_work_records and read_work_record use inner joins to vehicles; quote approval also compares vehicle ownership. Do not create fictitious vehicles or bypass canonical job controls. Next implementation must inventory all dependent native work, quote, customer portal, timer, costing, finance and migration queries, then introduce tested property-aware schema and conversion without losing existing IDs or records. Existing automotive timer does not require rewrite absent a demonstrated regression. Actual production DB contents and owner/customer acceptance not inspected. Recovery custody/offline verification and separately approved exact import manifests, independent bank evidence and full formula parity remain open. No authority promoted.


## 30 November — 14:02 UTC concurrent workshop integration checkpoint

Independently confirmed #257, #258, #353, #410 and #411 merged. #409 original head 8b48f7cea38012587b40e8ea1806b8f2f70b64f3 passed [CI 46424926734](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46424926734) including dependencies, syntax, integration/regression and app-update checks; no review threads. Main advanced five commits to 78ea152584f689650e46781af2f0f78bc61d52fb (#410 timer presentation, #411 grouped customer job PDF/iPhone share). Railway deployment a18accd7-d553-4086-9323-8222c7940ee6 SUCCESS at 13:35:09 UTC matches main, original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached, no staged changes. All 48 workbook tabs independently enumerated read-only. All five #409 changed paths have identical base and current-main blobs, and the concurrent main changes affect disjoint paths including the CI workflow. Integrate #409 on current main preserving all concurrent code, then require full combined exact-head CI before merge. Grouped job PDF and timer presentation deployed by separate development; physical iPhone share and authenticated device acceptance are not verified here. No actual records, workbook cells, payments or infrastructure configuration changed. No production DB contents accessed, no authority promoted. Property-aware canonical conversion remains next meaningful workflow; avoid creating fictional vehicles or repeating timer presentation refinements. Recovery custody and exact manifest approvals remain separately required.


## 30 November — scoped residential acceptance evidence deployed; native Customer Cost Explanation

#353 independently confirmed merged. Sole open #409 exact head 0b0474a85a642beafed847baf70cde28de034471 passed [Actions 46434857816](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46434857816), all steps including integration/regression and app-update checks. Reviewed code patch and confirmed no review threads and current base 78ea152584f689650e46781af2f0f78bc61d52fb; squash merge 866f3497df27f07a2c10262a5ad9f33dfee9e1c1. Railway deployment e36bcb9a-1588-4aa1-8816-c83380fd1ead SUCCESS 15:00:19 UTC matching merge. Original 1024 MB /data volume confirmed before merge; no infrastructure changes initiated. The 48 workbook tab titles were independently enumerated read-only. Residential scope and acceptance evidence PDF code deployed; real customer acceptance and document use unverified. Direct /book and /hq/timer HTTP checks failed DNS resolution in development; no production DB contents accessed. No migration or authority promoted.

Canonical property work remains a substantial blocked dependency: hq_core_records requires NOT NULL vehicle_id and mandatory vehicle joins across lists/search/record reads; hq_native_work, hq_work_progress, hq_work_cost_overview and time/material/expense/finance/document paths also assume vehicle identity. Do not enable property conversion or rewrite the production parent table in the absence of verified independent recovery and tested dependent-table migration. Advance independent finance/workshop parity meanwhile.

Read-only workbook Customer Cost Explanation B11:B20 formulas independently inspected: actual labour hours × customer charge rate, combined materials + consumables, calculated work value minus discussed price, contribution after direct materials, effective hourly contribution. The native private cost overview had only planned selling labour and actual internal labour cost, not this actual charge-out comparison. Proposed new owner-only panel uses same SQLite read snapshot and existing editable canonical actual minutes, explicit customer rate, recorded material allocations and recorded job price; exact pence rounding and signed contribution, no assumed missing values, no baseline or additional cost double count. Links to the existing rate/time/material correction flows; no extra record or price change. Combined recorded usage is not evidence that all materials/consumables were captured or separated; historical source parity, VAT, overhead, supplier reconciliation and actual customer disclosure remain open. Also fix demonstrated defect in customer labour-only document where a saved rate with no actual time reported 0 hours/£0; now unknown. Synthetic HTTP and ledger regressions added; CI/deployment pending. No production customer, job, timer, payment, booking, stock, or workbook changes. Recovery custody and exact manifest approvals, independent bank evidence and authenticated owner/customer device acceptance remain outstanding. Next: exact-head CI, then property-aware migration prerequisites/dependent query implementation or remaining independent finance/operational parity.

## 30 November — 16:00 UTC measured material calculator and cost explanation integration

Independently verified #353 merged and #412 sole open. #412 exact original head 56d30c1ffee2457545b11f2e777c42c2442b286a passed [CI 46445803700](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46445803700), all dependency, syntax, integration/regression and app-update steps; no review threads. Concurrent #413 exact head cdf19aa785b85572867c8d1df3762c53901496e4 passed [CI 46454787662](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46454787662), merged ec897868aa3f838e6faf375cbac60ee6a46ae08a matching Railway deployment 2df9fe24-2292-4b7f-bdfa-1e3c03cfd0c3 SUCCESS at 15:55:12 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached; no pending infrastructure work. All 48 workbook tab names enumerated read-only. #413 supports reusable actual pack price/quantity and complete clearcoat kit, measured ml/g/units and direct paint cost, immutable basis and idempotent posting to existing job material ledger, with synthetic PDF/cost linkage and active-timer preservation tests. No automatic stock deduction, no invented prices; use tracked stock path separately, never double-enter. Actual owner-device acceptance, purchasing basis and historical material parity unverified. #412 becomes unmergeable after #413; combine their independent changes (including both persistent timer regressions) on latest main and require exact combined-head CI before merge. No actual records, timer sessions, workbook cells, bookings or payments changed. No production DB contents inspected; no authority promoted. Next property-aware work schema requires verified independent recovery before production parent-table changes; meanwhile progress remaining independent finance/calculation parity. Customer Bookings remains unchanged; authenticated device acceptance, recovery custody, exact historical manifests and independent bank evidence remain unresolved.


## 30 November — native cost explanation deployed; private affordability draft document

#353 independently confirmed merged. #412 exact combined head 3616f72920c27418be604d86d4bda41304333735 passed [CI 46457213636](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46457213636), including dependency, syntax, integration/regression and app-update checks; patch reviewed, no review threads, base ec897868aa3f838e6faf375cbac60ee6a46ae08a matched main. Squash merge 69a46865a5ef12174eedb69e9836b9487d05ce24; Railway deployment 900b3f3e-bafb-485d-809a-17a5d6dde3b4 SUCCESS 17:01:33 UTC with matching commit. Original 1024 MB /data volume was attached at start; no infrastructure changes initiated. All 48 source workbook tabs enumerated read-only. #412 native actual charge-out comparison and missing-time labour PDF fix deployed; real authenticated owner-device acceptance and complete cost/tariff parity not established. No real times or material prices inferred.

Read-only Business Affordability H12:H29/H32:H39 and H50 document-export link plus Cash Engine A4:I12 inspected. Native creditor-capacity already has versioned editable monthly/period observations and limited formula parity but no private printable saved-revision business affordability document. New branch supplies owner-authenticated, no-store PDF generation for exact saved input revision, current calculation model, observation window and retained partial-review provenance/exclusions, operating income/outgoings, separately disclosed funding/drawings, reported cash and shared modelled capacity. Every page marked PRIVATE DRAFT / NOT READY TO SEND / BANK DATA NOT VERIFIED; no external action, no creditor offer, no false send readiness, no new production records. Links to current and historical revisions; synthetic HTTP/formula regression tests pending exact-head CI and deployment. Category-level expenditure H32:H39, independent bank authenticity and full liability reconciliation remain unfinished; source rent/utilities and material categories do not have proved equivalent native splits. Preserve existing model and approval gates. Customer Bookings unchanged in this iteration; property-aware canonical work remains blocked on independent recovery verification and tested dependent schema migration. No authority promoted, no workbook cells or actual jobs/financial/legal records modified. Next: close draft document CI, then expense detail/category parity or another independent finance vertical slice; actual encrypted off-volume retention/offline verification and exact owner-approved historical manifests remain separate.


## 30 November — 18:07 UTC: affordability PDF deployed; core expense detail
PR #353 independently confirmed merged; #414 was sole open PR. Exact head
34fd5c5e248d5b40eaefa47598efad769b8afdf9 passed [CI 46468961692](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46468961692)
(dependencies, Python syntax, integration/regression and app-update steps);
patch reviewed and base matched main. Squash merged
71999f18d20e72e7bf870fd6cf5774cb10cc6316; Railway deployment
851db122-169e-49a0-951b-694b40bf1028 SUCCESS at 18:07:27 UTC, commit matches
main. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4
attached; no pending infrastructure changes. All 48 workbook tabs rechecked
read-only; Business Affordability A1:H50 formula headings inspected.
Owner can use Finance > Creditor affordability scenario (/hq/finance/creditor-capacity)
to download private current or historical saved-revision PDFs; no independent bank
verification or send readiness. Authenticated production acceptance not established.

This branch implements the missing editable **owner-reviewed monthly core expense
detail** for Business Affordability H32:H39: premises, fuel, tools/consumables,
paint/consumables, software, insurance and utilities, attached to immutable
scenario revisions. Explicitly confirm no overlap with growth/debt/other categories.
Known zero remains distinct from unknown; itemised total cannot exceed saved
core opex. Residual is labelled unitemised if any category unknown, otherwise
other core costs; no additional expense or capacity change. Historical PDF
regenerates from selected revision and current model, including the saved detail.
No automatic mapping from broad native categories or worksheet transactions,
no independently evidenced category-level averages or full formula parity:
workbook uses mixed source formulas and distinct labels. Synthetic HTTP tests
cover save/reload, invalid amounts, overlap guard, exact replay, stale revision,
partial vs complete, clearing, old revision preservation, PDF and auth.
New branch pending exact-head CI/deployment. No real records, bank actions,
customer bookings or workbook cells changed. Bookings unchanged; property-aware
canonical jobs require independent recovery verification and migration tests.
Next: complete CI, then independent bank evidence/reconciliation and exact
recovery/import approval, or another blocker-free finance/customer workflow.
No historical domain authority promoted.


## 30 November — 18:59 UTC: concurrent price-room integration checkpoint

#353 confirmed merged. #415 original exact head 0c76a16676172b73591e15470187b4e483cf86fe passed [CI 46481073740](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46481073740), including dependency, syntax, integration/regression and app-update checks; patch reviewed, no review threads. Concurrent #416 exact head 5f66dae1e0da9361be8e673773d0c9f840ef1b87 passed [CI 46483434562](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46483434562), merged 716d848f4b1fe51826464a5e600bb010ae823b2e, Railway aa8567bc-2a84-4f3f-9201-ccd99bad6f06 SUCCESS at 18:23:35 UTC matching main. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached, no staged changes; all 48 workbook tab names enumerated read-only. #416 provides private job-specific price-room scenario linked from native job card/timer, not a saved price or verified net profit. Code review identifies two independent pricing input risks: no saved planned rate falls back silently to £70 regardless of tier, and separate Sheets refresh form omits all existing scenario fields. Regress and fix these before treating this workflow as owner-accepted; do not overwrite actual job price. All five #415 changed files have identical base and main blobs; integrate on latest main preserving the price-room implementation and both test suites. Require combined exact-head CI before merge. No actual records, source workbook cells, bookings, payments or infrastructure configuration changed in this run. No production database contents or authenticated owner/customer device acceptance verified, no historical authority promoted. Recovery custody/offline verification, bounded manifest approval, property-aware canonical work and independent bank reconciliation remain open. Bookings unchanged.

Price-room regression correction included in this combined branch: absent planned sale rate now remains unknown/blank and must be explicitly reviewed rather than silently assuming trade £70; saved rates (including explicit zero) are retained. The Sheets assumption refresh now submits the same planning form, changes only monthly overhead/billable capacity, preserves other entered fields on success/failure, and rejects a stale job revision before calling the provider. Added synthetic owner HTTP regression for known/missing rates, refresh success/failure, stale revision, no automatic calculation and unchanged canonical work revision. Combined branch CI pending; neither this fix nor affordability detail claimed deployed.


## 30 November 20:00 UTC — concurrent finance overview and combined affordability integration

Independent audit: main `269056146e4bcc789b11ff5cf71460604712d1dc` is Railway deployment `be24cd96-04bb-4215-a26c-befa62d29fc2` SUCCESS at 19:59:04 UTC, existing 1024 MB /data volume attached, no staged work. #353 remains merged. #417 (CI 46499104795) and #418 (CI 46500667970) merged and deployed: private visual cash movement and source job/tier charts, separate native classification, retained statement and read-only worksheet evidence. Neither the Monzo Live Feed worksheet nor quoted/completed job values establish independent bank receipts, verified balance or migration authority. Owner/device acceptance is unverified. All 48 workbook tabs re-enumerated read-only.

#415 prior exact head d07a7826f477c79614ef1ce29afe0b87fdf35fd9 passed CI 46490788806 (dependency, syntax, integration/regression and app-update checks); no review threads. Latest main moved through #417/#418; compare confirmed their seven files are disjoint from #415's eight modified files. Combined tree based on exact current main retains all visual finance changes and the reviewed affordability expense detail + job negotiation fixes and synthetic tests. Require new exact-head full CI before merge; no new production records, workbook writes, actual bank verification, migration/cutover or external actions. Next: close combined #415; use retained statement and native matching for independent bank reconciliation, preserve separate cash/quoted figures; property-aware canonical work still requires independent recovery evidence before parent schema changes. Customer Bookings unchanged; device acceptance and bounded manifest approval remain open.


## 30 November — #415 deployed; source job coverage defect found and corrected in review branch

#415 combined exact head 8eccf3f080e7fe73f8bf6237f252b319b286522b passed full CI 46502143653, no unresolved reviews; squash merged 34aa1cbb056d30df685f7a6546b3f707fa5c815b, Railway 91b45424-887a-41d8-84c6-18819c33a873 SUCCESS 20:06:12 UTC. Native expense breakdown and pricing refresh fixes deployed; no real owner acceptance, bank reconciliation or historical authority established. #257/#258/#353 confirmed merged; #381 records earlier owner-authorised import (seven identities, six postcodes), not re-imported or independently reconciled here.

Read-only schema/locale check of Jobs!A4:R1000 and Monzo feed header ranges A7:I7/S7:U7: en_GB workbook, 76 source job IDs in bounded range, no duplicate IDs, 30 Paid/Completed statuses; prior visual source adapter silently omitted 17 because date or price was not numeric (16 text dates, one blank date/price). A malformed date also exists; never infer its meaning. This branch supports explicit UK slash dates and ISO dates, retains invalid/missing date or price as excluded review evidence, shows selected-period coverage and unassignable dates separately, and marks legacy cache as unknown coverage until successful refresh. No actual source values, job IDs or financial amounts committed. Synthetic regression tests cover exact date formats, invalid dates, unknown prices, zero vs missing, date filters, no quoted work, cache upgrade failure and separate source values; full CI required. Not cash receipt attribution. No actual data modification, booking or payments. Next: independent bank statement comparison and verified allocations; property-aware job work remains gated on independent recovery, owner-approved manifests and actual device acceptance. Customer Bookings unchanged.


## 30 November — historical finance coverage deployed; missing statement movement capture

Independent checks: #353 and #419 merged; no open PRs at start. #419 exact head e541e6d5135e77f58fec24b633606d89e41367ff passed [CI 46504838387](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46504838387), including dependency, syntax, integration/regression and app-update checks. Main 5b068fee32f089cc3f4e4f421f6781d990df3773 matches Railway deployment b1c7a1b4-2326-423e-86fc-0859f1ca5288 SUCCESS at 20:21:13 UTC; existing 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached, no pending infrastructure work. All 48 workbook tabs re-enumerated read-only. Historical job chart date/price coverage and duplicate visual summaries corrected in deployed code; no independent receipt attribution or authenticated device acceptance.

The retained bank-statement comparison only linked pre-existing native movements: missing movements required retyping into another screen, risking duplicate or mis-signed entries. Proposed single-movement native creation uses exact retained source ID, UK date and signed pence, owner-entered description and explicit digest-bound confirmation; creates an unclassified/unreviewed transaction, history, account attribution, comparison and permanent origin atomically. Existing or archived same-date/amount records (including other accounts), prior comparison history and reserved evidence block creation; deliberate conservative limitation for genuinely distinct same-day equal-amount movements. Idempotent exact replay, source identity retained after withdrawal, no automatic receipt/invoice allocation, verified balance or bank authentication. Use existing classification and account/comparison re-review after editing; use native archive/restore rather than deleting origins. Synthetic storage and owner HTTP tests added, CI/deployment pending. No actual transaction, source workbook, job, booking or payment changed. Customer Bookings unchanged, authenticated owner/customer acceptance and independent encrypted recovery remain open. Next: close exact-head CI; independently evidenced bank/processor reconciliation and approved historical import; property canonical schema work remains gated by recovery. No historical authority promoted.


## 30 November — 22:00 UTC: concurrent spending reader and statement capture integration

Independent audit: PR #353 merged; #420 remains sole open PR. Its original exact head 55c2c495a4b3e45414c5d351b8e91a308fcd6770 passed [CI 46512386950](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46512386950), including dependencies, Python syntax, integration/regression and app-update checks; no review threads. Concurrent #421 and #422 are merged, their original-head CI runs 46517436704 and 46517973193 successful. Latest main dbe0900e7c2ef9c861599392801dff7378324423 matches Railway deployment 99e7fc58-e513-4d46-b217-cbf0e446097d SUCCESS at 21:35:08 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached; no staged infrastructure changes. All 48 workbook tab titles re-enumerated read-only. #421/#422 add private worksheet-sourced spending/payee breakdowns and evidence-based review suggestions, including blank optional cell handling; not independent bank authentication or verified savings.

All five #420 files have identical base and latest-main blobs; #421/#422 changed 17 disjoint files. Combined branch retains both sets of changes and existing regression suites; require fresh exact-head full CI before merge. Statement-to-native capture remains pending until combined deployment. No real transaction, booking, customer, timer, financial/legal record or workbook cell changed; no production DB contents inspected. Customer Bookings unchanged by this combined patch; authenticated owner/customer acceptance, independent recovery custody and bounded manifest approval remain open. Native and source spending are distinct; no actual receipts, reconciled balance, migration authority or savings are inferred. Next: close combined CI, then verify actual independently evidenced allocations and complete remaining workflows rather than repeating timer styling.


## 30 November — 23:05 UTC: statement capture integration against current production

Independent audit: #257, #258, #353, #421 and #422 are merged; #420 is the sole open PR. Its previously combined head 67d680ebd35aa69e8208f02df340b9964e9a863e passed full [CI 46522615362](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46522615362), but is behind current main; do not merge on old CI. Concurrent #423–425 deployed; latest main da11d0c1dba2ac82bab8ecbe6e02091efeb71f6f matches Railway deployment c4f2611f-59d2-4de7-a13e-030350de915b SUCCESS at 23:02:01 UTC. #425 exact head 06c21d0c94c9c13481d991d9f08d94b6cc576550 passed [CI 46532582035](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46532582035). Original volume 540528d1-3953-4737-9d92-3c861575c5d4 remains attached at /data (1024 MB), no pending infrastructure changes. Workbook metadata lists 48 tabs, read-only. All five #420 paths were verified byte-identical by blob SHA between its previous base and current main. Combined change preserves concurrent PDF/mobile, price-band, timer actuals, historical job browsing and expense-calibration features and their tests; fresh combined CI required. Added explicit archived duplicate and source-reservation regression coverage to #420. Statement capture remains pending until combined deployment. No live data or workbook changes and no migration or financial authority granted.

Acceptance order remains: (1) close #420 against current main; (2) independently retain and verify encrypted recovery (HQ Private recovery > Save private backup and check isolated restore; download encrypted copy with public key only; verify offline); (3) inspect prior approved customer/postcode manifests before preparing another exact bounded import; (4) independently authenticate bank evidence and reconcile actual receipts, supplier payments, transfers and settlement, not workbook totals alone; (5) residential property-aware job conversion remains a real workshop gap, dependent on recovery before schema changes; (6) complete owner/customer device acceptance, legal/inventory/staff/maintenance historical reconciliation and notification integration. No repeated timer cosmetic work. Customer Bookings unchanged by this patch; owner/customer acceptance, real persistence after production restart, migrated/reconciled history and domain cutover remain unverified.


## 30 November — 23:11 UTC: close outstanding statement capture; classify at capture

Independent audit: #257, #258 and #353 merged; #420 was the sole open PR. Exact combined head c701a2c6593576e2b1f577dfe1343da2219fed71 passed [CI 46533682116](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46533682116) (dependencies, Python syntax, integration/regression and browser behaviour); reviewed patch, no review threads, zero commits behind main da11d0c1dba2ac82bab8ecbe6e02091efeb71f6f. Squash merge f1f3dfb8afaaa472b55a79fd8631c91eef4151f0, Railway deployment 045e44fd-2d2b-40f9-ab86-7bd4db4c9a84 SUCCESS 23:11:13 UTC, same commit; original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 remains attached, no staged infrastructure work. All 48 workbook tab names enumerated read-only. #423–425 independently confirmed merged; their deployment history was inspected, and #425 CI 46532582035 passed. Those updates include phone navigation/grouped jobs, saved labour and revised job costs, branded PDFs and mobile preview, source pricing bands, historical job comparison and owner-reviewed expense allocations. Actual authenticated device acceptance and source parity remain separate.

#420 deployed: Finance > retained statement > Compare statement to native transactions > Review missing native transaction > explicit confirmation; one unclassified native movement with original source, account assignment, history and duplicate guard. Not bank authentication, cash balance reconciliation or receipt settlement. New branch closes a concrete workflow gap: a subsequent classification edit changes the native revision, making the just-created statement comparison and account assignment stale. Allow explicitly selected native category at the initial exact preview and save, including reviewed state, in the same atomic operation; default remains unclassified. Validate category and known sign constraints, bind category to approval/replay and original history, never infer classification or receipt/payment allocation. Synthetic regression and HTTP tests for changed category, invalid direction, exact replay, existing default and provenance; CI/deployment pending. No production records or workbook cells altered. Customer Bookings unchanged; authenticated end-to-end acceptance, residential canonical conversion, independent encrypted recovery custody, bounded import manifests, independent bank reconciliation, legal migration and notifications remain open; no authority promoted. Next after CI: actual statement coverage and confirmed customer-receipt attribution, not repeated presentation refinements.


## 1 December — 00:06 UTC: combined capture and distinct equal-amount statement movements

Independent audit: #353 is merged; #426 only open. #426 exact head f0003b28f10dc7541bd9d2c9ef6cc9e1db36cafb passed [CI 46534431880](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46534431880), including dependency, syntax, integration/regression and browser tests; no review threads. Concurrent #427 deployed at 23:39:04 UTC: main 00408613fb3543ac7005dde9fcaab819b6846d46 matches Railway f8484ab5-e6ec-451d-9de5-6b5531b71d29 SUCCESS. Its five changed files are disjoint from #426; verified all five #426 base/current-main blob SHAs identical. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached; no staged infrastructure changes. Workbook metadata enumerated 48 tabs read-only. #427 historical selected quote-price totals are not verified receivables.

The combined branch also closes an actual reconciliation dead end in #420: two distinct retained statement movements on the same UK day with identical signed pence previously could not both be captured. Permit the second only when every same-date/amount native record is already accounted for by a different exact current comparison in this very statement. Bind the comparison identities to the explicit creation preview; stale, withdrawn, archived, other-account or unlinked candidates still block. No automatic deduplication, source mutation, bank authentication or receipt/invoice allocation. Synthetic regression covers distinct IDs, unresolved extra candidate, stale and withdrawn comparison, changed proof and replay. Full combined exact-head CI required before merge. No live transaction, workbook cell, booking or actual work record modified. Actual off-volume encrypted recovery, bounded import approval/reconciliation, property canonical job conversion, independent bank evidence and authenticated Bookings acceptance remain open; no authority promoted. Next: close combined CI and actual receipt attribution using retained evidence, without repeated timer styling.


## 1 December — 01:06 UTC: statement capture classified at source; receipt-to-service reporting

Independent audit: #353 closed/merged, #426 sole open at start. Exact head 0a6d014b7334f38cf4a5af7882507e6dc2e6c586 passed [Actions 46542701337](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46542701337), all dependency, Python syntax, integration/regression and browser steps; no review threads, base 00408613fb3543ac7005dde9fcaab819b6846d46 matched main. Squash merged 7047730890ac3d3272c4054618d450677aeee9a0; Railway fe93f3ee-a100-4c86-b5db-1eee9190056e SUCCESS 1 December 01:06:05 UTC with same commit. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 confirmed attached before merge, no staged work; all 48 workbook tab titles independently enumerated read-only. Classified capture and distinct equal-amount statement movements now deployed; no owner-device acceptance or actual bank reconciliation established.

Proposed native monthly target report adds gross direct customer inflow attribution by current canonical job service using only current exact retained statement-to-reported-invoice-allocation evidence (single or grouped). Sum only exact allocation pennies, preserve missing job/service and unmatched movements, exclude stale links, unreviewed amounts, refunds and processor settlements. Current service labels are not historical classifications. Conserves direct cash; no addition to cash totals, no inferred payment from completed jobs, no independent bank verification or net service profit. New synthetic tests cover grouped allocation conservation, missing job, stale review, unknown and private UI. CI/deployment pending. No real records, workbook cells, bookings, payments or communications modified. Customer Bookings unchanged; authenticated device acceptance, independent recovery custody, exact historical manifests and reconciliation remain open. No historical authority promoted. Next: complete CI, then actual bank authentication, receipt/refund/processor allocation coverage and property canonical job management following recovery; no repeated styling.


## 1 December — 02:00 UTC: receipt attribution release and refund service coverage

Independent audit: #353 merged; #428 was sole open PR, exact head 042f9a2fa58fdc4b80034f0614ea0759e3646b34, zero commits behind main, no review threads. [CI 46550833127](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46550833127) completed successfully (dependencies, syntax, integration/regression and browser behaviour). Reviewed patch and squash merged 139442d4198b51126049c77ec0a6610212ca9628; Railway deployment cbb5859b-e30c-4435-8e38-369b509147f7 SUCCESS at 02:00:11 UTC, exact main commit. Initial Railway inspection showed existing 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 and no staged changes. Workbook metadata lists 48 tabs read-only.

Monthly owner report now separates gross positive direct customer receipts attributed to current canonical job services from unmatched and missing job/service amounts. Refunds and processor settlements are excluded from that gross figure. This branch closes the missing refund-period reporting slice using existing current retained refund-to-receipt evidence. Attribute the exact negative movement magnitude only if all original invoice allocations identify the same nonblank current job service; mixed or missing services remain explicitly ambiguous, not prorated. Count refunds by their own movement date even when the receipt predates the period. Separate unmatched/stale evidence, conserve cash, no new cash posting, credit note, invoice adjustment or service profit inference. Synthetic tests cover single/grouped receipts, mixed and missing services, stale links, prior-day receipts, unchanged cash and private UI. CI/deployment pending for this branch.

No actual records, workbook cells, bookings or payments changed. Production database contents and authenticated owner/customer acceptance not verified. No bank authentication, historical reconciliation or authority promoted. Remaining acceptance: independently retained encrypted recovery with offline restore verification before property-aware schema work; exact bounded historical manifests and explicit approval; independent bank/processor evidence, settlement/refund allocation and profitability parity; customer Bookings device acceptance (unchanged this run); historical maintenance/inventory/staff/legal reconciliation and notifications. Next: close exact-head CI; complete processor receipt attribution without double counting and continue blocker-free operational workflows. Avoid repeating implemented timer work.


## 1 December — 03:00 UTC: refund release and payout service membership

Independent audit: #353 closed and merged; #429 sole open PR at start, base 139442d4198b51126049c77ec0a6610212ca9628 matched main, exact head ce56a5f7286259e2846ff72366071ef7f6be3c33, mergeable clean and no review threads. [Actions 46557902313](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46557902313) passed dependency, syntax, integration/regression and browser tests. Reviewed patch, squash merged b79e2d02db20984d38576b398a89652ba76aecec. Railway 5df7f328-763f-4bd8-980a-665909298eba SUCCESS at 03:00:07 UTC with same commit; original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached, no staged infrastructure changes. All 48 workbook tab titles independently enumerated read-only. Refund service reporting is deployed, owner acceptance and actual refund reconciliation are not verified.

Proposed next slice attributes gross from existing matched native processor settlement movements to current canonical job services, using retained exact Square single/grouped payout membership and rechecking current invoice allocation and provider observation revisions. Separate DNA without invoice members, stale/missing or overlapping membership, and missing jobs; conserve gross pennies, do not allocate fees by guesswork, do not add to native cash, direct receipts, target progress or profit. Synthetic membership, stale/duplicate and missing-job tests plus existing retained DNA statement-to-native route test and owner-only report checks. CI and deployment pending for this branch. No production business records, workbook cells or provider actions modified.

Customer Bookings unchanged; fresh public/version/private URL requests could not resolve production hostname in runner, so authenticated device acceptance remains unverified. No historical domain promoted; independent recovery custody/offline verification, exact prior and next historical manifest verification, actual bank/processor reconciliation, fee and cost parity and property-aware canonical work remain outstanding. Next: close exact-head CI; progress complete profitability/actual reconciliation with owner-reviewed evidence or independent operational workflow. Existing core timer work remains deployed per ledger, no new timer defect established. No approval to import, restore or send communications.


## 1 December — 04:06 UTC: payout attribution deployed; exact withheld-fee coverage

Independent audit: #353 closed/merged; #430 was the only open PR at start, base b79e2d02db20984d38576b398a89652ba76aecec matched main, exact head c149b7d47351000aa816a16988e438e57af23888, zero behind, no review threads. [Actions 46565584642](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46565584642) passed dependencies, Python syntax, integration/regression and browser behaviour. Reviewed patch and squash merged 18bdf4fae54a2aa446bff607b6a1954d8cd0c2ac. Railway 048dd577-bf40-4013-8557-4a1e3a2bf8f9 SUCCESS at 04:06:46 UTC with same commit. Existing 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before merge, no staged infrastructure changes; 48 workbook tabs enumerated read-only. Gross payout service attribution deployed, actual bank/provider reconciliation and authenticated device acceptance still unverified.

This branch adds exact withheld-fee service attribution within the existing monthly report. A fully current, single-service Square payout can assign its exact documented withheld fee without proration; mixed-service payouts can assign only the retained per-payment fee reviews that still match current evidence. Missing, changed, overlapping or unknown job memberships and unsupported DNA allocations remain explicitly unattributed; known amounts plus unallocated amounts conserve the matched fee total. Separately debited fees, cash movement, target and profit are not changed. Synthetic tests cover single and mixed services, stale and changed fee evidence, overlap, missing amounts and owner-only display. CI/deployment pending. No actual transaction, workbook, booking, payment, customer or job changed.

Next actionable gates: owner retains encrypted recovery copy and verifies isolated offline restore before property-aware canonical schema work; verify prior bounded manifest and prepare next exact historical approval, independently evidence bank statements and provider allocation coverage. Do not infer receipts, authority, or actual profit from reports. Customer Bookings unchanged; authenticated acceptance remains unverified. Core timer not changed absent demonstrated regression. Remaining operational acceptance and historical reconciliation as in backlog.


## 1 December — 05:05 UTC: failed fee-report regression diagnosed and corrected

Independent audit: #353 closed/merged; #431 sole open PR; main 18bdf4fae54a2aa446bff607b6a1954d8cd0c2ac, Railway 048dd577-bf40-4013-8557-4a1e3a2bf8f9 SUCCESS, 1024 MB original /data volume still attached, no staged changes. All 48 workbook tab titles re-enumerated read-only. Exact #431 head c6eaaea04376cdc161471570dae49e8ebb8ba87a failed [Actions 46573532024](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46573532024): 978 tests run, one failed; browser tests skipped. Job 142390229325 shows the previous DNA settlement HTTP test compared an entire dictionary without the four new fee fields. It correctly reported 50p of retained withheld fees as unattributed, with zero attributed and no service groups. Updated the exact expected contract and added assertions that stale native comparison yields unknown (None), not zero, for all fee totals (commit 7dae0e253962e838e8f720fea6cd94ae450d3421). No production code or permission relaxed to make tests pass. Require fresh full exact-head CI, then merge and verify Railway. No new actual reconciliation, owner acceptance, historic authority or production record changes.

Priority after release: stop subdividing cash attribution into cosmetic refinements; establish owner-approved independent recovery and exact historical batch evidence, or advance a complete blocker-free customer/operational workflow. Keep independent bank evidence and actual cost/revenue parity as explicit incomplete gates. Public Bookings unchanged; no new authenticated device acceptance. No live bookings, messages, imports or financial actions performed.


## 1 December — 06:05 UTC: fee release verified; native maintenance cadence roll-forward

Independent audit: #257, #258, #353 and #431 confirmed merged; no open PR at start. #431 corrected [CI 46580577628](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46580577628) job and all steps successful (dependency, syntax, integration/regression and browser behaviour). Main a118b52b0e139ee7f0d0d145a6b0c8504e8ada34 exactly matches Railway deployment 5ccc400e-55f3-4355-8afc-404c0b5e7dd4 SUCCESS at 05:08:38 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached, no staged changes. All 48 workbook tabs enumerated read-only. Actual independent bank reconciliation, cost parity and owner device acceptance remain open.

Property-aware canonical work and actual historical import remain recovery-gated. Independent blocker-free operational/customer slice: existing plan editor had only manually entered next-due dates despite linked completed visits. Proposed owner-only exact preview and explicit save derives one indicative date from latest linked completed native visit and recorded cadence (monthly calendar-clamped, weekly/fortnightly/four-weekly), refuses exhausted, inactive, on-request or future-visit cases and does not overwrite a later manual due date. Transaction revalidates plan/visit/link evidence, preserves source basis in private revision audit, exact replay has no additional write. Existing shared customer plan displays the revised indicative date and requires fresh acknowledgement, not a booking. Synthetic HTTP regression covers consent, auth/CSRF, month-end, stale visit correction, retry, audit, unchanged work/visit counts and account isolation; CI/deployment pending. No live data, workbook, payments, messages or bookings touched. No historical authority promoted. Next: close exact-head CI; verify deploy; independently retain and verify encrypted recovery (Private recovery > Save private backup and check isolated restore; download encrypted copy using public key, verify offline), then reconcile prior manifest and prepare next bounded approval. Continue separate operational gaps if recovery blocked; authenticated full Bookings acceptance remains outstanding.


## 1 December — maintenance cadence release and plan-to-visit workflow

Independent run evidence: #353 closed/merged, #432 sole outstanding PR at start; exact head 22bac8337fe89a50dba4105c1f436f73854be9fa passed [Actions 46588100196](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46588100196), job 142438851634 all steps successful (dependencies, syntax, integration/regression and browser behaviour). Squash merge 108c081d440a265924221ceeb1ef9e20338dc735; Railway aa7c3bec-732e-472e-84ca-2abfedca97e8 SUCCESS 07:01:25 UTC with matching commit. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 verified attached before merge, no staged changes. All 48 workbook tab names rechecked read-only. Native maintenance plan editor now offers exact indicative cadence save from linked completed visits. This is deployment evidence, not owner-device acceptance.

Next independent native workflow: from an active non-exhausted maintenance plan, prepare a provisional visit in the existing native visit editor with current customer, vehicle, service, indicative due date and planned price. Owner enters time and reviews date, expressly saves; customer sharing defaults off. Save revalidates plan revision, eligibility and terms in the write transaction; only planned stage and no actual minutes permitted at creation through this path. Exact replay uses the same native visit and source provenance; the creation audit records plan id/revision, not an entitlement linkage. Existing explicit completed-visit link remains required to consume a visit. Synthetic tests cover owner authentication/CSRF, stale revision, changed terms, persisted planned visit, repeat submit, unchanged plan and work count, customer isolation and subsequent completion/link. This PR awaits CI/deployment. No provider calls, real appointments, customer records, receipts, historical imports or workbook edits performed by development. Direct HTTP for /book and /hq/maintenance/plans failed DNS in the execution environment; owner/customer authenticated acceptance and live record persistence remain unverified. Historical recovery and exact manifest approval are still prerequisites for remaining import and property-aware canonical work. Next: merge only with fresh green CI, verify Railway, complete independent recovery and manifest evidence or a separate blocker-free operational workflow. No authority promotion.


## 1 December — plan-to-visit deployed; native multi-person staff allocation

Independent audit: #353 closed/merged, #433 sole open PR at start. Exact head 7984a451cf7f10a9ab3e32a6411bfec3e780e7c5 passed [Actions 46595366501](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46595366501), with dependencies, Python syntax, integration/regression and browser steps successful; no review threads, zero behind main. Reviewed patch and squash merged 42a1ce82a93f7ffe35696e91b6a6ae8acdf6911d; Railway deployment 1058f5c6-6505-478f-ae6c-af5e5c8bd3c6 SUCCESS at 08:05:23 UTC, matches main. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before merge, no staged changes; 48 workbook tab titles enumerated read-only. Plan-to-provisional-visit creation now deployed; owner/customer device acceptance and actual maintenance history reconciliation remain unverified.

Independent staff workflow gap: existing native allocation supported only one planned lead. Proposed owner-only job team editor retains optional lead plus up to 20 distinct active supporting staff on the same existing canonical job, saved atomically under the existing allocation and work revision guards, private event history, exact replay and archive guard for both lead and support. Older lead-only submissions retain supporting allocations rather than clearing them. Staff directory displays planned team, closed/archived jobs remain read-only. Additive table created by existing schema initializer; no historical backfill or real staff assignments performed. Synthetic regression covers multi-person save/reload, duplicate/unknown/archived people, stale revision, retry and legacy compatibility; full CI and deployment pending. This is planning only, not availability, timesheets, wages or payroll. No real record, Sheets cell, appointment or message modified. Customer Bookings unchanged; current HTTP requests for /book, /api/hq/version and /hq/staff failed DNS in runner, so production authenticated acceptance remains unverified. Next: close exact-head CI, verify deploy and progress independent recovery/manifest, bank reconciliation and remaining customer acceptance. No historical authority promoted.


## 1 December — staff team deployment verified; customer pending enquiry withdrawal

#353 confirmed closed/merged; #434 was sole open PR. Exact head 5f972e4ec68b066741cc0f96d0048e37e86b2bb1 passed [Actions 46604079245](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46604079245), job 142492295966, all dependency/syntax/integration/regression/browser steps successful; no review threads, zero behind main. Squash merged 14f5d5d65e4257606cdbf2c45db16cd7de1b3264; Railway 68a84ce9-02d2-4f91-b14c-051f52cf485e SUCCESS 08:59:11 UTC with matching commit. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 confirmed attached before and after, no staged changes. All 48 workbook tabs rechecked read-only. Planned job team editor deployed; no actual team allocation, attendance or payroll verified.

Customer Bookings gap confirmed in hq_service_quotes.py and both enquiry templates: submitted/reviewing enquiries could only be closed by owner, and the customer had no withdrawal action. Proposed explicit authenticated withdrawal of an exact pending unlinked enquiry revision, using existing closed state and distinct append-only customer_withdrawn event (no schema change). Rechecks active session under write transaction, customer/vehicle ownership, revision, no native work link; exact replay is harmless, quoted/linked/final requests cannot be withdrawn through this route. Customer and owner see the distinct withdrawal state, original notes and evidence retained, no reopening or conversion of withdrawn request. Synthetic HTTP regression covers owner review race, consent, CSRF, revoked session, cross-account isolation, exact replay, quoted request rejection and unchanged native work count. CI/deployment pending; no real customer enquiry, booking, staff, finance or Sheets records changed. Fresh requests for /book, /api/hq/version and /hq/staff failed DNS in runner; authenticated device and restart acceptance remain unverified. No new historical authority. Next: complete exact-head CI and deployment, then independent recovery retention/offline verification and exact manifests (inspect prior reported imports before any new approval), independently evidenced bank and affordability reconciliation, remaining operational/customer acceptance. No timer rewrite without a demonstrated regression.


## 1 December — 10:07 UTC: customer withdrawal release and quote-session consistency

Independent audit: #353 and #435 confirmed merged; no open PRs at initial check. Exact #435 head 35997a6e8484675f0ed7363c41ee0c579aa39985 passed [Actions 46612477928](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46612477928), job 142520950534 (dependencies, Python syntax, integration/regression and browser behaviour). Main 7f9e4035e79767e10ae0b274861aa49b17df4039 exactly matches Railway 16dc1b86-8e3c-4688-b019-9e6720c097ae SUCCESS at 10:07:18 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached, no pending infrastructure changes. All 48 workbook tabs enumerated read-only. Pending unquoted enquiry withdrawal is deployed, not owner/customer device accepted.

Concrete security gap in same customer workflow: route-level session validation preceded the write lock for new service enquiries and reviewed/native quote acceptance or decline, while withdrawal alone rechecked revocation and expiry inside the transaction. Proposed fix binds all three HTTP mutations to the same active customer session within BEGIN IMMEDIATE, including before replay. Synthetic HTTP regression simulates revocation between authentication and transaction and asserts zero new enquiries/responses and no native decision; fresh login can submit and accept both types. No new booking, job conversion, payments, schema change or provider action. CI and deployment pending for this branch.

Recovery verifier already exists at verify_hq_recovery.py; do not rebuild it. Owner must independently retain the encrypted file and separate private key, run that existing verifier offline and retain result before further recovery-gated import/property work. Exact bounded import manifests and reconciliation, bank/provider evidence and profitability parity, full authenticated Bookings/device and restart acceptance remain outstanding. No real records or workbook cells modified, no historical authority promoted. Next: close CI/deployment; progress remaining owner-facing editable operational or finance gap rather than repeatedly refining customer withdrawal/session checks; require actual recovery evidence for gated migrations.


## 1 December — 11:00 UTC: customer session protection deployed; supplier evidence selection

#257, #258 and #353 confirmed closed and merged. #436 was sole open PR. Exact head d760fef55d3d1a8de43322384d8f317e1936300a passed [Actions 46624361938](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46624361938), job 142562060794 (dependency, syntax, integration/regression, browser steps all successful), zero behind main and no reviews/threads. Squash merge c6fc795422502ba4f344622b4124a765ea21914a; Railway deployment 831ec99b-4dec-4942-956a-dbd918164613 SUCCESS at 11:00:56 UTC, identical to main. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 remains attached, no staged changes. All 48 workbook tab titles independently enumerated read-only. Customer enquiry and quote writes now recheck active session in the write transaction; no authenticated device acceptance or actual customer records changed.

Remaining owner-facing reconciliation gap: supplier statement link editor required manually copying exact 32-character native transaction ID. This branch proposes direct owner selection of eligible whole expense movements for each existing reported payment allocation, displaying description, category, account and retained source, using the same authoritative exact preview validation for discovery and again at save. Equal-date/amount matches remain separate choices, none selected automatically; stale, archived, unclassified, unmatched, split or reserved evidence is excluded. Manual ID path and existing explicit preview/confirmation, revision checks, replay and withdrawal retained. Synthetic regression for eligibility, ambiguous equal amounts, stale/reserved evidence, no discovery writes and owner HTTP preview/save/reload added; CI and deployment pending. No new transaction, supplier payment, bill balance adjustment, external message, booking, or live data change. This is owner-reviewed evidence only, not independent bank authentication, split supplier settlement or verified payment.

Recovery gate remains: use /hq/migration/recovery to save an explicitly authorised snapshot, retain encrypted copy independently, run existing verify_hq_recovery.py offline and retain verification outcome. Retrieve exact prior manifest/reconciliation before next bounded import; previous owner session reported seven identities, six postcodes and J0013/J0066 review drafts, not full history authority. No additional import approved. Direct production and GitHub HTTP/clone DNS failed in runner; owner/customer device and live restart acceptance remain unverified, though Railway and GitHub connector evidence succeeded. Next: exact-head CI for this workflow, then independently evidenced supplier/bank reconciliation, property-aware work only after recovery gate, historical/legal parity and full Bookings acceptance. No new authority; timer unchanged absent demonstrated regression.


## 1 December — 12:03 UTC: supplier evidence selection deployed; atomic job expense correction

Direct PR metadata confirmed #353 merged and #437 open despite empty open-PR search results. Reviewed exact #437 head 0561e80fbf0b24d41919c6fd67a242abb2807e20, zero behind main, mergeable, no review threads. [Actions 46632639687](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46632639687) (job 142590878035) passed dependencies, Python syntax, integration/regression and browser behaviour. Squash merge 80acea08c673c3c8264cd1ab9d1b9f54331906fe matches Railway cb20ffc8-c886-490c-b877-a5704b8445fb SUCCESS at 12:03:32 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 still attached; no staged infrastructure changes. All 48 workbook tabs enumerated read-only. Owner-reviewed supplier evidence selection deployed; actual independent bank authentication, settlement and owner acceptance are not established.

Confirmed workshop cost workflow defect in hq_work_expenses.py and its template: unlike materials and labour, an existing unknown or mistaken expense amount could only be reversed and entered again in two independent writes. Proposed branch provides a direct owner-only correction form for the existing expense allocation: exact pounds/pence or unknown, mandatory corrected evidence/reason, atomic replacement and canonical revision increment, old source evidence retained and old/new IDs and amounts in audit, exact active replay harmless, different or superseded replay rejected. The cost overview uses the single active replacement without double counting. Archived or closed jobs remain locked (also enforce existing archive state for new expense and reversal paths); no lifecycle, timer, invoice, cash or provider change and no schema change. Synthetic authenticated HTTP regression covers unknown-to-known, known-to-zero, stale/conflicting/replayed operations, retained history, cost report, archive and privacy. CI/deployment pending. Owner path: existing job > Combined costs > Other expenses and overhead > Correct actual cost on an active allocation > enter revised amount and evidence > Save corrected cost. Real records not touched.

Customer Bookings unchanged; /book, /api/hq/version and /hq/finance/command direct HTTP failed DNS again. Authenticated owner/customer acceptance and real restart persistence remain unverified. Recovery gate and exact historical manifest/reconciliation remain outstanding: use existing Private recovery screen and offline verifier with independently retained encrypted copy and separate private key, verify earlier bounded manifests before any further approved import. No new historical authority, actual bank reconciliation, full profit, legal parity or notification acceptance. Next: close exact-head CI and verify deployment; progress complete remaining operational workflows and bank/cost parity, do not repeatedly refine core timer or already-deployed attribution. No actual business records, Sheets cells, payments, bookings or messages modified.


## 1 December — 12:59 UTC: job expense correction deployed; service contribution coverage

Independent audit: PRs #257, #258 and #353 confirmed merged, #438 sole open PR at start. Reviewed #438 patch, exact head ebacc7edceb3a485c2fe27a20f52ba6d3e9ec0ff against base 80acea08c673c3c8264cd1ab9d1b9f54331906fe. [Actions 46642898394](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46642898394) completed successfully including dependency, syntax, integration/regression and browser behaviour. Squash merge e0cf5e9a6f74e6840759c8ee84d7f848fb100552 matches Railway deployment 96753854-eefe-46e7-8583-acb6d20f2f03 SUCCESS at 12:59:47 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before and after; no pending infrastructure work. All 48 workbook tab titles rechecked read-only. Direct native job expense correction is deployed for non-archived approved/in-progress work, with recorded cost recalculation and audit history, not owner-device accepted. Closed job expense edits remain locked.

Finance gap: existing completed-job contribution report aggregated all services together despite separate service-level receipt, refund, and payout reports. Proposed branch exposes current all-history completed job contribution by exact current service, separately for archived and active records, explicitly unassigned when service missing. It uses the same in-snapshot comparable-job subset and excludes incomplete cost records and overlapping historical baselines, gives counts requiring review, reconciles recorded labour/material/expense components to subtotal, preserves explicit zero and negative contributions. No combination with monthly receipts, processing fees, refunds or cash and no final profit assertion. Synthetic tests extend the private monthly-target route and model with service splits, missing costs, negative contribution, explicit zero, archived records, and public isolation. CI/deployment pending. No schema change, data migration, payment, job edits, or timer changes.

Customer Bookings code unchanged. Authenticated owner/customer production acceptance and restart persistence remain unverified; no live records accessed for this run. Independent recovery retention and offline verification remain owner-controlled, followed by exact prior manifest review and separately approved next import. No new historical authority. Remaining finance work: independent bank reconciliation and dated job-level receipts/refunds/fees/cost reconciliation before actual monthly profitability; remaining legal/operational parity and customer device acceptance. No actual financial, customer, staff, job or workbook records written. Next: exact-head CI and deployment, then independent vertical workflow or recovery/manifest evidence rather than cosmetic refinements.


## 1 December — 14:01 UTC: service contribution deployed; private creditor deadline workflow

Independent audit: #353 merged, #439 sole open PR. Exact head a123daa951126d8642f8efd6ab6f52b901bdf49b, zero behind main, no review threads. [Actions 46652090223](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46652090223), job 142658658748, passed dependency, syntax, integration/regression and browser behaviour steps. Reviewed patch and squash merged e62c90e479e5761d8dc86d086ed26c2a683e6adf. Railway deployment 5306a8c6-fd23-4325-92f1-ad84998b40a2 SUCCESS at 14:01:20 UTC with matching commit. Original 1024 MB /data volume confirmed attached before merge; workbook all 48 tab titles enumerated read-only. Service contribution by current service is deployed, not final profit or verified monthly reconciliation.

Independent legal/creditor gap: native case record stored an internal review date, but not a distinct external deadline and its evidence. Proposed existing owner-only creditor editor stores one next reported external deadline per case, action and original notice reference, separate from review date. Existing revision checks, immutable case events, explicit save, replay protection and legacy records retained. Chronological private deadline queue includes archived cases and passed dates, with no automatic closure, legal compliance inference, notification, balance or external action. Clearing or replacing is explicit and old values retained. Synthetic HTTP regression covers missing/invalid evidence, stale edits, duplicate submission, archive visibility, clear and history, no liability change, and public isolation. CI/deployment pending. This is a partial legal register workflow, not full multi-deadline case management or actual legal source reconciliation.

Fresh HTTP probes for /book, /api/hq/version and /hq/finance/creditors failed hostname resolution; authenticated owner/customer device acceptance and real restart persistence remain unverified. No actual customer, job, legal, bank, payment or workbook records changed. Existing core timer preserved. Independent recovery custody/offline verification, prior exact import manifest evidence and next separately approved bounded import, property-aware work, independent bank reconciliation and legal/operational parity remain outstanding. No historical authority promotion. Next: finish exact-head CI and deploy; progress complete remaining native workflows or exact owner-approved recovery and evidence reconciliation.


## 1 December — 15:03 UTC: creditor deadlines deployed; audited completion-period cohort

PR #353 independently confirmed merged. #440 exact head d4a8a649d68dccb7d4a975d1c253e3b2f0e180dd was sole open PR; reviewed diff and successful [Actions 46663085510](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46663085510), dependency, syntax, integration/regression and browser behaviour steps. Squash merge d6ff2f2c75a7e771aa7b917726943c7478c789a0; Railway 272f68d2-e6b5-49fa-a8a6-875ae286a498 SUCCESS at 15:03:25 UTC; matching commit, original 1024 MB /data volume retained. Read-only metadata enumerated all 48 workbook tabs. Creditor deadline UI deployed, actual deadlines and device acceptance not verified.

Finance gap: all-history contribution cannot answer even the narrower question of which work was recorded as completed in the current month. Proposed monthly cohort uses only latest unambiguous canonical status audit from in-progress job to completed job and timezone-aware UK day; excludes absent, invalid, duplicate or out-of-period evidence, never uses creation or booking dates as completion. Current recorded comparable costs and price, not historical as-of amounts, bank receipts, actual completion date, invoice dates or net profit. Missing costs remain unknown and no cash or receivable totals change. Synthetic tests added; CI/deployment pending. No schema change or production record edits. Customer Bookings and timer unchanged. Independent encrypted recovery, precise manifest approval and reconciliation, bank evidence and owner/customer device acceptance remain outstanding; no historical authority change. Next: close exact-head CI and verify deployment; independently verify recovery/manifest and bank evidence or another blocker-free operational workflow.


## 1 December — 16:04 UTC: monthly completed-job cohort deployed; private receivable follow-up workflow

Independent audit: PRs #257, #258, #353 and #441 confirmed merged; open-PR search empty and #442 not found at initial audit. [Actions 46674883573](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46674883573), job 142739861046, completed successfully including dependency, syntax, integration/regression and browser behaviour. #441 squash merge 02c3a6213b47abdc25876a42e2d9ac6f0495f3c2 matches Railway deployment 8ac9f454-147d-49d8-ab35-92d82d7b0016 SUCCESS at 16:04:37 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 remains attached, no pending infrastructure changes. All 48 workbook tab titles re-enumerated read-only. Month-to-date recorded completion cohort deployed, not bank-verified or owner-accepted; no assertion of net profit.

Independent Customer Debt Recovery operational gap: the current native invoice editor and receipt-allocation workflow contain invoices, reported payments and exposure but no private dated follow-up plan and retained action/outcome history. Proposed /hq/finance/receivable-followups uses existing invoice IDs, explicit owner confirmation, append-only revisioned follow-up plans, chronological internal review queue, exact operation replay and current invoice revision guards. Issued/disputed invoices can have plans; void/draft cannot receive a new date, but existing plans and archived invoice history remain visible and can be cleared with an explicit reason. No invoice, payment, balance, legal deadline, notification, customer message or provider mutation is performed. Synthetic owner HTTP regression added; CI and deployment pending. Owner path: Finance > Customer invoices > Plan and review private customer invoice follow-ups > select invoice > enter date, action and reason > confirm > Save follow-up record. No actual business record or workbook cell was changed. Customer Bookings and timer code unchanged; authenticated owner/customer acceptance, actual restart persistence, independently retained encrypted recovery and exact prior/next import manifests, independent bank evidence and reporting parity remain outstanding. No historical authority promotion. Next: close CI and verify deployment, then advance remaining full operational workflows or exact owner-approved recovery/reconciliation.


## 1 December — receivables follow-up release and asset evidence register

#442 exact head 0322c454b36486ba7bf209e498847f217bc966fe passed Actions 46688176150 (dependency, Python syntax, integration/regression and browser steps). Squash merge 1fee404cdea3408044b901748d2d78861c55fda0 matches Railway deployment 8c4df1d1-39ac-44d5-8847-76721b8bba3b SUCCESS at 17:05:52 UTC. Private invoice follow-up plans now deployed; actual owner acceptance and bank reconciliation remain unverified.

Asset & Enforcement Register workbook header inspected read-only. Native owner-only asset evidence workspace proposed: create/edit/archive, stable native IDs, case-insensitive reference uniqueness, reported ownership/location/evidence/security/operational role, separately unknown or explicit zero valuations, checked date, reported enforcement and action notes, immutable revision events, exact retry and stale edit guards. No ownership or protection determination, no transfer, financial transaction, debt adjustment or historical import. Synthetic lifecycle regression added; CI and deployment pending. Owner path Finance > Creditor cases > Private asset evidence register. Existing asset history and workbook legal/formula parity require separate approved mappings, actual evidence reconciliation and acceptance. Recovery, exact prior manifests, independent bank verification and authenticated Bookings acceptance remain outstanding. No new historical authority. Next: close exact-head CI and verify deployment; prioritize independent finance and historical recovery gates and substantive remaining operations.


## 1 December — 18:01 UTC: asset register deployed; private contract review register

Independent check: #353 merged; #443 sole open PR before merge. Reviewed patch and exact head 2c2d1a8e39260b6850b80f3cc40c12681e812ce9, zero behind main, no review threads. [Actions 46699387577](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46699387577) job 142828316622 passed dependency, syntax, integration/regression and browser behaviour. Squash merge 63ab6ae21118e46a0f33326c8141ebf730b860d2 matches Railway deployment b268f6a7-614f-47b9-8865-9bb292a8b155 SUCCESS at 18:01:12 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 remains attached; one running replica, no pending infrastructure changes. All 48 workbook tab titles re-enumerated read-only. Asset register deployed, not owner-device accepted or migrated.

Contract Review Register A5:Z5 headings inspected read-only; no historical entries copied. This branch adds a private persistent create/edit/archive/restore contract review workspace at /hq/finance/contracts, linked from creditor cases. Records counterparty, type, reported liability owner and guarantee, document reference/version and clause evidence, reported value/exposure (unknown distinct from zero), review findings, missing documents and next action; reported notice, renewal/expiry and internal review dates remain separate in a chronological queue including archives. A notice deadline or reviewed status requires original document and source clause/page; reviewed also requires date. Explicit owner confirmation, CSRF, bounded request, revision guards, exact retry, unique reference and retained audit events. No contract approval, signature, cancellation, payment, liability change, automated AI legal assessment, external communication or historical import. Synthetic HTTP and persistence regression added, CI/deployment pending. Workbook's human approval field is intentionally not mapped as consent to execute an agreement; actual agreement evidence, approved historical mapping and reconciliation remain outstanding.

Direct production HTTP probes /api/hq/version, /book and /hq/finance/assets failed DNS resolution. Owner/customer acceptance and real restart verification remain open; no actual records read or edited by this run. Timer and customer app preserved unchanged. Independent encrypted recovery and exact prior/next import manifests, provider-backed bank reconciliation and full finance parity remain outstanding. Next: close CI and deploy, then substantive finance reconciliation or remaining operational workflow while recovery gate remains. No authority change.


## 1 December — 19:01 UTC: contract review release; native quote follow-up planning

PR #444 exact head 2ca8e551dea34fe32474424ecbf794fa8bbb83cf passed [Actions 46710277195](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46710277195), including dependencies, syntax, integration/regression and browser behaviour. Reviewed patch; squash merge 1caf4d8c48d642adce2bae5738c40c9a7a6c8940 matches Railway 1931fcd2-869a-42ec-bf1f-0e089e3c3759 SUCCESS at 19:01:26 UTC. Pre-merge environment showed one healthy replica, attached volume, no pending changes; workbook metadata independently enumerated 48 tabs read-only. Native contract review register deployed, not owner-accepted or historically reconciled.

Quote Follow-ups remains a separate workbook operational workflow. Existing native quote editing and service request review lack a private persistent dated follow-up plan against the canonical work ID. This branch adds /hq/quotes/followups and per-quote plan editing, immutable revision history, exact retry and stale canonical-work revision protection, explicit owner confirmation, owner-only route and no-store. Only nonarchived draft/review quotes receive active plans; converted, cancelled and archived records with history remain visible but not pending actions. No quote publication, consent, reminder delivery, contact, payment, booking, historical import or work record mutation. Synthetic HTTP lifecycle regression added; CI/deployment pending. Owner path: Jobs > open native quote editor > Plan this quote follow-up, or Private quote follow-up queue. Historical workbook mapping, customer-facing quotation acceptance and separate owner-device verification remain open. Existing Bookings and timer unchanged. Independent encrypted recovery, exact historical import approval/reconciliation, provider-backed bank reconciliation and actual monthly profitability remain outstanding; no authority change. No live business record modified.


## 1 December — 20:04 UTC: quote follow-up release; native expense category guidance

Independent audit: PR #353 confirmed merged; #445 sole open PR before merge, exact head d14e558e830585e769199a3e9dc004f46e5a3d93 zero behind main, no review threads. Reviewed patch; [Actions 46721890136](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46721890136), job 142909242580, passed dependency, Python syntax, integration/regression and browser behaviour steps. Squash merge e01b9ffe83c06ebfce719c27e31276c99c250b57 matches Railway deployment 6d6015a7-620d-4a26-b54d-cc0a15c12e1f SUCCESS at 20:04:25 UTC. Original 1024 MB /data volume attached before merge; read-only metadata re-enumerated 48 workbook tabs. Private quote follow-up plans deployed; owner device acceptance remains unverified.

Category Rules worksheet and existing native and read-only Monzo classification paths inspected. Native rule creation/edit/archive/restore and exact case/whitespace-normalised outgoing description review hints proposed, with explicit confirmation, retained revision history, duplicate active match prevention, stale revision and operation replay checks. Review-only guidance supports mixed-use merchants; no automatic selection, expense classification, report application, incoming revenue, transfer or balance change. Existing individual classification/Monzo evidence approval paths remain the only way to classify or apply a proposal. Hints are visible beside the existing forms, not a new financial event. No source rules or historical records imported. Synthetic HTTP lifecycle and no-transaction-mutation regression added; CI/deployment pending. Owner path: Finance Command Centre > Transactions & reconciliation > Manage expense category rules; then open the existing classification form to view guidance. Full historical rule mapping, actual bank evidence, expense and workbook formula parity and owner acceptance remain outstanding.

Customer Bookings and timer unchanged. No live business records, Sheets cells, messages or payments edited. Independent encrypted recovery and exact prior/next manifest approval remain outstanding; no historical authority promoted. Next: close CI and deploy; prioritize independently evidenced financial reconciliation and remaining customer/operational acceptance, or other substantive blocker-free workflows.


## 1 December — 20:59 UTC: category review release; bounded statement comparison

PR #353 independently confirmed merged; #446 was sole open PR at audit. Exact head 63deaec0d28584ef82f832a15579edb1f09bd677 passed [Actions 46733886062](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46733886062), including dependencies, Python syntax, integration/regression and browser behaviour. Reviewed patch and empty review threads; squash merge 0984b9385b2f212329947649f66d6f8b36b5e10a matches Railway deployment cb2f2137-eddd-4e25-80cd-1eef079ca2f5 SUCCESS at 20:59:26 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached before merge; no pending infrastructure work; all 48 workbook tabs enumerated read-only. Owner category guidance is deployed; source migration and actual device acceptance unverified.

Remaining financial workflow gap: each existing retained statement/native comparison requires an individual preview and confirmation. This branch proposes a bounded group of up to 20 existing exact signed-pence/UK-date pairs, only when unique on both sides (including archived/other-account native rows in ambiguity checks), no prior source comparison, and explicit current matching account attribution. Each pair is shown for owner review; one explicit approval binds the full digest and exact native revisions, existing evidence guards and atomic savepoint prevent partial or duplicate linkage. Replay validates retained manifest and current comparisons; individual existing withdrawal/history remains available. No native cash movement, classification, invoice, payment, balance or source modification. Synthetic service and authenticated HTTP regressions added; exact-head CI/deployment pending. Owner path: Finance > Transactions & reconciliation > Review and save bank statement evidence > retained statement > Compare statement to native transactions > Prepare exact comparison group. This is owner-reviewed retained evidence, not independently authenticated bank reconciliation. Actual bank/provider evidence and allocation parity still outstanding.

No live production records or workbook writes performed; no historical authority promoted. Existing Bookings and timer not modified; authenticated owner/customer acceptance and live restart persistence not verified. Recovery: independently retain encrypted copy and verify offline before property-aware canonical schema work; review prior exact import evidence and approve next bounded manifest separately. Next: close exact-head CI/deployment and actual evidence reconciliation, or remaining independent operational/customer workflow. Do not duplicate reported Kia job or prior imported identities.


## 1 December — 22:04 UTC: exact statement comparison release; customer cancellation review

Independent audit: #353 confirmed merged; #447 sole open PR at initial audit. Exact head bc249a28447f8226d9654353452f3da2294b8fed, zero behind main, no unresolved review threads. [Actions 46744247272](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46744247272), job 142989416739, passed dependencies, syntax, integration/regression and browser behaviour. Reviewed diff and squash merged 021067851f4afce34c2f5f23bc42114d828bc231. Railway deployment 1d2c519d-8c21-4e8a-8230-d5ebc20bda91 SUCCESS at 22:04:24 UTC with matching commit; original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained. Workbook metadata re-enumerated 48 tabs read-only. Owner can prepare and approve bounded exact statement comparisons; actual bank authentication, matching, and owner acceptance remain unverified.

Customer lifecycle gap: existing confirmed appointment could only be cancelled by the owner with no customer request path. Proposed authenticated cancellation request against the same native booking ID, durable request and owner decision history, CSRF and session recheck inside write lock, operation replay, exact booking revision, one pending request per booking, tenant isolation and explicit owner accept/decline with customer-safe explanation. Pending requests retain the reservation; acceptance atomically records the decision and cancels the native booking; decline retains booking and customer may submit another request. Owner inbox prioritises pending cancellation requests; customer sees decision. Existing direct owner cancellation preserved when no request is pending. No Calendar/Square writes, refund, external communication or actual booking changes. Synthetic HTTP lifecycle regression added; CI/deployment pending. Owner path: HQ availability request inbox > review customer cancellation request; customer path: My account > appointment preferences > Request cancellation. Authenticated device acceptance, real restart persistence, external calendar reconciliation and full customer lifecycle acceptance remain outstanding. Independent encrypted recovery and exact approved historical manifests, independently evidenced bank reconciliation and formula parity remain open. Existing timer unchanged; no production record or workbook writes; no historical authority promoted.


## 1 December — 22:58 UTC: customer booking cancellation deployed; unconfirmable accepted offers

Independent audit: #257, #258 and #353 confirmed merged; #448 sole open PR at start. Reviewed patch, exact head b039f8a2a7043d3b07e8142c64c1297ba7523ca1 zero behind main and no review threads. [Actions 46756384581](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46756384581), job 143032951498, passed dependency, syntax, integration/regression and browser behaviour. Squash merge 929b6633dc7f9189eac5e5149472d359514f1fbc matches Railway deployment bac53c8d-b93f-4c99-946e-1c48957a43d9 SUCCESS at 22:58:21 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained before and after; no pending infrastructure changes. Workbook metadata independently enumerated all 48 tabs read-only. Native customer cancellation request and explicit owner decision deployed, device acceptance unverified.

Independent booking lifecycle defect: once a customer accepted a tentative offer, the owner could neither change nor decline it, including when Calendar preflight or native overlap blocked confirmation. Customer could withdraw but owner had no resolution path. Proposed owner-only release of accepted unconfirmed offer requires customer-safe reason, exact accepted revision and no existing booking decision, with atomic release receipt and existing availability audit event; original offered date/message and customer acceptance remain immutable. Old confirmation is rejected, new preference can be submitted against the same work ID, and customer sees original offer and reason. No external calendar, message, deposit, payment, confirmed booking or live record is modified. Synthetic HTTP regression covers owner action, CSRF, stale/replayed operations, other-account isolation, original evidence, new request and fresh confirmation, refusal to release a confirmed booking. CI and deployment pending. Owner path: HQ availability request inbox > accepted tentative offer > enter reason > Release accepted tentative offer. Customer path: My account > appointment preferences > request another date.

Fresh HTTP checks for /api/hq/version, /book and /hq/availability-requests failed hostname resolution from development environment, so actual authenticated device and restart acceptance remain unverified. Timer unchanged; no historical authority promoted. Independent encrypted recovery retention/offline verification and exact prior/next import manifests remain owner-controlled; actual bank reconciliation, profitability/expense parity, property-aware jobs and wider operational acceptance remain outstanding. Next: close exact-head CI/deploy, then remaining substantive finance or operational workflow, not repeated refinements. No actual business records or Sheets cells written.


## 1 December — 23:59 UTC: accepted offer resolution deployed; completed-job expense review

#353 confirmed merged; #449 sole open PR at start, exact head 7de3b18e832f1b349d10ce022f489129167c21fb zero behind main and no review threads. [Actions 46765451257](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46765451257), job 143064847002, passed dependency, syntax, integration/regression and browser behaviour. Reviewed patch and squash merged 461291dc77ed883e574fe5da926021be7451d800; Railway deployment 1dd51018-273e-4c75-b941-ae6b2ae61223 SUCCESS at 23:59:41 UTC with matching commit. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained; no pending infrastructure changes. Workbook metadata confirmed 48 tabs read-only. Customer accepted tentative offer can now be explicitly released by owner with reason and replacement date request on the same job; authenticated device acceptance unverified.

Demonstrated workshop gap: completed jobs could not record a subsequently received expense or correct an existing expense amount without changing the lifecycle, leaving financial contribution inaccurate or unknown. Proposed explicit owner review of late expense allocations and cost corrections on non-archived completed canonical jobs, mandatory evidence/reason and confirmation, revision checks, replay protection and distinct audit events; existing amount and evidence retained on correction. No status, price, timer, invoice, payment or stock changes; no schema change; archived jobs and generic reversal remain locked. Synthetic HTTP regression covers confirmation, missing evidence, stale/replay, archive, unchanged completion and private costing totals. CI/deployment pending. Owner path: existing completed job > Combined costs > Expenses > Record late completed-job expense or Correct actual cost > enter evidence and approve completed-job review. This is recorded cost only, not final profit or independently verified expenses; full completed-job labour/material correction, historical parity and owner acceptance remain open.

No actual records or Sheets cells changed. Recovery off-volume retention/offline verification, exact prior/next bounded import manifests, independent bank evidence and actual profit parity, residential canonical work, full customer device and iPhone notification acceptance remain open. No historical authority promoted. Next: finish exact-head CI/deployment, then remaining substantive work rather than repeating core timer refinements.


## 2 December — 00:58 UTC: completed-job expense review released; material review

Independent audit: #353 merged; #450 sole open PR, exact head 43430b4a1536ca43d5e40396be0250b1a8edb1e6 zero behind main and no review threads. [Actions 46775176490](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46775176490), job 143098635643, passed dependency, syntax, integration/regression and browser behaviour. Reviewed patch and squash merged 647c5c1daf64d1f4b6ffe1bd7f7b8534618bd651; Railway deployment 62adbe20-be60-4dec-8af3-5b39e5c46880 SUCCESS at 00:58:42 UTC matching commit. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached; no staged infrastructure changes; workbook metadata enumerated 48 tabs read-only. Completed-job late expenses and cost correction deployed, not owner-device accepted.

Demonstrated remaining workshop gap: manual material ledger disallowed new allocations and cost correction on completed jobs. This branch allows explicit late manual material review with measurement/source evidence and exact revision, rejects matching active material name/unit/quantity (including linked stock entries), preserves unknown versus zero, and permits evidenced allocated cost correction with immutable original entry and unchanged quantity, stock link and job status. Existing stock consumption/reversal and generic void remain locked for completed jobs. No new stock movement, job status, price, timer, receipt, historical migration or schema change. Synthetic HTTP regression added for owner-only/CSRF, required evidence, replay, stale revision, duplicate matching, archive and correction history; CI and deployment pending. Owner path: Jobs > completed job > Combined costs > Materials > Record late completed-job material or Correct actual allocated cost; check explicit approval. Completed-job labour and quantity/reversal corrections remain separate outstanding items. No claim of live financial reconciliation or owner acceptance. Customer Bookings and timer unchanged; full device acceptance remains outstanding.

Next: close exact-head CI/deploy; verify completed-job labour correction gap without reopening or altering actual hours without owner approval; then independent bank reconciliation and finance parity. Recovery remains owner-gated: separate encrypted copy and offline verification, then exact historical manifest approval; prior reported identity/postcode imports require independent reconciliation. No actual business records or workbook cells changed, no authority promoted.


## 2 December — 02:06 UTC: completed material review released; saved labour correction review

Independently verified #257, #258 and #353 merged; #451 sole outstanding PR at audit. Initial [CI 46783635903](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46783635903) failed one of 999 integration tests because an older UI assertion still required the superseded blanket closed-job lock. Updated the regression to require explicit approval and evidence, reject ordinary append and generic reversal on completed work, and preserve revision and status. Exact corrected head 53a78875132604f733adf06a524a4548e22d02cc passed [CI 46792277493](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46792277493), job 143157436990, including dependencies, syntax, integration/regression and browser behaviour. Squash merge aa51054e02f0ad8d5a42ee55621b73df44c043d0 matches Railway 23981262-bef2-42c8-a408-5a5bf592eab3 SUCCESS at 02:06:52 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached; no staged infrastructure changes; all 48 workbook tab titles independently checked read-only. Completed manual material/cost review deployed, not device-accepted.

Confirmed saved labour rate and minute correction functions and forms previously blanket-locked completed jobs. Proposed explicit owner-approved correction of a saved internal hourly cost (including explicit unknown) or reduction of accidentally over-recorded minutes on a nonarchived completed job. Existing reason, exact revision, operation replay and original entry/interval/measurement history retained; separate completed-job audit event. No new time entry, timer transition, generic reversal, price, status, payment or workbook change. Synthetic owner HTTP regression tests for approval, CSRF, stale/replayed forms, unknown rate, excessive minutes, revised costs, archive and locked new entries. CI and deployment pending. Owner path: Jobs > completed job > Workshop time > saved time entries > Correct internal hourly cost or Reduce saved working minutes > explicit completed-job approval. Late omitted hours, generic reversal and independent cost evidence remain separate. Customer Bookings unchanged, fresh HTTP probes /api/hq/version and /book failed DNS resolution; device acceptance remains open.

No actual business records or Sheets cells modified, no historical authority promoted. Independent encrypted retention/offline verification, exact prior/next manifest approval, bank evidence/profitability parity, residential canonical work and owner/customer acceptance remain open. Next close exact-head CI/deployment, then substantive reconciliation and remaining operational workflows rather than repeating working timer refinements.


## 2 December — 03:07 UTC: completed-job saved labour corrections released

Independent audit: #353 confirmed merged; #452 sole open PR before merge. Initial exact-head [CI 46792714556](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46792714556) failed integration (3 failures, 5 errors): the new approval guard was incorrectly placed in generic reversal (undefined variable) rather than the saved-rate/minutes correction function. Fixed guard placement, restored the original reversal lock, and retained the existing and new synthetic regression assertions without relaxing them. Reviewed corrected diff, zero behind main and no review threads. Exact corrected head 46d7972e476cbb74e0e67177a91dea4bc93b943a passed [CI 46799969412](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46799969412), job 143183585745: 129 root Python, 1000 integration and 44 JS tests. Squash merge 5966fc436bcbd3b07f6e220e074cbf226cec348d matches Railway deployment c0b9fba2-7dd1-4931-801f-bbe9fde271fc SUCCESS at 03:07:03 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 attached; no pending infrastructure work. All 48 workbook tab titles enumerated read-only. No open PRs after merge, prior to this evidence branch.

Owner path: Jobs > existing completed job > Workshop time > saved time entries > Correct internal hourly cost or Reduce saved working minutes > reason and explicit completed-job approval. Synthetic tests verify current revision, idempotency, unchanged price/deposit/status, original evidence and archive lock. Generic reversal, new time and timer transitions stay locked for completed jobs; no real time or prices changed. Core timer and customer app unchanged. HTTP probes to /api/hq/version and /book failed hostname resolution from this environment, so neither authenticated device acceptance nor live database restart persistence is established. Deployment metadata is not a substitute for those checks.

Next substantive blocker-free finance priority: audit the monthly recorded contribution against classified cash expense and verified receipt/settlement evidence without double-counting job allocations or treating a missing expense as zero; expose explicit coverage and unresolved evidence separately from net profit. Only implement a report or reconciliation path if existing code demonstrably lacks it. Do not rework the persistent timer unless a separate reproducible defect exists. Outstanding recovery gate: owner-authorised encrypted export retained independently and offline verification, then review exact prior import manifests before any separately approved new batch. Independent provider bank reconciliation, full historical parity, residential canonical work, customer device and iPhone notification acceptance remain open. No historical authority promoted, no live records or workbook writes.


## 2 December — 04:01 UTC: labour evidence ledger deployed; job expense debit reconciliation

Independently checked #353 and #452 merged, #453 sole open PR. Reviewed its documentation-only changes; exact head 58ef280667204332d35918c3272c0e166d7193ab passed [CI 46800257202](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46800257202). Squash merged as f004937037733a1d443df78d7bd50d3650958407; Railway deployment 172d8a69-8393-4859-af69-e79283016c12 SUCCESS at 04:01:11 UTC with matching commit. Before merge original 1024 MB /data volume was attached and no infrastructure changes pending. All 48 workbook titles checked read-only.

Existing monthly report and cost overview distinguish classified expense cash and job allocations but lack a persistent exact cross-reference between the two. Proposed private job-expense debit evidence workflow links one existing nonzero active job expense to one exact reviewed unsplit native debit with supporting reason, preview, explicit approval, revision/record fingerprint, duplicate prevention, immutable history, idempotent save/withdraw and stale evidence detection. Monthly report shows current link count and linked debit subset, not additional expenses or a net-profit calculation. No new transaction, cost, payable, receipt or bank assertion; no allocation of a split or multi-job debit, supplier invoice, or independently authenticated provider evidence. Both job and cash totals remain unchanged. Synthetic owner HTTP regression covers permission, CSRF, exact amount, duplicate, stale debit/cost evidence, withdrawal and unchanged cash/cost totals. CI/deployment pending. Owner path: Finance > monthly target > Job expense debit evidence > Review, save or withdraw job expense evidence links > preview exact expense match > confirm save. Next extend reconciliation only after tests pass; separate evidence for remaining allocations, accrual timing and actual bank authentication required.

No live job, finance, booking or workbook records edited. Customer Bookings unchanged; prior synthetic coverage and outstanding authenticated acceptance not upgraded. Independent recovery custody, exact prior migration manifests and subsequent separate approval remain gates; no historical cutover or net profit claim.

## 2 December — 05:01 UTC: exact job expense debit reconciliation released; split expense lines

Independent audit: #257, #258 and #353 confirmed merged; #454 sole open PR. Initial [CI 46807122177](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46807122177) failed one of 1001 integration tests because an over-escaped ID regular expression rejected every genuine 32-character native identifier. Fixed validation to use fullmatch directly, added malformed/suffixed ID rejection regression, and retained the complete lifecycle test. Exact corrected head cb61732878815b9a6fa2de5ec1cd812bf8be6702 passed [CI 46813837316](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46813837316), job 143230430704: 129 root Python, 1001 integration and 44 browser JS tests. Squash merge 7e24432d28b4faea9c53923e94bc2a8426407904 matches Railway deployment b72541f1-a08a-4f1d-8594-9981e4a8f318 SUCCESS at 05:01:21 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained before/after, no staged changes. All 48 workbook titles and Jobs header/formula structure rechecked read-only. Production HTTP probes to /api/hq/version and /book failed local DNS; real owner/customer device acceptance and production record persistence not established.

Owner path: Finance > Monthly target > Job expense debit evidence > Review, save or withdraw job expense evidence links > enter exact existing job expense and native debit > Preview exact expense match > explicit confirmation. Whole-debit evidence now deployed. Existing job/cash amounts, fees, receipts and booked status remain unchanged; current links describe overlap, not independent bank authentication or verified profit.

Next branch extends the same editable reconciliation to exact numbered existing classified expense split lines, including multiple disjoint lines of one debit against distinct expenses, revision-bound selection and withdrawal. No parent debit counted twice: monthly evidence total sums linked expense portions, not parent cash. Existing whole-debit evidence remains compatible; any stale link blocks reuse of that parent until withdrawn. Synthetic tests cover wrong/ineligible line, duplicate line, stale approvals after another match, exact replay, split replacement, withdrawal, unchanged cash/expense totals and unchanged native record counts. CI/deployment pending. No actual link or other production record edited, no Sheets writes. No partial-line allocation, independent provider evidence or accrual/stock/labour overlap reconciliation implied. Customer Bookings and timer unchanged; prior coverage remains, authenticated acceptance outstanding. Owner recovery and exact prior/next manifest approval remain gates, no authority promotion. Next substantive priority after this branch: dated job/cash expense overlap coverage and remaining unmatched allocations, actual provider bank evidence, or independent customer/operational workflow if gated.

## 2 December — 05:58 UTC: split expense reconciliation released; monthly overlap reporting

Independently confirmed #353 merged; #455 was sole open PR. Exact head 9af13e4ef935a5743a2da0caa533f531fe1536b4 passed [CI 46814283848](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46814283848), job 143231897387: 129 root Python, 1002 integration Python and 44 JS tests, all successful. Squash merge 8af2a3bb12499382cb760dae8e97d2d8776624a8 matches [Railway deployment](https://railway.com/project/022b6a8a-bf2a-46b6-9153-ac6754e6a682) 142df4df-c5d2-49f0-8ba7-f93dc0959e26 SUCCESS 05:58:24 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained, no staged changes; 48 workbook tab names rechecked read-only. HTTP checks /api/hq/version and /book failed local DNS. No independent authenticated device or production data acceptance.

Split expense matching now deployed through Finance > Monthly target > Job expense debit evidence, exact numbered split line, preview and explicit save. New branch surfaces classified monthly cash, exact linked portion and unmatched residual per category, distinguishing completion cohort, other dated completions, undated and not-completed jobs; current completed-month job expense allocations partitioned into linked current cash, linked outside-period cash and unmatched known costs, with missing entries and unknown costs separate. Reconciles to existing cash and allocation totals and fails closed on inconsistent evidence; stale links excluded. Synthetic coverage of split conservation, missing data, undated and cross-period matching and private report; CI pending. This is a current-record comparison, not an as-of ledger or verified net profit. Unmatched cash is not automatically overhead. Further labour/material/stock overlap, accrual/period evidence and independent bank authentication remain outstanding.

No actual transactions, job records, links, bookings or Sheets cells modified. Existing Bookings and timer unchanged; acceptance and historical migration/recovery gates remain outstanding; no authority change.

## 2 December 2026 — 06:04 UTC: monthly overlap release and historical calendar-month review

Independently rechecked #257, #258 and #353 merged; #455 merged with successful exact-head CI 46814283848 and matching Railway deployment 142df4df-c5d2-49f0-8ba7-f93dc0959e26. #456 sole open PR; reviewed exact head 218cc3005528c16e2fec708242f00110552b067e, no review threads, base matched main. [CI 46821335584](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46821335584) passed dependency, syntax, integration/regression and browser tests (job 143255529856). Squash merge 03622258b10ccae65f775664aaaa23adf29f1224; Railway deployment 933b0ea9-a91e-4c40-9bf6-a7f236fd3547 SUCCESS at 06:04:42 UTC with identical commit. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained, no pending infrastructure changes; all 48 workbook tab titles enumerated read-only. Deployment metadata does not prove real device acceptance or live record persistence.

The exact cash/job expense overlap and unmatched current allocation report is deployed. Independent gap: route was hardcoded to current month, so the owner could no longer review November after December began. This branch adds a private calendar-month selector to the existing finance monthly report; closed-month cash classifications, current receipt/settlement/refund links, dated completion cohort and cross-period expense overlap are scoped to selected dates. Current target/gap/daily scenario and current receivable/creditor/commitment views are withheld in historical UI, never backdated from current values. No future months, no partial current-month future transactions, explicit current-record rather than historical as-of status, no inferred net profit or bank proof. Regression covers month boundaries, leap years, empty data, invalid/future dates, historical cohort consistency, private HTTP access/no-store and unchanged source transaction counts. CI and deployment pending. Owner path after deployment: Finance > Monthly target > Review calendar month > Review month; Return to current month restores live planning view.

No actual financial/job/booking/customer records, Sheets cells, or external systems written; no new schema or migration authority. Independent encrypted recovery/offline verification and separately approved exact manifests still gate historical imports/property-aware schema changes. Independent bank evidence, labour/material/stock and overhead reconciliation, formula parity, and real owner/customer acceptance remain outstanding. Customer Bookings and timer unchanged; no new device acceptance claim. Next: close exact-head CI/deploy and address substantive remaining cost evidence or independent operational workflow, not cosmetic iterations.


## 2 December 2026 — 07:04 UTC: historical monthly review deployed; service-level monthly costing

Independently confirmed #257, #258 and #353 merged. #457 sole open PR at start; exact head 6d3bdda019829cc5e1c972fddd7e4e15c5486166, zero behind main, no review threads, reviewed patch. [CI 46822109464](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46822109464) job 143258116701 completed successfully including dependencies, syntax, integration/regression and browser checks. Squash merge bfe10bb431f71dedcdf6fe454057fc6e09c311cf matches Railway deployment c196f9b1-e735-4a44-9e7a-59e935900175 SUCCESS at 07:04:01 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained before/after; no pending infrastructure changes. All 48 workbook tab titles checked read-only. Direct probes /api/hq/version and /book failed hostname resolution, so authenticated device acceptance and live record restart persistence remain unverified.

Historical month selection now deployed: Finance > Monthly target > Review calendar month > Review month. The existing service contribution breakdown was all-history even when a historical month was selected; the selected cohort had no service breakdown or dedicated missing-cost action list. Proposed selected-month service comparison separates archived/unassigned services, comparable and incomplete jobs, recorded labour/material/expense components, current price less recorded costs, with exact conservation checks against existing cohort totals. Missing-price/cost jobs link directly to native editable job costing screens, not invented totals. Tests extend synthetic monthly boundary, negative contribution, unknown cost, missing label, archive and private HTTP coverage; CI/deployment pending. This is a current-record cohort comparison, not monthly invoiced revenue, receipts, net profit or source parity. No actual records or Sheets cells modified; no new schema or historical authority. Existing customer Bookings and persistent timer unchanged; customer/owner device acceptance still open.

Next: close exact-head CI/deploy; remaining substantive finance work is labour/material/stock/overhead overlap and independent bank reconciliation, not repeat timer refinements. Independent encrypted recovery retention/offline verification and separately approved exact import manifests remain gates; verify previously reported bounded customer import evidence before any further import. Residential canonical work remains recovery-gated, and full customer/notification acceptance remains open.


## 2 December 2026 — 08:00 UTC: selected-month service costing release; completed-job stock/cost reconciliation

Independently confirmed #257, #258 and #353 merged. #458 sole open PR on initial review, exact head d79dbf613549092c9a9cf821ba37d3503d844a2d with base bfe10bb431f71dedcdf6fe454057fc6e09c311cf and no review threads. [CI 46829882383](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46829882383) job 143284014183 passed dependency, syntax, integration/regression and browser checks. Squash merge 32257ccd6b840f9a3b83453d7fa2ebf804b26526 matches Railway deployment 9bb0a47b-8ccd-431a-ab00-0389cdb9dc66 SUCCESS at 07:59:46 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained; no pending infrastructure changes. All 48 workbook tab titles checked read-only. Direct HTTP probes /api/hq/version and /book failed local DNS resolution; authenticated device acceptance and actual production database contents not verified.

Selected-month service contribution and direct missing-cost review links are deployed in Finance > Monthly target > Review calendar month. Current recorded cost/price contribution is not verified net profit or historical as-of reporting.

Independent workshop gap: existing completed-job manual material correction (#451) does not amend physical stock. Existing combined stock/actual job material posting and atomic reversal reject completed jobs. This branch adds an explicit completed-job approval to combined usage and latest linked movement reversal, preserving both ledgers atomically, stock and job revision checks, idempotent replay, corrected-cost linkage and completed status/price. It rejects matching existing active stock usage for the same item/job/quantity and matching manual job material; the owner must confirm that stock and materials were not already posted. Evidence and audit retained; not a historical backdating or independent inventory count. Existing stock-only usage must not be deducted again; linking an existing stock-only movement without a second deduction remains a distinct gap. Stock purchase cash/invoice matching, labour/overhead overlap and final profit remain unreconciled. Synthetic regression extends existing combined lifecycle to cover missing approval, stale versions, duplicate stock and cost, late posting and replay, correction and reversal, stock-only duplicate, unchanged selling price/status and quantity conservation. CI and deployment pending.

Owner path after deployment: Cost Library > Workshop material stock > select item > Record stock usage and actual job material together > select completed job, enter exact quantity/cost/evidence, confirm both ledgers are not already posted and explicitly approve completed-job review, save. For reversal use latest linked movement only, with separate approval and evidence. No real stock, job, finance, customer or booking records or Sheets cells modified. Customer Bookings unchanged; authenticated acceptance remains open. No historical authority or recovery/import approval inferred. Next substantive priority: exact existing stock-only usage to job cost linking without a repeated stock deduction, followed by purchase evidence and overhead/labour reconciliation or independent customer workflow. Owner recovery verification and exact approved manifests remain gates.


## 2 December 2026 — 08:59 UTC: completed-job stock release and existing-usage cost-only allocation

Independently checked #257, #258 and #353 merged; #459 sole open at start. Reviewed patch and no outstanding inline review threads. Exact head 69b18e9a671b7229956ea9f9c41895bdd0965fbc passed [CI 46837616641](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46837616641), job 143309856957, including dependency, syntax, integration/regression and browser checks. Squash merge 25c43de0979e3dac7ff9cd4b79f95684a80fff06 matches Railway deployment e6398698-d0b0-40c6-a657-fea65576fec2 SUCCESS at 08:59:09 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained before/after, no pending infrastructure changes. All 48 workbook tab names checked read-only. Direct /api/hq/version and /book probes failed hostname resolution; authenticated owner/customer acceptance and live restart persistence not established.

Completed-job combined new stock usage and job material cost now deployed. Independent gap: existing job-linked stock-only movement cannot be costed without deducting a second time. This branch proposes exact owner-reviewed cost-only allocation against the original unreversed stock movement (not a new quantity deduction), linked to its existing job and current stock/job revisions, explicit completed-job consent, mandatory evidence, unknown cost support, replay and duplicate protection. Matching existing manual material entry is rejected for separate reconciliation. A cost-only withdrawal voids the current allocated cost including any correction, retains the original physical deduction, and logs a zero-quantity withdrawal; the normal latest physical movement reversal can still reverse both stock and linked cost atomically. Synthetic lifecycle regression includes stale/duplicate/replay, correction, withdrawal, relink, and original stock reversal. No new schema, purchase valuation, provider payment, historic migration or net profit inference. CI/deployment pending. Owner path after deployment: Cost Library > Workshop material stock > item > recorded job-linked stock-only usage > Allocate existing usage without changing stock; the new cost-link event offers Withdraw cost allocation only. Only existing job-linked usage in current movement view is covered; unlinked historical stock, matching manual allocation, supplier invoice matching and valuation remain outstanding.

Customer Bookings and timer unchanged; prior synthetic coverage not upgraded to device acceptance. Independent encrypted recovery custody and offline verification, exact prior and next separately approved migration manifests, bank/provider reconciliation, residential canonical jobs and iPhone notification acceptance remain outstanding. No live operational records or workbook cells edited; no authority promotion. Next: close exact-head CI/deployment, then supplier purchase/stock and finance evidence or independent customer workflow if gated.


## 2 December 2026 — 10:01 UTC: existing stock cost allocation released; exact purchase debit evidence

Independent checks: #353 confirmed merged; #460 sole open PR at start, exact head 7842a57ed0dd26b4d9bf8345f7e76e247f865a61 passed [CI 46846745310](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46846745310), job 143340862598, dependency, syntax, integration/regression and browser checks all passed. No review threads, mergeable against main. Squash merge 912e5fc52edc80b2423e790a7856bc1d3e16f583 matches Railway deployment eb28dbff-1fc7-4f07-b049-490f093f28d8 SUCCESS at 10:01:43 UTC. Original 1024 MB /data volume retained; all 48 workbook tab titles rechecked read-only. Production DB and authenticated owner/customer device acceptance not verified. Existing stock-only cost posting and withdrawal now deployed: Cost Library > Workshop material stock > select material > Allocate existing usage without changing stock.

Next vertical slice: stock purchase receipts had a reported cost but no exact transaction cross-reference. Proposed owner-confirmed link to one existing active, reviewed, unsplit materials debit of equal amount, with revision-bound stock and transaction digest, supporting evidence, idempotent replay, duplicate protection across stock and job expense links, stale evidence detection and explicit withdrawal before physical purchase reversal. No new stock, cost, payment or transaction entry is posted; existing ledgers unchanged. Uses existing stock event ledger; no new tables introduced. Synthetic HTTP lifecycle tests include mutual exclusion with job expense links, source edit, withdrawal, reversal and conservation. CI/deployment pending. Owner path after release: Cost Library > Workshop material stock > select material > recorded purchase > Link exact purchase debit. Current native match is not independently authenticated bank payment, supplier invoice allocation, COGS, accrual or verified net profit. Split/multi-item supplier payments, older movement access, supplier liability matching and period reporting remain separate gaps. No actual production record or workbook cell modified; no new historical authority. Bookings and timer unchanged; prior synthetic coverage only, authenticated acceptance outstanding. Independent encrypted recovery retention and offline verification, exact prior migration evidence and separately approved next manifests remain gates. Next: close CI/deploy; extend supplier/cash/material reconciliation towards reliable profit or advance independent customer acceptance workflow.


## 2 December 2026 — 11:05 UTC: supplier purchase debit evidence released; multi-item supplier reconciliation

Independently checked #353 merged; #461 sole open PR at start, exact head 4db586b46ae023a59e351a02185fe802dea7fbea with base 912e5fc52edc80b2423e790a7856bc1d3e16f583 and no inline review threads. [CI 46857216933](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46857216933), job 143376788329, passed dependencies, syntax, integration/regression and browser tests. Squash merge 208ce20d906bdf45cab62f112c809d40f3721a65 matches Railway deployment fb88b82c-2f40-497c-8a74-1c5637fdc077 SUCCESS at 11:05:12 UTC. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained before/after; all 48 workbook tab titles checked read-only. Direct HTTP probes /api/hq/version and /book failed DNS. Railway reported a separately staged service/variable change after release; not applied or altered by this run. Authenticated owner/customer acceptance and live restart persistence remain unverified.

Exact whole reviewed materials debit reconciliation is deployed under Cost Library > Workshop material stock > item > recorded purchase > Link exact purchase debit. New branch extends the same owner-only workflow to exact numbered materials split lines on a multi-item supplier payment; existing whole debit evidence remains compatible. Distinct current lines can be linked to separate purchases or job expenses, with mutual exclusion on the same line, stale-parent blocking, exact pence/revision checks, explicit confirmation and reversible evidence. Synthetic regression extends existing HTTP lifecycle to cover two equal-price receipts, distinct lines, job expense conflicts in both directions, revised split, withdrawals, and unchanged cash/stock. CI/deployment pending. This is not a supplier invoice/payable settlement, independent bank verification or inventory valuation. No live records or workbook cells changed.

Next: close exact-head CI/deploy, then incorporate current purchase evidence into monthly materials cash reconciliation (separate inventory acquisition from consumed cost; do not infer overhead or net profit), or advance an independent unfinished customer workflow. Independent encrypted recovery/offline verification and exact prior/next approved manifests remain gates; no historical authority change. Existing Bookings and timer unchanged; real device acceptance still outstanding.


## 2 December 2026 — 13:00 UTC: multi-item supplier reconciliation deployed; monthly materials cash allocation

Independently checked #257, #258 and #353 merged; #462 was sole open PR, exact updated head 114899f32bef15cf95063f6cfa288eed5b43b8d2, zero behind main, no inline review threads. Reviewed patch. [Fresh CI 46877799647](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46877799647), job 143448490255, passed dependencies, syntax, integration/regression and browser tests. Squash merge 4b82e9010bbc514f63dfef1929434034f0db9c59 matches Railway deployment 099dc45b-3175-4520-a382-1592b6653177 SUCCESS at 13:00:42 UTC. Original 1024 MB /data volume retained before/after; no staged infrastructure changes. All 48 workbook tab titles checked read-only. Direct HTTP /api/hq/version and /book failed DNS; actual production database contents and authenticated device acceptance unverified.

Multi-item exact numbered supplier purchase debit links are deployed. New branch extends Finance > Monthly target > Review calendar month with a partition of reviewed materials cash into current exact stock purchase links, direct job expense links, and residual unallocated materials cash. Links to native source records and numbered transaction lines allow owner review. Stale links excluded, duplicate keys and nonconserving cash rejected; no extra expense, inventory movement, payment or assumed overhead. Synthetic lifecycle regression extends existing split purchase fixture for historical period boundaries, disjoint job/stock allocations, stale revision and conservation; CI/deployment pending. This is cash attribution, not cost of goods consumed, inventory valuation, accrual profit, bank authentication or full formula parity. Next: reconcile remaining cost/overhead evidence on a sound timing basis; do not infer net profit from material purchase cash. Advance independent customer/maintenance acceptance if reconciliation or recovery gates block.

Existing timer and Bookings unchanged. No live business records or workbook cells written. Recovery custody/offline verification and exact prior/next owner-approved import manifests remain outstanding; no domain authority change. Authenticated owner and customer acceptance still required.


## 2 December 2026 — 14:01 UTC: monthly materials cash released; dated labour reconciliation

Independently verified #257, #258 and #353 merged. #467 owner job history/chat shortcuts merged as d93f95dcb67a77a36d96dc86bf2d06c4db358782; CI [46895271555](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46895271555) passed integration and browser tests; Railway 077a4795-221a-4743-b751-3bc41c95652a SUCCESS. #466 was sole open PR; original CI 46887214529 passed, but branch was one commit behind #467. Integrated the disjoint upstream files preserving both changes; exact head 0e46c6b9066d64afa0089973cd9c8cc00f02b707 zero behind main passed fresh [CI 46897497342](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46897497342), job 143517792745, dependencies, syntax, integration/regression and browser checks. Squash merge 34f386755c14f03a8bf272e58a7367d73f14b4e8 matches Railway f5ba3d0e-864c-4fcd-a8c9-fe3b29438d5c SUCCESS at 14:01:39 UTC. Original /data 1024 MB volume retained; no pending infrastructure changes; 48 workbook tab titles checked read-only. No authenticated production UI or database contents verified.

Monthly materials cash partition now deployed. Next branch adds dated saved labour review to the selected-month owner report, separately from completion cohort, cash and payroll. Existing explicit intervals and consistent saved server timer transitions establish actual work dates; active corrected entries inherit timer origin, voided entries excluded. Missing rates, undated evidence and cross-boundary entries remain explicit, not zero or assigned by posting date. Synthetic regression covers historical posting dates, breaks, corrected timers, missing rate, inconsistent timer evidence and month boundaries, owner UI and public isolation. CI/deployment pending. No live records changed. Next: close CI/deploy, then establish explicit dated material consumption and overhead evidence; do not infer net profit. Residential canonical jobs remain blocked on a property-aware work model rather than fictitious vehicles. Recovery custody/offline verification and exact separate approved historical manifests remain outstanding; Bookings and timer device acceptance unverified; no authority change.


## 2 December — dated labour release verified; editable material usage dates

PR #468 exact head e34c3796e5e212366225d5f31d7a6150fdb5c4c1 passed [Actions 46898331946](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46898331946), including dependency, syntax, integration/regression and browser behaviour steps. Squash merge bcf01b0c0a8520a7d02593539e2b6e5171425580 matches Railway deployment 382b215c-99a5-4c73-8b96-fe17b4c81f66 SUCCESS at 14:59:13 UTC. Original 1024 MB /data volume confirmed mounted during rollout; no staged config changes. #353 confirmed merged, #468 only open before merge. Workbook metadata confirmed 48 tabs with no writes. Actual owner acceptance remains unverified.

Proposed next vertical slice: Finance > Monthly target > Review month > Material allocations by actual usage date. Owner can attach, correct or withdraw an explicitly evidenced usage date for existing active material allocations on approved, in-progress or completed jobs. Date events retain actor, reason, revision, previous history and original cost-only correction identity; stale revision, superseded entry, future date, missing confirmation and CSRF blocked. Report uses UK dates, current active allocations only, preserves unknown costs, and separates undated and outside-period records. No automatic stock-event or posting-date inference, quantity/cost edits, cash postings, payroll, valuation or net-profit claim. Synthetic HTTP regression covers authorization, CSRF, dates, replay, revision, cost-only correction, unknown cost and withdrawal. CI and deployment pending; actual usage-date evidence and device acceptance remain owner-controlled. No production business data or workbook writes, no migration or authority change. Next: complete CI and deployment, then overhead attribution and financial reconciliation or remaining customer vertical flow. Independent encrypted recovery custody and exact bounded import manifest approval, independent bank evidence and authenticated owner/customer acceptance remain open. Customer Bookings and timer operations unchanged in this slice.


## 2 December 2026 — residential draft job release; material-date integration

Independently verified #257, #258 and #353 merged. #470 exact head 9ba6bc237e37337329a1524fb74af3ca770d5845 passed [CI 46920471109](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46920471109), job 143600174619, including syntax, integration/regression and browser steps. Merge 10ade4e3aaa048ac440f6bf0aa4474912d3d3889 matches Railway 6033043f-38ba-47aa-82e4-13b65a82e303 SUCCESS at 15:56:57 UTC. 1/1 replica online, no warning/critical notifications, original 1024 MB /data volume retained, no staged infrastructure changes. Read-only workbook metadata confirmed 48 tabs.

Residential: Jobs > New job > Residential window tinting (or /hq/residential-tinting) > select/create customer, enter property address and work details > Save residential job card. #470 saves canonical customer and property draft together, with duplicate/replay protection and listing in Jobs, customer profile, and history. No fictional vehicle required; no price or payment implied. Code review confirms the card is a separate draft table with read-only detail page, not yet an editable lifecycle with quote conversion, work stages, timer/costing, booking handoff or canonical finance evidence. Owner-device save/reload and persistent production DB contents unverified. Prioritize actual property lifecycle completion after current release, without creating a duplicate or altering existing owner records. Existing public quote acceptance and account isolation synthetic coverage not equivalent to deployed device acceptance.

#469 sole open PR at start; original exact head 157d266de0c760571af82ba2c61e94bfe14b86a9 passed [CI 46909517917](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46909517917), job 143560791197. It was one commit behind #470 and not mergeable. Integrated all 15 disjoint upstream files with their exact main blobs in merge commit ad1dca05044dafbe154b68d79f73879096e28940. Compare against main shows zero behind and only original six #469 files changed. Fresh exact-head CI required; no deployment claim for #469 yet. No live jobs, timer, payments, migration, workbook cells or configuration written. Recovery custody/offline verification, exact owner-approved manifests, bank evidence and owner/customer device acceptance remain gates. No authority promotion.


## 2 December 2026 — 17:02 UTC: actual material usage dates released; residential draft editing integration

Independent checks: #257, #258, #353 and #470 confirmed merged. #470 exact-head CI [46920471109](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46920471109) successful; original release 10ade4e3aaa048ac440f6bf0aa4474912d3d3889. #469 exact head bd1ad309a28fb6787f544fd5c5104e485204c067, zero behind main, no inline review threads; [CI 46922679510](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46922679510), job 143608376174, passed dependencies, syntax, integration/regression and browser checks. Squash merge f7ed2580c91413420e2f32dc9595e31b95c12b3e matches Railway ac36eb46-ec92-4d52-a834-52660f1ca64f SUCCESS at 17:02:02 UTC; one of one replicas running, zero warnings/criticals, no pending configuration. Original 1024 MB /data volume 540528d1-3953-4737-9d92-3c861575c5d4 retained. Read-only workbook metadata confirms 48 tabs; no cell writes or independent financial reconciliation.

Finance > Monthly target > Review calendar month > Material allocations by actual usage date: deployed owner-confirmed date save/correction/withdrawal with existing cost correction ancestry, explicit missing dates/costs and no second stock or cash movement. Not verified COGS, net profit or historical authority.

#471 original exact head 3763291efaa73ed2c085d61c2d1503bf392f3269 passed [CI 46923235106](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46923235106), job 143610565534, dependencies, syntax, integration/regression and browser checks. Reviewed patch and no inline review threads. Integrated latest #469 main as a second parent without changing the four residential implementation/test files; compare verified zero behind new main and only those four files before this evidence update. Fresh combined-head CI and deployment required before claiming editing live. This covers draft property address, scope and film edits with confirmation, CSRF, audit and revision/replay protection. It does not convert property drafts into the full canonical workshop lifecycle. Next implement explicit existing residential estimate/quote association and approved property work lifecycle with stable identity, then stage/time/costing and customer-facing handoff; no invented vehicle or receipt. No real jobs, customer data, payments, stock, bookings or workbook cells modified.

Acceptance and authority gates remain: authenticated owner/customer real-device review, independent encrypted recovery custody and offline verification, exact already-applied and next approved import manifests, production restart persistence and bank/provider reconciliation. Prior Kia owner-session record should not be recreated or timer started by development. No new historical domain authority. Customer Bookings functionality unchanged this run; synthetic regression is not real device acceptance. Continue independent unfinished workflows rather than repeat verified timer work.


### 2 December 2026 — residential draft / saved estimate association (PR #471, pending)

Independently rechecked main f7ed2580c91413420e2f32dc9595e31b95c12b3e and Railway ac36eb46-ec92-4d52-a834-52660f1ca64f SUCCESS at 17:02:02 UTC (one online replica, attached volume, no pending work); #353, #469 and #470 merged. Workbook metadata rechecked: 48 tabs, no writes. Original #471 CI job 46923235106 reported success, but its updated head 164c8c67 returned no PR/push runs or combined status; not safe to merge. Extended existing PR rather than opening another competing branch: exact same-customer/property estimate association and reversible withdrawal, exclusive active quote link, draft revision binding/stale indication, owner-only CSRF and explicit confirmation. Synthetic HTTP regression added for replay, mismatched property, duplicate linkage, stale scope and withdrawal; new head requires fresh CI. No actual customer, job, quote, booking, financial or workbook changes. This is association, not approval/conversion or customer publication; owner and public device acceptance, actual recovery and historical reconciliation remain unverified.


## 2 December — residential estimate association deployed; accepted-work authorisation proposed

PR #471 exact head 55db1dd7ca79ea1a967fb5e8d6ae035a63effb9d passed [CI 46937890493](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46937890493), squash merged as 1ce02416c01b6d50ef082823ff984e20f36c7ac1. Railway deployment 467b9756-ffea-4997-be3b-d796044c3ef1 reported SUCCESS at 19:01:47 UTC with the matching main commit. Before merge the original /data 1024 MB volume was attached, no pending infrastructure changes; workbook metadata still enumerated 48 tabs read-only. PRs #257, #258 and #353 are merged. Existing property card edit and saved estimate association are deployed, not owner-device accepted.

This branch implements an explicit owner work authorisation on the existing property job, only against a current accepted customer publication with recorded scope, matching customer/property, and exact draft and association revisions. Owner reviews the accepted selling price, scope and PDF; acceptance alone never authorises work. Append-only authorisation and withdrawal, revision/operation replay protection and stale-source detection are covered by synthetic customer/owner flow regression changes; CI and deployment pending. No duplicate vehicle/work records, no booking, invoice, receipt or external communication. Property job remains separate from the automotive workshop timer/costing model; stage progression, actual time/materials, completion and customer handover remain unfinished. Authorisation is not historical import or financial authority. Authenticated production device acceptance, real migration and independent recovery evidence remain unverified.

Next: complete this branch's checks and deployment, then integrate property job stages and actual workshop costs without fabricated vehicle records. Recovery and bounded historical import remain gated by exact owner-approved manifests and independently verified encrypted backup. Finance parity and independent bank evidence remain open; customer Bookings acceptance on real devices remains open. No live rows, workbook cells or infrastructure configuration were changed by development.


### 2 December 2026 — owner workflow release checkpoint

Residential #473 exact head abc79cbf29fee00d9659fc21b288965b95f098ac passed [CI 46948916184](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46948916184), including integration and browser checks; merged as 186f5306c98f6ab57c95813365230b4f205e9d18; Railway e970c434-8ac5-4a1e-b6b2-e9a43790531f SUCCESS 21:07:48 UTC. Owner authorisation is separate from customer acceptance and does not create a booking, receipt or invoice. #353 merged; #471 deployed; existing 1 GB /data volume retained at audit, workbook metadata 48 tabs read only. #472 original CI 46947959417 passed and branch integrated with current main; fresh exact-head tests required. #474 original CI 46950234228 passed; integrated with current main and extended owner-entered bill line source labels, signed amounts and discrepancy direction, synthetic regression added. Neither quote/case release is authorised to merge without fresh CI; source labels do not establish legal validity or verified document citations. Customer and owner device acceptance, residential stages/time/materials, independent bank reconciliation, recovery custody and exact approved migration remain open. No production records, mail or workbook changes.

Guided quote #472 updated head 292854e1b23419215ba6a46bb488bb3e9e15a0b1 passed full [CI 46970981935](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46970981935), merged as 73b96cf5c6a17d65dd58acb10cef9d1cfd066acf; Railway e838641b-2ba2-400f-a9c7-45c368a29e16 observed BUILDING; deployment and owner/mobile acceptance require independent confirmation. Case branch rebased to preserve both app entry points; fresh exact-head CI required. Direct HTTP DNS failed for /book and HQ paths; no claims about current real job counts or owner device access.


### 2 December 2026 — Case Assistant integration checkpoint

#472 and #473 exact-head CI passed (46970981935 and 46948916184); main now includes #475 reusable clearcoat kit costing and Railway deployment 431babc8-83b7-42c2-93f3-f8ad11665aeb reported SUCCESS for 026806652fff825f164cb65be1ff4c96f0db5676. #474 prior head 3c486bb148b5f9cb75f57ca3269caad250e036be passed CI 46971348603 including integration and browser tests. Integrate #475 with #474 preserving both entry points; require fresh exact-head CI before merge. Owner/mobile acceptance and OCR remain unverified; no live record or communications changes. Existing /data mount (1024 MB) and 48-tab workbook metadata verified, no pending Railway patch. No cutover or historical import authorised.


### 2 December 2026 — Case Assistant release verified; case-reference isolation

Independently checked #472/#473/#474/#475 closed and merged, no open PRs at start. #474 exact head 1a169044f81862e298476914cc4964be16728bca passed [CI 46981360044](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46981360044), job 143823005979 (dependencies, syntax, integration/regression and browser tests). Merge 85ac27f497f72b6229555eac717479ab65bad5e7 matches Railway 1a9b7be9-de0c-49bd-b7ae-b5c6a5f52c2c SUCCESS 22:22:55 UTC. Original 1024 MB /data volume attached; no pending Railway changes; 48 workbook tabs enumerated read-only. Direct HTTP checks for version, /hq/case-assistant and /book failed DNS from the execution environment, not proof of public outage. No authenticated device acceptance or production database contents verified.

New independent slice addresses exact-reference lookup ambiguity: a selected creditor case or receivable must match the currently displayed reference and be the sole native record with that reference, including archived cases and cross-type collisions. Personal/unclassified creditor cases cannot trigger business-mailbox searches; owner can inspect the original manually. Both search and selected-message review fail before Gmail access on ambiguity. Synthetic route regressions cover stale reference, case-insensitive collision, archived competing case, personal scope and invoice/creditor collision. CI/deployment pending. This does not independently authenticate senders or reconcile historical-only cases. No production record, message, payment, booking or workbook writes; no migration or authority change. Next priority after this release: reviewable quote price-floor/negotiation and residential workshop stages and costs; independent recovery, bank evidence, approved migration and customer/device acceptance remain gates.


### 3 December 2026 — verified assistant action release

#477 exact head 5c22a8a28b51a44d5b3b752e3d522fa4ee01dc80 passed full [CI 46993610734](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/46993610734), including integration and browser checks; merged b21b0c78ef31cc237a7b74554764d48920a20745 and Railway c1c432ab-dbbb-4cf0-9173-b47234f29262 SUCCESS 2 December 23:21:34 UTC. Existing /data 1024 MB volume retained, 48 workbook tabs read-only metadata verified. Owner can review a uniquely matched saved kit price and confirm in assistant; no historical cost changes. Device acceptance unverified. #476 prior exact-head CI 46991346727 passed; refresh against main before merge. No data changes, no import or cutover authorised.


### 3 December 2026 — assistant draft action checkpoint

#476 refreshed head ffb642d16bccd1dfbff7132862db8c1dd2fd139a passed [CI 47000408519](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47000408519) including integration and browser checks; merged 6e7faf1bed73ffcc552bcf5ff3b5acbb27d8093c. Railway 6576c326-861d-42b0-bad8-4bee5024a294 initially BUILDING; independently verify deploy. New assistant action is deliberately bounded to appending scope on an exact matched native job/quote draft with explicit review and existing native revision/audit controls. Synthetic owner HTTP/browser regressions added; exact-head CI and deployment pending. No real job, quote, mail, workbook or financial writes. Device and customer Bookings acceptance, historical migration and reconciliation, independent recovery and remaining finance/residential gaps unchanged.


### 3 December 2026 — verified assistant draft editing release

PR #478 exact head f164aef96b506dfd0d7b61cfe157cc2dadba8620 passed [CI 47000847161](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47000847161), including integration and browser checks; 0 commits behind main before merge. Squash b6595dd83d93d35eddad724cea0b85cc532bdf35 passed [main CI 47007962683](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47007962683). Railway e67cd6ab-c557-4f44-8543-aaa97d2d30f0 SUCCESS at 01:01:10 UTC on the exact merged SHA; original 1024 MB /data volume attached, no staged or pending changes; 48 workbook tabs inventoried via read-only metadata. #472/#473/#474/#477 confirmed merged. Owner chat can now append a description to an exact matched active native draft job/quote after reviewing and confirming; no price, status or external action. Direct HTTP checks for assistant and /book failed DNS in the execution environment; owner/mobile/customer acceptance remains unverified. No actual business record, workbook, booking, payment or external communication was changed; historical recovery, migration, bank reconciliation and authority gates unchanged.

Next slice (CI and deployment pending): exact native approved/in-progress job ID, exact saved material name and measured quantity/unit only, preview allocated cost, explicit signed owner confirmation through existing native calculator/ledger. Block duplicate active identical usage, stale product/job revisions, wrong units and closed/historical work; repeat confirmation reuses existing operation, reversed entry not claimed active. No stock movement, customer charge, purchase or receipt. Synthetic owner and browser regressions added. Real repeated identical consumption and corrections use existing material editor. No historical usage date inferred. Owner acceptance pending.


### 3 December 2026 — measured material assistant release verified; finished timer review proposed

PR #479 exact head d87ea6d64674fae42cdfa87c522301d1627d63bc was 0 behind main and passed [CI 47008543191](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47008543191), including integration and browser checks; squash ca28c66b11eb9c8a4c9ec5c4bfc945adcfc76359 passed [main CI 47016164819](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47016164819). Railway 6b7abc8f-560f-4791-9dc0-bf05ded1ec35 SUCCESS at 02:00:31 UTC on the matching commit, one online replica, no warnings/criticals or pending work, original 1024 MB /data volume attached. Workbook metadata read-only: 48 tabs. #472/#473/#474/#477/#478 verified merged. Exact active native job, exact saved material and measured quantity can be reviewed and explicitly posted to the existing cost ledger. No inferred consumption date, stock deduction, sale or payment. Direct assistant, version and /book HTTP checks failed DNS; real owner/mobile/customer acceptance remains unverified.

Next slice: review a finished persistent timer for an exact active nonhistorical native job using an explicit existing stage key, save only server-measured whole active minutes excluding breaks through existing time ledger. No new timer, manual estimate, cost assumption, correction, customer price or external change. Unknown hourly cost stays unknown and may be reviewed in the native ledger. Existing timer operation identity, work revision, owner session, audit and replay checks retained. Synthetic HTTP and browser regressions added; CI and deploy pending. No real business data, communications or workbook changes. Recovery, migration, finance reconciliation, customer/device acceptance and residential workshop workflow remain open.


### 3 December 2026 — finished timer assistant release verified; internal stage review proposed

PR #480 exact head 59abbbe98086f9e823dfb26c97f028c11b62479d passed [CI 47016519594](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47016519594), including integration and browser checks. Merge 01de8a02eda9567373e66bfbac274eb218f10bdf passed [main CI 47024999942](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47024999942). Railway 8040f068-1a58-4d88-9c23-1286b625eed9 SUCCESS at 03:06:23 UTC, exact main commit, one online replica, original /data 1024 MB volume, no pending work. 48 workbook tabs checked via read-only metadata; #472/#473/#474/#477/#478/#479 verified merged and no open PRs at audit. Finished timer review is deployed, no owner-device acceptance or database record verification. Direct version, assistant and /book HTTP probes failed DNS in the execution environment.

Next slice proposes exact native active job internal work-stage review, current/proposed stage, owner confirmation through existing signed session and native progress ledger/audit with stricter reviewed revision replay. No job status change, completion, customer notification, collection booking, price, time or payment. Synthetic HTTP and browser regression additions; CI/deployment pending. No production data, communications or workbook edits. Recovery, migration, bank reconciliation, residential work lifecycle and authenticated customer/device acceptance remain open.


### 3 December 2026 — internal work-stage release verified; native draft creation proposed

PR #481 exact head 79205c484066ba4898c60485ce1a6718d569cbb6 was 0 behind main and passed [CI 47028768165](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47028768165), including integration and browser checks; squash 65741b81ebc019b8bc4a1ac935cba3bbae66b692 passed [main CI 47031887236](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47031887236). Railway 5687c8ce-a1be-46be-a2e7-9a453b4dd52a SUCCESS at 04:00:35 UTC on that commit. Original 1024 MB /data volume and 48 workbook tabs checked via read-only metadata; #472/#473/#474/#477/#478/#479/#480 confirmed merged. Internal stage review deployed, no status transition or external action. Direct version, assistant and /book HTTP probes again failed DNS, not proof of public outage. Authenticated owner/customer acceptance unverified.

Next slice proposes creating one unpriced private native quote/job draft for an exact existing vehicle ID or uniquely matched registration, with explicit supported service, tier and scope, signed owner review, atomic identity/duplicate recheck and existing native operation/event journal. No new customer/vehicle, price, booking, notification or payment. Synthetic HTTP and browser regressions added; CI and deployment pending. No actual business record, communication or workbook edits. Independent recovery, approved migration, bank reconciliation and residential work lifecycle remain open.


### 3 December 2026 — assistant native draft creation release verified; workshop estimate review proposed

PR #482 exact head `304d1e7ee6e6a6a9e4da7729ddc5ca23ef8a1e06` was 0 behind main and passed [CI 47032282728](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47032282728), including integration and browser regression. Squash `1e4b0d083454b0f8d21b7d97dc916bed480d5b31` passed [main CI 47039836416](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47039836416). Railway `548900ff-54b7-4f77-935d-1072f8065f16` SUCCESS at 05:04:21 UTC on the matching commit; existing 1024 MB /data volume remains attached, no staged changes; 48 workbook tabs inventoried read-only. Exact existing customer/vehicle, explicit service/tier/scope and owner-confirmed unpriced private drafts deployed. No new customer, external booking or price. Direct /api/hq/version, assistant and /book HTTP probes failed DNS; authenticated owner/customer acceptance remains unverified.

Next slice: exact native nonhistorical draft ID, owner-entered whole minutes, estimated materials and labour selling rate, current/proposed review and signed confirmation through the native workshop plan validator and revision/audit path. No inferred estimate, actual costs, selling price, deposit, approved status, safe-floor certification or external action; native price review remains necessary for overhead and pricing. Synthetic integration and browser regression added; CI/deployment pending. No real business record or workbook writes, no migration or financial authority change. Residential work lifecycle, independent recovery, historical reconciliation, bank reconciliation and customer acceptance remain open.

### 3 December 2026 — assistant workshop estimate release verified; private customer intake proposed

PR #483 exact head `c1071d3e3a7468f3cc329aebfa49ef62466b5ed7` was 0 behind main; [CI 47040146976](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47040146976) passed including integration and browser tests. Squash `c89317eed2f80062bff387c921efb34f43f637f4` passed [main CI 47047015463](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47047015463). Railway deployment `01158ea5-4b20-4a1a-a9d4-5317f876c5a7` SUCCESS at 06:02:52 UTC on matching commit, original 1024 MB /data volume retained and no pending changes. #472/#473/#474/#477 independently confirmed merged; 48 workbook tabs inventoried read-only. Owner-entered estimates are editable through reviewed assistant action, with no change to actual costs, agreed price or financial authority. Direct version, assistant and /book probes again failed DNS; authenticated mobile and customer acceptance not verified.

Next slice: explicit owner-entered standalone name/email/phone intake, existing canonical directory validator and duplicate guard, same native atomic create/event/operation ledger, session-bound signed review, no automatic external action. Recognized contact intake is local only, not stored in assistant history or dispatched to neural speech; no new account, vehicle, job, historic linkage or booking. Synthetic HTTP/browser tests added; CI/deployment pending. No real business record or workbook writes. Independent recovery, bounded approved historical migration, finance reconciliation and remaining residential/customer workflows remain open.


### 3 December 2026 — reviewed customer creation deployed; vehicle action proposed

PR #484 exact head `7d7c8f8c0607f6d2b9b7f34455f701f84cc63712` was 0 behind main and passed [CI 47047477449](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47047477449). Squash `7b49b029d55a0e31a8079458cf6bf5fa60c4e15a` passed [main CI 47054841049](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47054841049). Railway `6c6f9fca-cb3c-4fe0-8b0d-38fb68f787e0` SUCCESS 07:03:52 UTC on the exact SHA, original 1024 MB /data volume attached, no staged work; 48 workbook tabs inspected by read-only metadata. Owner-confirmed standalone contact creation deployed, native duplicate and idempotency guards exercised by synthetic tests. Direct version, assistant and /book probes failed DNS; authenticated owner/customer acceptance unverified.

Next slice: exact canonical customer ID, explicit make/model/registration and optional year; owner-local preview and confirm with native vehicle validation, archived-customer check, identity fingerprint, collision guard and event/operation journal. No creation of a customer, work, account or booking. Synthetic integration and browser regressions added; CI and deploy pending. No live record or workbook writes, migration/cutover/reconciliation changes or provider actions. Recovery, residential lifecycle and customer acceptance remain open.


### 3 December 2026 — private vehicle creation deployment verified; private price scenario proposed

PR #485 exact head `fb2446c9ab593e2806e879f0f4be0cabad9553a1` passed [CI 47057499381](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47057499381) including integration and browser tests; squash `dabcb4b1a3593b88c79279e7ecbe1ca300a3eff8` passed [main CI 47057706641](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47057706641). Railway deployment `36e66674-589f-4ab0-9476-039c2cda83b4` SUCCESS at 07:25:03 UTC matches main. Existing 1024 MB /data volume remains mounted, no staged changes; 48 workbook tabs inventoried read-only. #472/#473/#474/#477–#484 confirmed merged. Owner-reviewed private vehicle creation is deployed; real authenticated device and customer acceptance not established. No historical cutover or reconciliation authorised.

Next slice: assistant local read-only price scenario with exact native active ID, ten explicit owner-reviewed inputs and non-overlap acknowledgment. Shared native price-room guard rejects estimates below saved time, known material/expense allocations or total known recorded costs. Reports entered planning floor/shortfall and separates saved price from trial price; does not certify profitability, contract or payment and does not save or send. Unknown costs and unsaved time still require review. Synthetic integration/calculator regressions added; exact CI/deploy pending. No real record, mail, booking, payment, migration or workbook writes. Residential lifecycle, recovery, approved migration, bank reconciliation and customer/mobile acceptance remain open.


### 3 December 2026 — private price review deployed; allocated expense review proposed

PR #486 exact head `6552bff138e19efed5c6e62162cf608dc0c6c489` was 0 behind main; [CI 47063230091](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47063230091) passed integration and browser checks. Squash `365c3a1c20b223efbaccbd9ad9cb92dc79a50233` passed [main CI 47072507900](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47072507900). Railway `03f7ab38-7b8d-4ad7-a525-7088f2fdcda8` SUCCESS at 09:05:38 UTC on that commit, 1/1 replica online, zero warning/critical notifications and no pending work. Original 1024 MB /data volume attached before release; 48 workbook tabs checked read-only metadata. #472/#473/#474/#477 independently confirmed merged. Exact-job private scenario rejects understated known costs/time, never changes recorded prices or claims verified profitability. Direct version, assistant and /book probes failed DNS; authenticated owner/mobile and customer acceptance remain unverified.

Next slice: exact native active nonhistorical job, explicit existing category, actual allocated GBP amount and owner-entered description/source. Signed owner review uses existing expense validation, revision, operation idempotency and audit; fresh matching active expense blocked, competing writes rejected by revision, voided/corrected replay not claimed current. No payments, bank transactions, invoice certification, customer charges or external actions. Synthetic integration and browser regressions added; CI and deployment pending. No production business records or workbook writes. Independent recovery, approved migration, financial reconciliation and residential/customer acceptance remain open.

### 3 December 2026 — allocated expense release verified; private draft price review proposed

#487 exact head `d238e170fb7e01b584e9602901e34db3bd80f06c` passed [CI 47073033401](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47073033401); main `1313386bd994d74a149f27beba3c10d5432b9498` passed [CI 47075264604](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47075264604), Railway `d6dada57-b14a-4736-9db1-7c3aeb5345b4` SUCCESS on that commit, original 1024 MB /data volume, 1/1 online, zero active warnings/criticals, no staged changes. 48 workbook tabs checked read-only. #472/#473/#474/#477 merged. No owner/mobile acceptance established.

Next slice: owner-entered private draft quote price only, exact native ID, proposed deposit preserved, same native financial validation and audit, strict stale/replay guard, historical or workbook-linked quotes rejected under write lock. No customer acceptance, payment, booking, approval, agreement or automatic price floor certification. Synthetic HTTP and browser regressions added; exact-head CI and deploy pending. Google policy checked against 1 December guidance; project identity/audience and API usage remain unverified without authenticated Console evidence. Recovery, migration, bank reconciliation and customer acceptance remain open. No live records or workbook writes.


### 3 December 2026 — private draft price post-merge CI verified; detailed stage comparison proposed

Main `982072ef5181564641eed0b89c1816553b7d2f9a` passed [post-merge CI 47101201866](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47101201866). Railway deployment `802e1362-ea17-4a08-ab79-b06c2bb0f4c9` SUCCESS at 11:59:50 UTC matches main, original 1024 MB /data volume attached and no staged changes. 48 workbook tabs checked read-only metadata. #472/#473/#474/#477/#488 merged; no open PR before this slice. Owner mobile and customer acceptance not established.

Next slice: extend existing private bodywork quote comparison to explicitly separate priming, paint/clearcoat application, finishing/polishing and reassembly; all four replace aggregate refinish, missing stages or mixed aggregate/detail reject calculation, optional blending remains separate. Existing deterministic calculator and owner-entered materials/consumables reused; synthetic parity and rejection tests added. No saved estimate, cost or price changes; CI/deployment pending. Google policy rechecked; project audience/usage remains unverified without authenticated Console evidence. Historical migration, bank reconciliation and recovery remain open. No live records, bookings, payments, credentials or workbook writes.


### 3 December 2026 — detailed quote comparison post-merge CI verified; persistent detailed draft estimates proposed

#489 main `9d84bd77f8389502851c815b4350b3f5b036e0f8` passed [post-merge CI 47121375293](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47121375293). Railway deployment `ed6bec60-67a8-455b-99d5-c0053bb4f3b1` SUCCESS at 13:58:36 UTC matches main; original 1024 MB /data volume attached, no staged changes. 48 workbook tabs checked read-only metadata. #472/#473/#474/#477 confirmed merged. No open PRs at inspection.

Proposed: persist all eight explicit non-overlapping repair stage estimates and derived labour total atomically with existing draft workshop plan; reuse exact record, revision, owner confirmation and audit. Native draft pricing UI displays/edits stages; aggregate edits preserve stage evidence unless explicitly replaced, with prior values in audit. No actual costs, agreed price, payments, booking or external actions. Synthetic HTTP regression added; CI/deployment and authenticated owner/customer acceptance pending. Google Console project/audience and actual API usage remain unverified; no configuration or billing change. Historical reconciliation/recovery and migration remain open.


### 3 December 2026 — persistent stage estimate release verified; saved-plan price scenario proposed

#490 main `2ad571cbe936df11786c22f0ea8e2cfb80957ebf` passed [post-merge CI 47145602267](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47145602267); [exact-head CI 47134813549](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47134813549) passed. Railway `41b64a5a-ab47-429e-a95a-8c4b0b8bf297` SUCCESS 16:01:47 UTC matches main; original 1024 MB /data volume attached, no staged changes, 48 workbook tabs inspected read-only metadata. No open PRs at inspection.

Proposed: optional explicit plan=saved in private assistant negotiation uses the same native costing snapshot, saved stage-derived labour total, material estimate and selling rate, with all remaining planning assumptions owner-entered and existing actual-cost guards. Missing/mixed inputs fail closed; no saved price or other write. Synthetic HTTP coverage added; exact CI and deploy pending. No live business or workbook writes. Authenticated owner/customer acceptance, Google Console audience and usage, approved migration, recovery and reconciliation remain unverified.

### 3 December 2026 — concurrent owner workflow releases and saved-plan compatibility

#495 booked Trade labour valuation passed [exact-head CI 47167450312](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47167450312). #496 reviewed customer PDF with saved labour and material quantities passed [exact-head CI 47167490473](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47167490473); main `3c8637c1276f8e73138f698a56a0ae95013bcf96` passed [main CI 47167740777](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47167740777) and Railway deployment `444e3656-a2d5-44d6-9abe-dd3106e3934c` SUCCESS at 17:54:51 UTC. Original 1024 MB /data volume preserved; 48 workbook tabs inspected read-only. Direct /api/hq/version and /book probes failed DNS; authenticated owner/customer acceptance remains open. #497 merged on green exact-head CI 47168278759 while #491 compatibility checks were running; verify its deployment separately. #491 original exact-head CI 47158680945 and refreshed CI 47168720948 passed, but main advanced to #497. Refresh against #497 preserving all concurrent changes; require fresh exact-head green before merge. No business record changes, quota/credential changes or migration approved. Google policy rechecked; authenticated Console evidence unavailable.


### 3 December 2026 — saved-plan negotiation released; reviewed offer handoff proposed

#491 merge `001a571b38c76bde022f7ec9c370df8f7aeb6db7` passed [post-merge CI 47191284297](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47191284297). Railway deployment `b9cfb51b-1c6d-462d-bb7a-28c428e1a15d` SUCCESS at 20:01:23 UTC matches main; original 1024 MB /data volume attached, no staged changes. 48 workbook tabs inspected read-only. #472/#473/#474/#477 merged. No open PRs at start.

Proposed: explicit saved-plan negotiation handoff to existing private draft price confirmation only after a reviewed offer meets the scenario planning floor. Exact unlinked active native draft, preserved deposit, revision-bound confirmation, no open timer, no fractional pennies, no automatic price change or external action. Existing read-only scenario unchanged by default; synthetic regression added. CI/deployment and authenticated owner/customer acceptance pending. Console audience/usage and actual external callers unverified; no Google configuration or billing changes. Historical migration and reconciliation remain open.

### 3 December 2026 — reviewed negotiation release verified; explicit internal timer cost proposed

#501 merge `0f79b4c71b730e02ecca8543082058a7989c89f8` passed [post-merge CI 47214096240](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47214096240). Railway deployment `adc860bc-5abe-49fa-8ac3-b9659537630e` SUCCESS at 22:08:15 UTC matches main; existing 1024 MB /data volume attached; no pending infrastructure changes. Workbook metadata inspected read-only. No open PR at start. Owner/customer acceptance and migration/reconciliation not established.

Proposed: optional explicit owner-entered internal cost rate in existing finished timer confirmation, measured whole minutes and exact native rounding shown before save; missing rate stays unknown, no inferred selling rate. Same native ledger, revision, timer operation and audit; synthetic coverage for invalid/ambiguous rates, competing reviews, session isolation, reversal and replay. CI/deployment pending. No real records, bookings, payments, Google configuration or workbook writes.



### 4 December 2026 — explicit timer cost post-merge CI verified; earlier actual time proposed

#502 main `1a20a88a2f7061606e950f37132eae61affc13d9` passed [post-merge CI 47232662732](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47232662732). Railway deployment `b1ce5aa4-f798-4bd6-8e7b-6ca69b6d9474` SUCCESS at 00:02:05 UTC matches main; original 1024 MB /data volume retained, no staged changes; 48 workbook tabs inspected read-only. No open PR at inspection.

Proposed: explicit owner-reviewed earlier dated interval with timezone offsets, active minutes, activity and internal rate or unknown. Reuses native time ledger validation, atomic overlap/timer guards, revision, session-bound confirmation, replay and audit. No price or external action. Untimestamped manual entries require owner non-overlap confirmation. Synthetic tests added; CI and deployment pending. Authenticated mobile/customer acceptance, historical reconciliation and Google Console project/audience/usage remain unverified; no production records or workbook writes.


### 4 December 2026 — earlier actual working time verified; direct measured material proposed

#503 main `0526acce28a0445bb8f0ec101a2ae96e99a1cdac` passed [post-merge CI 47249142374](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47249142374). Railway `cc86467c-e4a1-469f-8d03-61aaeb47dd1e` SUCCESS at 02:07:55 UTC matches main; original 1024 MB /data volume mounted, no staged work, 48 workbook tabs inspected read-only. No open PR at inspection.

Proposed: direct measured consumption with explicit total GBP cost and source reference, suitable for mixing-system basecoat. Same existing local signed review and native calculator/ledger, no product creation or stock movement. Direct cost source correctly distinguished from saved pack basis. Synthetic tests added; exact-head CI and deployment pending. Owner/mobile, customer acceptance, Google Console project/audience and usage, historical migration/reconciliation not established. No live record, payment, booking, provider or workbook writes.


### 4 December 2026 — direct material release verified; measured batch proposed

#504 main `80773bab63b267b01a4a8b44b6f2e846bc75e395` passed [post-merge CI 47263463643](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47263463643) including integration and browser tests. Railway `c43ac9a6-0d73-4328-ae38-a170653e65d6` SUCCESS at 04:01:56 UTC matches main; original 1024 MB /data volume attached, no staged changes. All 48 workbook tabs checked read-only metadata; #472/#473/#474/#477 confirmed merged; no open PR at inspection.

Proposed: bounded two-to-four measured material entries for one exact job in one signed review and atomic native ledger transaction. Existing pack and explicit direct-cost calculation, duplicate, revision, owner-session, replay and audit safeguards retained; any invalid/stale line rolls back all lines. Synthetic HTTP regressions added; CI/deploy pending. No live record or stock changes. Authenticated mobile/customer acceptance, Google Console audience and project usage and historical reconciliation remain unverified.

### 4 December 2026 — measured batch release verified; recorded cost review proposed

#505 exact head `1bdc602dcde35dac30b092234051df8907d8ba5d` and main `8136719813f5125e77ea9f3c443ca6bb4ddb23c6` passed [PR CI](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47271423804) and [post-merge CI](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47278012810). Railway `bf5878e0-aa74-400c-ba60-07d6cc8d5296` SUCCESS at 06:00:58 UTC matches main; original 1024 MB /data volume mounted, no staged work. No open PR at inspection; workbook 48 tabs read-only metadata.

Proposed: local private recorded-cost review of exact HQ job using existing canonical single-snapshot calculation, missing and voided cost handling, approved price comparison and unsaved timer/historical separation. No new write surface. Synthetic HTTP regressions added; CI/deployment pending. Owner/mobile and Customer Bookings acceptance, Google Console usage/audience and historic reconciliation not established in this run.


### 4 December 2026 — recorded cost review verified; expense correction proposed

#506 main `e6b40d6d1b1c6b1729fca41ab9b8f8274ba10868` passed [post-merge CI 47294571684](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47294571684) including integration and browser tests. Railway `381584d8-7d16-4fad-a374-5b66f3a7bf73` SUCCESS at 08:06:17 UTC matches main; original 1024 MB /data volume mounted; no staged changes. All 48 workbook tabs checked via read-only metadata; no open PR at inspection.

Proposed: private local exact expense listing and owner-reviewed expense cost replacement on eligible active native jobs, using existing correction transaction, original evidence/history, signed review and stale revision protection. Synthetic HTTP and browser tests added; CI/deployment pending. No live record changes. Completed-job correction remains native-only; owner/mobile and Customer Bookings acceptance, Google Console audience/usage and historic reconciliation not established.


### 4 December 2026 — PDF disclosure verified; reviewed material cost correction proposed

#509 exact head `21c7982b992fbb8ce62bc7fcaed76287ba02fb77` passed [PR CI 47325413554](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47325413554); main `f6472c5eec677460d7ed98c4b5bde3e8ab947695` passed [post-merge CI 47325640133](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47325640133). Railway deployment `255aa38a-f2d0-479c-86d6-abcd9551d193` SUCCESS at 11:29:30 UTC matches main; original 1024 MB /data volume mounted and no pending configuration. #472/#473/#474/#477 confirmed merged, no open PR at inspection, 48 workbook tabs inspected read-only. Customer material cost opt-in now explicitly identifies estimated and recorded costs; synthetic regressions check both hidden by default.

Proposed: local exact material cost correction using existing native atomic replacement, retaining measured quantity, source, stock link and history; only eligible active native jobs, owner-session confirmation, stale and replay safeguards. Synthetic HTTP and browser tests added, exact-head CI/deployment pending. Authenticated mobile/customer acceptance, Google Console usage/audience, historical reconciliation not established in this run. No live records or configuration changes.


### 4 December 2026 — material correction post-merge CI verified; saved time corrections proposed

#510 exact head `92f5650e7095c1b5bdf22611455adb5378fa4893` passed [CI 47330887581](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47330887581); main `517e529b7216932a37593d173a50b6a988d9b7f0` passed [post-merge CI 47339537773](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47339537773). Railway deployment `42683b25-2824-4d34-9d6e-06d44c82833b` SUCCESS at 13:00:51 UTC matches main, original 1024 MB /data volume attached, no staged changes. All 48 workbook tabs inspected read-only metadata; #472/#473/#474/#477 merged, no open PRs at inspection.

Proposed: local private exact saved time entry correction for reduced minutes or explicit internal rate/unknown (separate review per correction), native immutable replacement and audit, revision/session validation and active replacement replay verification. No additional or invented time, sale price, customer notification or external actions. Synthetic HTTP and browser tests added; CI/deployment pending. Authenticated owner/customer acceptance, Google Console project/audience/usage and historical reconciliation remain unverified; no production business data or workbook writes.

## 4 December follow-up — private job completion review

PR #511 merged at 40549100727dcda3ca115d03e340541af5f1bffd. Exact-head run 47350548914 and post-merge run 47360721131 both completed successfully, including integration and browser behaviour tests. Railway deployment 568764c7-b02d-43f8-ac72-bb7aeaa988c8 SUCCESS at 15:04:45 UTC; original 1024 MB /data volume attached, no pending infrastructure work. Workbook metadata still lists 48 tabs. No owner device acceptance or historical reconciliation established.

Proposed next slice: reviewed private internal job completion, exact job and ready-for-collection stage, no open timer, current revision and local cost review. Reuses native audited status transaction; linked/historical/published work excluded. No live record was used to test, no external booking, invoice, payment or physical handover. CI and deployment of this proposal pending; no authority change.

## 4 December follow-up — private completion deployed; distinguish saved time entries

#512 exact head `72e7fad77d04c9029f13027be596b47d5743cc5b` passed [PR CI 47371383322](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47371383322), including integration/regression and browser behaviour. Squash `3c3d9b691b47df3a1b8cbb875ae4c0d4451bfbc3` passed [main CI 47382173516](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47382173516). Railway deployment `bef1f447-0e46-4368-b32b-6e5749c780ac` SUCCESS at 17:00:29 UTC matches main, one online replica, original 1024 MB /data volume retained, no pending work. This is internal completion only; no physical handover, payment, invoice, booking or customer communication. Workbook metadata remains 48 tabs read-only. Authenticated physical owner/iPhone and public customer acceptance not verified.

Read-only Railway volume backup listing for service `01302ef4-2b80-4d47-b502-bae436456a79` and volume instance `e100aacc-a1c0-455b-a23c-ca24c5a5d984` returned no backup objects and no automatic schedules. This does not exclude private downloaded backups; independent custody and detached restore are not established. No billable backup or schedule created. No historical import, reconciliation or authority change.

Proposed: assistant saved-time list and exact correction preview identify each ledger entry by ID and explicitly labelled UTC posting timestamp. Display only explicitly recorded work interval from the native ledger, never use correction posting time as work interval. Synthetic owner HTTP tests distinguish two same-stage equal-length saved timers on different days, verify exact correction selection and unchanged other timer, and preserve earlier interval through correction. No change to native ledger validation, revisions, confirmation or evidence. CI and release of this proposal pending. No live records, provider configuration or workbook data changed.

## 4 December follow-up — saved-time disambiguation verified; exact handover evidence proposed

#513 main `7ecf60d00b9ccc587c774aeb9a8b15310fb2cfd8` passed [post-merge CI 47393270108](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47393270108), including integration and browser behaviour. Railway deployment `f7d2cf76-c702-4c9c-917e-a08dfb443f15` SUCCESS at 18:01:50 UTC matches main. Existing 1024 MB /data volume mounted, no staged changes, 48 workbook tabs inspected read-only. No active PR at inspection.

Proposed: exact-job private handover evidence review using a single local read transaction, explicit work stage and completion status, proposed deposit and individually labelled linked invoice face amounts (including disputed, draft and void evidence). No inferred physical handover, receipts or balance; no action token, no provider or memory disclosure, no write. Synthetic owner HTTP tests cover exact links, invoice lifecycle, privacy and unchanged financial/job records. CI/deployment pending. Physical owner/iPhone and Customer Bookings acceptance, independent restore, Google Console evidence and historical reconciliation remain unverified. No actual record or workbook changes.

## 4 December follow-up — private handover review verified; reversible attestation proposed

#514 main `a2590e9314ba031a0d24ba9ed2fb4853f5fb27b8` passed [post-merge CI 47415063775](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47415063775). Railway deployment `c016cdd0-f44e-4dbd-9061-ea78aeb03dc4` SUCCESS at 20:06:12 UTC matches main; existing 1024 MB /data volume attached, no pending infrastructure changes. Workbook metadata read only; no open PR at inspection.

Proposed: explicit owner-confirmed physical handover attestation/retraction for exact completed private native job using existing work audit, atomic revision and session-bound signed action. Posting timestamp explicitly not the actual collection time. No status, price, payment, invoice, booking, notification, workbook or sync changes. Synthetic owner HTTP tests added; CI and production pending. Actual owner/iPhone, customer acceptance, independent restore and historical reconciliation not established.


## 4 December follow-up — physical handover verified; archived invoice allocation guard proposed

#515 main `e442c3221460db7542ac67c47e823f237f1ee911` passed [post-merge CI 47434885555](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47434885555). Railway deployment `b4e1fe55-ca2b-4d7a-907f-a66893974bdf` SUCCESS at 22:06:01 UTC matches main; existing 1024 MB /data volume retained, no staged changes. All 48 workbook tabs inspected read-only metadata; no open PR at inspection.

Proposed: close the mismatch between the native allocation UI (which excludes archived invoices) and the atomic allocation write transaction (which accepted new records against archived issued/disputed invoices). Existing corrections/reversals and idempotent replays remain available; explicitly restore an invoice before new allocation. Synthetic owner HTTP regression covers partial/full reported allocation, archival, replay, reversal, rejection without ledger mutation, restoration and retry. Owner-reported allocation is not verified receipt, income or balance. CI/deployment pending. Authenticated owner/iPhone and customer acceptance, independent recovery, historical reconciliation and Google Console evidence remain unverified. No production record, payment, provider, workbook or billing change.

## 5 December follow-up — archived invoice release verified; settlement evidence binding proposed

#516 exact head `a19617f0f3fe96d48b9064cf98aa3d361d4e6915` passed [PR CI 47443670403](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47443670403); main `30f0ed33d4ee1bb1f3f5b35ff9446c331f41bbb3` passed [post-merge CI 47451330425](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47451330425). Railway deployment `492b4cb2-d44c-4101-8155-0817c32d48d7` SUCCESS at 00:02:16 UTC matches main; no open PR at inspection.

Existing single and combined net settlement proposals already compare documented fees and retained Square evidence with worksheet deposits, without posting cash. Proposed: bind both previews to exact invoice/allocation identity, valid retained recheck revisions and evidence digest, including the digest in the approved manifest; reject non-integer payment amounts. Synthetic owner HTTP regressions cover stale/malformed rechecks, evidence changes between review and approval, and one invalid member blocking a combined proposal. Existing review/withdrawal and source allocation boundaries remain. CI/deployment pending. No provider calls to live accounts, production business changes, workbook writes or authority change. Owner/iPhone and customer acceptance, independent recovery, actual reconciliation and Google Console scope remain unverified in this run.


## 5 December follow-up — settlement evidence release verified; retained recognition integrity proposed

#517 main `c2551ff3bf95a925eb338e6de522dcb3bc993cd0` passed [post-merge CI 47464638061](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47464638061). Railway deployment `ba7fce8e-9092-4103-abfe-f44e67b32cd5` SUCCESS at 01:58:23 UTC matches main; no open PRs at inspection.

Proposed: require retained provider-confirmed receipt classification identity, snapshot, revision and exact manifest to match current context in the private owner register and fee review; require the retained fee manifest and payment identity/amount to match before displaying it as eligible. Synthetic authenticated HTTP regression alters retained manifests in isolated fixtures only, checks review-required and fee approval rejection, restores fixture and checks no provider request. Existing receipt recognition remains point-in-time evidence, not bank cash or a verified customer balance. No schema, financial record, workbook, provider, or authority changes. Exact-head CI/deployment pending; actual owner/iPhone/customer acceptance, independent recovery and historical reconciliation remain unverified.


## 5 December follow-up — retained receipt integrity verified; malformed evidence isolation proposed

#518 main `b9a633e670c9b77e7c579eb7ae46ecb2a619f8d9` passed [post-merge CI 47476348748](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47476348748). Railway deployment `dccb47ea-c215-4f8d-9be6-898a06a6d375` SUCCESS at 04:01:24 UTC matches main; existing 1024 MB /data volume mounted, no staged changes, no open PR at inspection. Read-only backup listing still returned no managed backups or schedules.

Proposed: isolate malformed retained receipt/fee snapshots and malformed original/recheck context in the private register. Preserve IDs and withdrawal/history, show unknown amounts rather than fabricated zero, block fee preview on invalid receipt, avoid raw malformed content and provider requests on GET. Synthetic authenticated HTTP regression mutates only isolated fixtures and restores evidence. Monthly report retains fail-closed totals policy. No schema or live business data changes. Exact-head CI and deployment pending; authenticated actual iPhone/customer acceptance, independent recovery, historical reconciliation and Google Console evidence remain unverified.


## 5 December follow-up — malformed evidence isolation verified; exact invoice receipt coverage proposed

#519 main `1c495dbf196626c8d433faab4901aa1f1b2c71e9` passed [post-merge CI 47486913027](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47486913027). Railway deployment `88ed88bf-de55-44a9-bf1d-ef9f0bc8f8b2` SUCCESS at 06:03:31 UTC matches main; existing 1024 MB /data volume retained, no staged changes or open PR at inspection. Read-only backup listing returned no managed backups or schedules.

Proposed: show exact invoice coverage from the selected private allocation, using all active allocations within a bounded read transaction rather than the latest-100 display. Keep owner-reported amount, eligible point-in-time Square receipts and invoice less those receipts separate; never call this difference verified customer debt. Unknown if no eligible evidence; withhold non-issued/archived or inconsistent/oversized totals. No provider requests or new postings. Synthetic authenticated HTTP regression covers two card allocations, a cash allocation, withdrawal, missing identity and unauthenticated access. CI/deployment pending. No actual iPhone/customer acceptance, independent recovery, historical reconciliation or authority change established.

## 5 December follow-up — invoice coverage verified; native work-linked receipt view proposed

#520 main `41252809ba22ffcc849d4e6a0a5351908989b961` passed [post-merge CI 47497348924](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47497348924). Railway deployment `61c1efd5-09bc-438d-bbcc-3dc938c7519d` SUCCESS at 08:06:18 UTC matches main; existing 1024 MB /data volume retained, no pending work or open PR at inspection. Read-only managed backup listing still returned zero backups and zero schedules.

Proposed: add owner-only GET view of invoices explicitly linked to an exact native work ID, navigable from existing receivables cards. Show separate invoice face value, owner-reported allocation coverage and eligible point-in-time Square receipts; include invoices without allocations, preserve unknown verified receipts, exclude other jobs and unlinked invoices even for the same customer. No combined job debt total because invoice scopes may overlap. Bound to 50 linked invoices and 1,000 active allocations; withhold inconsistent scope. Synthetic authenticated regression exercises linked, unlinked, other-work, draft and zero-allocation invoices, invalid ID, no provider calls and unchanged records. No external or production record writes. Exact-head CI and release pending; actual iPhone/customer acceptance, independent restore, historical reconciliation and authority cutover remain unverified.


## 5 December follow-up — linked receipt view verified; private job navigation proposed

#521 exact head `91f494ab4ebc897a1ed0ceb468ee679af069dcb4` passed [CI 47502316754](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47502316754); main `85e887fb2c7b3b924cc3bdfc911e2c688afb6c88` passed [post-merge CI 47507611111](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47507611111). Railway deployment `13e24f05-fc6e-4989-b9ce-e23ec504d047` SUCCESS at 10:06:19 UTC matches main; 1/1 replica online, no warnings, failures or pending work. Read-only backup listing still shows zero managed backups and schedules. No active PR at inspection.

Proposed: link private native job edit and recorded-cost screens directly to the existing exact work receipt evidence view, with fixed exact-job return links for native HQ job identities. No new balance calculation, customer visibility, financial mutation, external provider call or workbook write. Synthetic authenticated route test exercises both navigation paths, exact job scope despite shared customer/vehicle, unknown receipts, unauthenticated access and unchanged records. CI and production deployment pending. Actual iPhone/customer acceptance, independent restore and historical reconciliation remain unverified.


## 5 December follow-up — private job navigation verified; split reported methods proposed

#522 main `4c2b265b8007d82a0aa5c9c46e3dbe24a256a10a` passed [post-merge CI 47522733046](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47522733046). Railway deployment `b27a0227-be02-4728-8f15-9eecedbb42e5` SUCCESS at 13:01:48 UTC matches main, original 1024 MB /data volume retained, no staged changes. Read-only backup listing returned zero managed backups and schedules; no active PR at inspection.

Proposed: break active exact-invoice owner-reported allocations into bank transfer, card, cash and other methods in both existing private receipt views. Validate method against canonical ledger vocabulary; exclude reversed records, preserve unknown provider-confirmed receipts, distinguish zero recorded allocations from no actual payments. No new receipt recognition, settlement, balance or financial posting. Synthetic authenticated route regression exercises partial split methods and reversal with exact amounts, no provider calls and unchanged ledger counts. Exact-head CI and release pending. Actual iPhone/customer acceptance, independent restore and historical reconciliation remain unverified. No live business or workbook writes.

## 5 December follow-up — split payment methods released; bodywork provenance review proposed

#523 exact head `3c7b4b8594e174d6d43a166dafeaee574922ed59` passed [CI 47528777379](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47528777379); squash main `16d81aab79f5c98a5a30058d78a5de1f4eef44a7` passed [post-merge CI 47539877695](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47539877695). Railway deployment `9d519710-d78e-432b-986f-c62f28acdad7` SUCCESS at 16:05:07 UTC matches main; original 1024 MB /data retained, no staged changes. Read-only backup inspection: zero managed backups and schedules.

New quoting instruction reviewed: current bodywork reference is worksheet-only. Native canonical work uses broad services; Cost Library estimate snapshots identify an exact label but stage plans/free-text notes do not establish matching panel/blending scope or a frozen approved estimate for all historical work. Existing reviewed historical bridge verifies exact source reference, row and signed identity; do not infer a link from names or vehicle. Proposed bounded read-only discovery of exact linked completed records with a matching active saved Cost Library label, shown as candidate count only (not samples or verified comparable hours). Keep worksheet service-only benchmark and three-sample guard; explicitly label historical maximum and scope limitations. Synthetic authenticated bridge fixture covers exact join, duplicate/moved/changed source, archived estimate, missing native read fallback and no extra sample. Native final timer/approved estimate pairing and scope proof still outstanding; no production owner session or real repair traced. No Sheets, job, pricing, payment, booking or migration writes. CI and release pending. Independent recovery/restore and reconciliation remain gates.

## 5 December follow-up — bodywork provenance released; detached owner recovery rehearsal proposed

#524 main `c4947de148b7e586794e8c1ef93d73ee0480522f` passed [post-merge CI 47551484010](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47551484010); Railway deployment `ab0d6417-af69-45ea-8946-2824255f7607` SUCCESS at 18:04:31 UTC matches main. No open PR or staged infrastructure work at inspection; original 1024 MB /data volume retained. Read-only backup listing for volume instance `e100aacc-a1c0-455b-a23c-ca24c5a5d984` returned zero backup objects and zero schedules. Actual off-volume custody remains unverified.

Proposed synthetic regression in separate temporary source, archive-custody and detached destination directories: create an exact native job with saved labour, measured materials, linked invoice and owner-reported allocation; use existing snapshot, encrypted export and authenticated offline verification; load only the verified canonical database in a clean destination. Confirm old owner session cannot reopen it, use actual owner sign-in callback with disposable stub identity, re-enrol a disposable passkey through the owner routes with cryptographic verification stubbed, reconnect the read-only Sheets grant through the actual scope-checked callback with a synthetic response, and verify exact restored time/material IDs, invoice/allocation linkage and private owner visibility. No provider requests permitted. This is a proposed automated rehearsal, not a verified independent production archive, real Google consent, actual WebAuthn device acceptance, full production restart or live restore. Exact-head CI pending.

Recovery coverage: the current export reads only customer_requests.sqlite3. Separate owner_security.sqlite3 (sessions, passkeys and encrypted grants) and integration_health.sqlite3 (observations and sync evidence) are excluded; do not copy these stores or assume their contents are restored. Re-create access with independently authorised owner login, passkey enrolment and provider consent in a clean environment; health observations must be re-established, not inherited as live proof. Separate commerce.sqlite3, any other module stores, attachments, workbook, deployment configuration and independent key custody remain outside the current export and require a full source-code/config inventory and separate approved recovery evidence. No live mount inspection or secret copying. Only disposable synthetic data are used. Owner/iPhone and customer acceptance, real-job bodywork scope and estimate pairing, J0083 exact kit/link verification, independent production recovery, historical reconciliation and authority cutover remain outstanding. No production data, provider, credentials, workbook or billing changes.

## 5 December 21:03 UTC — detached rehearsal released; owner recovery coverage checklist proposed

#525 exact PR head `ca33c456f001446dec6a956426e43f4dc64ac1b1` passed [CI 47557473372](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47557473372); main `c81530a35bfc874d837f7745a4111fd5a1e3a092` passed [post-merge CI 47563101261](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47563101261). Railway deployment `67936bc4-d620-4aca-874b-c6621012a3b7` SUCCESS 20:03:31 UTC matches main; original 1024 MB /data retained, no staged changes. No active PR at inspection. Read-only volume backup listing again reports zero backups and zero schedules.

Source-based inventory (not a live filesystem scan): customer_request_store.py uses customer_requests.sqlite3, the only database in hq_private_recovery.py / hq_recovery_export.py. Excluded stores observed in source: hq_auth_store.py uses owner_security.sqlite3; hq_integration_health.py uses integration_health.sqlite3; hq_commerce.py uses commerce.sqlite3; assistant_memory.py uses assistant_memory.sqlite3; assistant_task_store.py uses assistant_tasks.sqlite3; job_material_store.py uses hq_jobs.sqlite3 (legacy material logs and audit revisions). hq_customer_documents.py stores saved descriptions in canonical SQLite; hq_contract_reviews.py stores document references, not original documents; hq_case_pdf.py is a transient text preview, not a PDF archive. hq_offline_encrypted_evidence.py is explicitly fixture-only, not a production store. External original documents, attachments, workbook/formulas, deployment configuration and independent key custody need separate coverage. This is a bounded inventory of identified source paths, not exhaustive runtime evidence. No live mount or secrets inspected.

Proposed owner-only checklist in existing recovery workspace to make coverage and exclusions visible, with regression covering auth, private caching, no Sheets call and no new snapshot on GET. No runtime storage changes. CI/release pending. Independent production archive custody and detached restoration, full storage/attachment inventory, real-device/provider owner re-entry, native bodywork pairing and J0083 exact kit/link reconciliation remain outstanding; migration and authority cutover remain blocked. No live record, provider, workbook, credentials or billing changes.

## 5 December 22:03 UTC — recovery coverage released; historical mixed-kit regression proposed

#526 exact head `d38ee180490b302e3b5fc724e6ad46881997b88f` passed [CI 47569142506](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47569142506), including Python integration and browser behaviour. Squash main `6141e1088d2eec99bb17afb15e3125516d5159de` deployed as Railway `3e9458ad-1d90-47e9-86de-dbe7f5cc83f8` SUCCESS at 22:03:04 UTC; original 1024 MB /data attached at inspection; no staged changes. [Post-merge CI 47574601932](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47574601932): completed success. No other open PR at inspection. Managed backups and schedules both zero on read-only listing; independent actual archive custody and recovery remain unverified.

Proposed synthetic material regression exercises the supplied historical arithmetic using the existing native calculator and immutable material ledger: £100 / 5,000 ml × 600 ml = £12, plus £26.51 basecoat = £38.51 known subtotal; revised complete 7,500 ml kit preview = £8, £34.51 known subtotal, £4 difference. No guessed filler entry or complete-cost claim. Existing saved entries and original cost basis remain unchanged; only a disposable catalogue is revised. No actual job link, kit purchase or filler evidence verified; no live correction, quote, payment, workbook write or migration. Exact-head CI pending. Physical owner/iPhone and customer acceptance, independent production recovery, native bodywork comparable scope/estimate pairing and historical reconciliation remain open.


## 5 December 22:59 UTC — historical mixed-kit regression released; bodywork source identity tightened

#527 exact head `9b36d3b2637cfd505b39a71558b96d271686fb42` passed [CI 47574753366](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47574753366): new historical mixed-kit fixture passed, 129 preliminary Python, 1110 integration/regression and 67 browser tests. Squash main `2934833e4757b275faa60257ae09fa94127b45a6` matches Railway deployment `fbcf2a2f-a56a-4280-bafa-e02462207dda` SUCCESS at 22:58:53 UTC; one running replica, no active warnings or criticals, original 1024 MB /data attached and no pending infrastructure work. [Post-merge CI 47579850296](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47579850296) completed success. No other open PR at inspection. Read-only volume backup listing still reports zero managed backups and zero schedules. Real J0083 kit and link not verified; no historical correction.

Proposed next reversible bodywork guard: require the saved estimate source item ID to resolve to an active Cost Library record with the exact saved/current service label and non-future source revision; a renamed or archived item, including a label reused by a new ID, is not an exact current service candidate. Synthetic linked owner fixture tests these cases and restoration to a matching label. This deliberately changes only review candidate eligibility, never adds native hours to worksheet benchmarks or changes quote prices. Saved native cost estimates are editable draft planning snapshots, not verified original approved estimates. Exact comparable repair scope, approved-estimate provenance, final timer evidence and real owner trace remain unverified. Existing worksheet fallback, small-sample guard and independent production backup/restore cutover gates remain. No live job, workbook, provider, payment, billing or credential changes. New exact-head CI pending.


## 6 December 01:04 UTC — bodywork source identity released; direct saved timer evidence proposed

#528 exact head `c41a971765227a34ef4937a367c3f5b93358593e` passed [CI 47580057168](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47580057168); main `f42a913a53ddcbfad2f00a5c2961bd4c324b59fe` passed [post-merge CI 47586082068](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47586082068). Railway deployment `0a1e84a4-ad00-4f3e-99ae-96d89d743685` SUCCESS at 00:08:01 UTC matches main; 1/1 replicas, zero active warnings/criticals, attached volume, no pending infrastructure work. Read-only backup listing for original volume instance `e100aacc-a1c0-455b-a23c-ca24c5a5d984`: zero managed backups and schedules. No other open PR at initial inspection.

Proposed owner-only bodywork reference readiness count, separate from existing exact-link candidates and unchanged worksheet benchmarks. Require all active entries on an eligible completed linked job to have exact direct saved session identity and matching reviewed minutes, one start and finish event each, consistent active/break duration and nonoverlapping event intervals; withhold if open timer, no active entries, more than 100 entries, manual/adjusted or ambiguous evidence. Reversed entries excluded. This intentionally conservative check may exclude legitimate interleaved paused sessions or corrected times; it is not final labour or comparable-scope verification and exposes no actual minutes or intervals. Synthetic linked owner endpoint regression uses existing timer/post/reversal functions and tests missing/ambiguous/manual/reversed evidence, worksheet sample count unchanged, and fallback on local error. No real job traced or iPhone acceptance verified. Original explicitly approved estimate and comparable scope still need evidence; no native hours enter benchmark. Independent production archive/restore, J0083 exact kit linkage and historical reconciliation remain gates. No live record, workbook, payment, credential, provider or infrastructure changes. Exact-head CI and deployment pending.

## 6 December 03:05 UTC — direct timer readiness released; event replay proposed

#529 main `73ba39a0d3a1d32825a9ba1235b011bb1ede4a6a` passed [post-merge CI 47596574568](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47596574568). Railway deployment `8b37fc8f-67c9-4f50-993e-3170bb84d49c` SUCCESS at 02:07:50 UTC matches main; original 1024 MB /data attached, no staged work. No open PR at initial inspection. Read-only backup listing: zero managed backups and schedules.

Proposed bounded read-only replay of each direct saved timer's original start, pause/resume, allowance and finish events, checking contiguous expected revisions, work identity, chronology, saved revision, finish timestamp and independently reconstructed active/break seconds against saved counters and minutes. Reject ambiguous/corrected evidence, including events after finish; retain conservative nonoverlapping full-session envelope and existing caps on entries and linked records, with a new 200-event cap per session. Synthetic authenticated endpoint fixture uses a real pause/resume sequence and modifies only disposable event rows to verify that shifted pause timestamps or missing revision continuity suppress readiness even when aggregate totals still agree. Worksheet sample count and small-sample guard remain unchanged. No comparable scope or approved original estimate is inferred, no native minutes enter benchmarks, no real owner repair or iPhone session verified. Independent recovery and historical reconciliation remain gates. No live business, provider, workbook, payment, credential or infrastructure changes. Exact-head CI and release pending.

## 6 December 05:02 UTC — timer replay release verified; unique native worksheet ownership proposed

#530 main `b770ac1ee1d7419d9e8d6bf528cc174043a9e816` passed [post-merge CI 47606376436](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47606376436). Railway deployment `bda9a11f-7601-48b3-9c62-c40e9859bc02` SUCCESS at 04:04:49 UTC matches main. No active PR at inspection; #512 remains merged. Read-only backup listing for existing volume instance `e100aacc-a1c0-455b-a23c-ca24c5a5d984` returned no backups or schedules.

Proposed read-only consistency fix: the bodywork candidate join already rejected collisions by native work ID, worksheet reference and row, but the sheet browser used a last-row dictionary and the focused comparison selected its first matching link. Apply the same three-key uniqueness requirement to both owner reads, withholding the native link and focused comparison if any collision exists, or if the bounded inventory exceeds 600 approved mappings. Preserve worksheet listing and existing bodywork 200-link cap. Synthetic authenticated route regression uses an actual reviewed fixture with injected competing read-side join rows (not production writes), tests each collision, overflow and unaffected unrelated links. No native times or editable planning snapshots are promoted into approved estimate or historical benchmark evidence. Exact-head CI pending. Real owner/iPhone trace, J0083 kit/link verification, independent production recovery and historical reconciliation remain unverified; no authority cutover. No live records, workbook, payment, credential, provider or infrastructure changes.


## 6 December follow-up — identity protection released; explicit original labour evidence proposed

#531 exact head `9c8ef6e80319bdbf18a447b8d15c395f79d8c3a6` passed [CI 47611406281](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47611406281); main `ce05edf3a9ddd4e2920d6e6c6174d1194047fa99` passed [post-merge CI 47615669147](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47615669147). Railway deployment `087afcdc-11d4-42b5-a851-315341876b20` SUCCESS at 05:59:55 UTC matches main. No open PR at inspection. Read-only backup listing returned zero backups and schedules for the existing volume instance.

Proposed optional explicit owner confirmation of exact saved Cost Library labour estimate on the existing native bodywork internal approval screen. Display service label, hours and estimate revision independently of workshop plan. Recheck both work and estimate revisions inside the existing atomic status transaction; append exact source identity/revision and hours in integer hundredths to the approval audit only on new confirmation. No backfill, no private notes in evidence, no changed price/deposit logic, no new table, no historical benchmark change. A prior approval or an approval without opt-in does not establish original labour evidence. Synthetic authenticated route regression tests stale estimate revision despite unchanged work revision, CSRF, unauthenticated denial, successful exact approval and duplicate prevention. Comparable scope, final evidence pairing, real-job owner/iPhone acceptance and actual J0083 reconciliation remain pending. Independent production recovery and cutover remain blocked. CI and release pending; no production business record, workbook, payment, provider, billing or credential writes.


## 6 December follow-up — explicit original approval released; private evidence review proposed

#532 main `57aa6427c3a22b4196ebcfa5176b7c65dfbb8b8e` passed [post-merge CI 47625482818](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47625482818). Railway deployment `18f438df-fa5f-467c-9bf9-cc76a4933977` SUCCESS 07:59:05 UTC matches main; no open PR at initial inspection. Read-only backup listing for volume instance `e100aacc-a1c0-455b-a23c-ca24c5a5d984` returned zero managed backups and schedules.

Proposed private job costing review reads the unique original approval audit and matching locked estimate in the existing cost snapshot, separate from ordinary planning variance. Completed jobs can show intact direct saved timer evidence only using the existing bounded event replay; ambiguous approval, changed evidence, invalid or incomplete timer provenance withhold verification. Explicitly withhold comparative performance while scope and separately approved additions are unverified; do not promote hours into the worksheet benchmark. New synthetic owner route regression covers genuine approval, paused timer, completion, changed pause evidence and duplicate approval; no production owner sample or physical iPhone verified. Exact-head CI/release pending. Existing native and Sheets history, approved price and payments unchanged. No production records, workbook, credentials, provider, infrastructure or billing changes. First authentic original estimate must be captured in normal owner review, never backfilled. Independent production recovery, exact J0083 reconciliation and authority cutover remain blocked.


## 6 December follow-up — private original labour review released; exact estimate scope journal proposed

#533 main `0f467568d24a3cd222a93e0a28fbc3be73aacdcb` passed [post-merge CI 47636197301](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47636197301). Railway deployment `adb1ee83-69b7-4f74-bc16-e6c125e180be` SUCCESS at 10:01:49 UTC matches main. No open PR at initial inspection. Read-only backup listing for existing volume instance returned zero backups and schedules.

Proposed private read-only evidence slice: show the original saved estimate note only when the exact approved estimate revision matches its full version journal state and predates or equals approval; missing or inconsistent journal evidence withholds the note. The note is context, not proof of comparable completed scope, and no native minutes enter benchmarks. Synthetic authenticated route regression tests valid note, changed note with unchanged approval fields, missing journal and restoration in a disposable database. No production owner session or real repair inspected. No backfill or new approval; first authentic original estimate remains an ordinary owner review. Separate approved additions and completed scope still need independent evidence. No price, payment, workbook, live job or infrastructure writes. CI and deployment pending. Independent recovery, physical iPhone acceptance and historical reconciliation remain outstanding; authority cutover blocked.


## 6 December 13:06 UTC — scope journal release verified; private extra-review context proposed

#534 main `dffb57247ac6478b677d58127e3f4566ae1c3b83` passed [post-merge CI 47647145333](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47647145333). Railway deployment `43b9020c-7ba0-4386-ba07-1fe7185d3186` SUCCESS at 12:04:12 UTC matches main; no open PR at inspection; #512 confirmed merged. Existing 1024 MB /data volume retained, no staged changes; managed backup listing remains empty for backups and schedules.

Proposed bounded exact-work read of latest existing private extra-charge review marker alongside original labour evidence. Proposed/disputed/closed states are not approved additional labour or comparable scope evidence; missing markers do not prove unchanged scope. No private basis or reported payment is copied to the costing review; the existing no-print panel links to the owner-only review. Synthetic authenticated route regression covers absent marker and proposed/disputed/closed transitions, denial to unauthenticated client, unchanged agreed price/deposit/work revision and withheld comparison. No production records or workbook changes, no backfill, no new write capability or schema, no native benchmark inclusion. CI/release pending; real owner/iPhone verification, exact J0083 reconciliation, separately approved addition evidence and independent production recovery remain outstanding. No authority cutover.


## 6 December 15:05 UTC — extra-review context released; local owner photo intake proposed

#535 main `08e25a658e51a0878d39d568ba93e0e39f0a4ac0` passed [post-merge CI 47658013538](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47658013538); Railway deployment `a3e94aa3-179e-4c1b-984d-7ac377a88017` SUCCESS at 13:58:17 UTC matches main. No open PR at initial inspection. Read-only backup listing for original volume instance returned zero backups and schedules.

Proposed first photo slice reuses the private Quick Quote bodywork panel: separate camera/gallery controls, up to four local JPEG/PNG/WebP images, bounded byte count and signature checks followed by native browser decoding, dimension validation and downscaled canvas pixel-only previews. No files submitted, stored or sent to AI; no names/EXIF copied, object URLs revoked, previews cleared on page exit or leaving calculator. Visible identifiers are not automatically redacted; use only synthetic/permissioned images, avoid plates/faces. HEIC unsupported, no physical iPhone verification; dimension cap is applied after local decode, not a protection against every decoder resource issue. Owner-selected scuff, potential second panel and obscured bumper prompts are not AI observations; manually reviewed stage hours and existing pricing path remain unchanged. Tests exercise signature/size/dimensions, prompts, cumulative count, decode rejection and clearing during in-flight review with synthetic browser stubs. Exact-head CI and release pending. Real-image camera/gallery/decoder validation, external model retention/data flow approval, actual estimate ranges and costs, original estimate approval on ordinary real work, J0083 reconciliation and independent production recovery remain outstanding. No production data, workbook, provider, credentials, payments or infrastructure changes. No cutover.


## 6 December 17:02 UTC — local photo intake release verified; per-photo format fallback proposed

#536 exact head `8564992da607a037f00b7d8cb41a4fee8787268e` passed [CI 47664955304](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47664955304); main `0faa3d614ac228fc01378e20ccba879cc9d6a27e` passed [post-merge CI 47671117860](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47671117860). Railway deployment `827be21f-cd53-41e4-8d02-ba979b73d703` SUCCESS at 16:08:04 UTC matches main. No open PR at initial inspection. Read-only backup listing for existing volume instance returned zero backups and schedules.

Proposed reversible local photo UX improvement: recognize a bounded HEIF-family header or declared MIME only as an unsupported-format hint, never as validation or decoder support. Identify rejection by ordinal within that selection, keep accepted previews, offer per-photo JPEG export without camera setting changes, and suppress unexpected browser error text (including possible names/paths). Existing size/signature/decode/dimension checks, allowlist, no-upload/no-storage boundary and manual pricing remain. Synthetic tests cover HEIF header/MIME variants, spoofed type, mixed selections and unexpected private error text. Exact-head CI and deployment pending. Physical iPhone camera capture, existing High Efficiency roll photo and JPEG control in installed PWA/Safari remain unverified; chooser filtering and picker conversion are not established by stub tests. No real customer images or external AI processing, no automatic quote/approval, no real owner repair or J0083 reconciliation, no independent production recovery or authority cutover. No production records, workbook, payment, credentials, provider or infrastructure changes.


## 6 December 19:02 UTC — per-photo fallback released; optional private stage ranges proposed

#537 exact head `bed7cdadb8e31173e5e9cc2e39c07beb7db933a2` passed [CI 47676860818](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47676860818); main `f94abddfad64f48fd1e4102735b3eecea9c46035` passed [post-merge CI 47682643014](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47682643014). Railway deployment `386c4eee-2c0a-49b7-a15d-3162d5cf0668` SUCCESS matches main; existing 1024 MB volume, no staged changes, no open PR at initial inspection. Read-only backup listing returned zero backups and schedules.

Proposed optional owner-entered minimum and maximum active labour bounds per stage in the existing Bodywork time & paint scope panel. Exact hundredths, both bounds required for each included stage, explicit zero distinguished from blank, bounds ordered and total capped, stale blend excluded outside selected blend scope, named adjacent panels and positive minimum required for blend. Preview flags reviewed hours outside bounds or missing selections; omitted stages are not verified zero. Existing manually reviewed hours, price calculation, customer scope, draft and original approval remain unchanged; no automatic copying of bounds, no range persistence or AI price recommendation. Four synthetic regression tests added for totals, missing or invalid bounds, scope and non-mutating DOM preview. Hosted CI and deployment pending. Physical iPhone/PWA/Safari image acceptance, external AI data-flow/privacy approval, material and deterministic price ranges, genuine original estimate and comparable repair scope, native historical reconciliation including J0083, and independent production recovery remain unverified. No production records, workbook, payments, credentials, providers or infrastructure changes; no cutover.


## 6 December 21:01 UTC — stage ranges released; mixed-kit replacement range proposed

#538 main `dccba21e856b84f084abd4b69c94edaa85acd6c4` passed [post-merge CI 47695162302](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47695162302); Railway deployment `ce5306f9-1f79-42c1-8a19-c2de50690fe4` SUCCESS at 20:03:23 UTC matches main. No open PR at initial check; read-only backup listing shows zero backups and zero schedules.

Proposed private planning slice: labour range explicitly distinguishes pending applicable stages from reviewed 0–0 and marks check-first blend as excluded pending inspection. Existing shared mixed-kit catalogue gains one revision-checked range action using the same cost calculator and kit snapshot for both ends. Synthetic £100/7,500 ml, 300–600 ml gives £4–£8; blank other materials is partial, explicit other amount produces a replacement range (not a supplement to service allowance). Preview changes no quote fields; existing reviewed single-quantity application replaces the total using the same arithmetic. No automatic quote price, historical inference, customer disclosure, saved estimate, payment, provider, workbook or production record change. Hosted CI and release pending. Physical iPhone acceptance, exact real job scope and J0083 linkage, independent recovery and authority cutover remain separate unverified gates.


## 6 December 23:04 UTC — mixed-kit ranges released; native finance snapshot freshness proposed

#539 main `ed995401c5a46a6b4b3569f251000705a9d851db` passed [post-merge CI 47707499082](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47707499082); Railway `3ffb64dc-9fea-4d17-9e84-dabd4631b33b` SUCCESS at 22:02:01 UTC matches main. No open PR at initial check. Read-only backup list returned zero backups and schedules.

Proposed independent finance slice: native forecast exposes exact opening snapshot date, UK calendar age, and explicit same-day versus historical scenario status (seven days or older flagged separately). Preserve arithmetic and recorded-payment safeguards, exclude pending settlements, keep upcoming bills visible. Both visual and command Money surfaces label historical scenario as not available cash; same-day remains owner-entered, not bank verified. No new data writes or provider changes. Synthetic tests cover ages, UK date boundary, invalid/missing/future dates and payment safeguards. Hosted CI/release pending. Photo quote full price range still needs verified pricing/VAT basis; physical iPhone acceptance, real job reconciliation, independent recovery and authority cutover remain open.


## 7 December 01:06 UTC — finance freshness released; private price range calculation core proposed

#540 main `1e99b898a484ccc5f66a80ebfb95d976d7524e68` passed [post-merge CI 47719405068](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47719405068). Railway deployment `a4f3ab38-1125-463a-b3e0-6bae61b98719` SUCCESS at 6 December 23:59:24 UTC matches main. No active PR at initial inspection. Read-only backup listing returned zero backups and zero schedules.

Proposed isolated calculation core in the existing price guidance module: run both ends through the current custom-service pricing logic against one worksheet snapshot, with explicit complete selected scope, ordered active hours and full replacement material bounds, consumables and overhead. Preserve the current tier rate and worksheet rounding/uplifts; unknown optional bands remain unknown. Reject undecided blending and missing mandatory inputs. Synthetic fixture covers £70/hr trade, £85/hr retail, explicit zero, replacement material bounds £30.51–£34.51 and a changed/missing saved rate. No VAT basis is established by the current worksheet engine; explicitly withhold proposed-price comparison rather than imply VAT parity. No endpoint or UI wired yet: next slice must validate the same scope and saved kit revision server-side, use a fresh authorized worksheet snapshot, and invalidate previews on any basis change. No automatic price, approval, customer disclosure or external photo transfer. Tests added; hosted CI pending. Physical iPhone acceptance, real repair reconciliation, independent recovery and cutover still open. No production business/finance records, workbook or provider settings changed.


## 7 December 02:58 UTC — calculation core released; owner-only range preview route proposed

#541 main `8f34ea22203eec7a7c656ef9363f05542b9822b6` passed [post-merge CI 47732505161](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47732505161). Railway deployment `f5d2f350-e45d-41d6-a24a-fd04a362c971` SUCCESS at 01:59 UTC matches main; original 1024 MB /data volume, no staged changes or open PR at initial inspection. Read-only managed backup listing returned zero backups and schedules.

Proposed private owner POST preview validates explicit applicable stage bounds server-side (no client totals), confirmed panel/blend scope, named blend panels, positive minimum blend hours, complete other materials declaration excluding clearcoat, current saved kit revision, explicit consumables and overhead. Uses one fresh authorized worksheet pricing read; rechecks kit snapshot after the read and rejects changed revisions. Synthetic route regression covers trade/retail parity, client aggregate ignored, stale revision including in-flight kit change, invalid/missing scope, missing consent, CSRF, visitor denial and no actual material posting. Response is private/no-store, snapshot only, VAT basis unverified and proposed-offer comparison withheld. No UI wired in this slice; next connect existing stage and kit controls with stale-response invalidation on any input change, kit save, navigation and fresh-price recheck. No live job or production worksheet inspection; no customer photo transfer, quote approval, record or provider changes. Tests committed, execution/hosted CI and release pending. Physical iPhone acceptance, historical reconciliation, independent recovery and authority cutover remain outstanding.


## 7 December 04:57 UTC — private range endpoint released; owner preview interface proposed

#542 main `e4bf1af7d901c89c96759a9420368bf386d52052` passed [post-merge CI 47746269953](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47746269953). Railway deployment `bd7d671c-15ee-412f-8934-e48da018c3fd` SUCCESS at 04:01:30 UTC matches main; no open PR at initial check. Managed backup listing for original volume instance returned zero backups and zero schedules.

Proposed reversible Quick Quote owner preview in existing kit panel: reuses raw stage bounds, selected paint scope and current saved kit revision, requires explicit whole-scope materials review and consumables/overhead amounts; private read-only endpoint fetches fresh worksheet pricing on click. Shows minimum planning range, saved tier rate and replacement materials range only; VAT basis unverified, no offer comparison or manual rate override in this preview. Existing manual quote unchanged. Clears result and review on calculator input changes, kit refresh/save, navigation and focus; rejects obsolete in-flight responses, requires reload on stale kit. Synthetic browser regression added for raw payload, missing bounds, stale response, kit refresh and unchanged quote fields. Hosted execution and release pending. No production customer images, business/finance records, worksheet writes or provider changes. Physical iPhone camera/gallery/HEIC/JPEG and save/share/Back remain unverified, as do actual repair reconciliation and independent production recovery. No authority cutover.


## 7 December 07:02 UTC — #543 release verified; mobile preview lifecycle guard proposed

#543 main `9cd1e746fa1d7e42934d2bbc7339fdfac308bba2` passed [post-merge CI 47760883956](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47760883956). Railway deployment `034753fc-8b45-4777-a9d0-8860874bbb81` SUCCESS at 06:04:16 UTC matches main. Original 1024 MB /data volume remains mounted; no staged changes or active PR at initial inspection; zero managed backups and schedules.

Source review found that existing window focus/pagehide handling does not cover all installed PWA suspension events, and the mixed-kit single amount remains actionable on section closure. Proposed reversible client-only guard clears reviewed amount/range and invalidates outstanding responses on document hidden, pagehide, persisted pageshow and kit section closure; combined private preview also clears on its own section closure. No auto recalculation or write; existing applied quote fields remain untouched. Synthetic browser regressions cover pending responses, stale apply and restoration, not physical iPhone acceptance. Hosted CI and release pending. VAT basis cannot be established from the current numeric pricing settings and service inputs; do not enable comparison with proposed offers without evidenced matching basis. Real-job reconciliation and independent recovery remain blocked; no cutover or production writes.


## 7 December 09:00 UTC — #544 release verified; reverse timer linkage guard proposed

#544 main `381a0fb2a2d8f503254b2a8728d7cd544d53d509` passed [post-merge CI 47776703786](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47776703786). Railway deployment `48fe684d-a1f8-4c59-af48-bc7231d9875d` SUCCESS at 08:02:19 UTC matches main; original 1024 MB /data volume, no staged changes or active PR at initial inspection. Read-only managed backup listing returned zero backups and schedules.

Proposed read-only evidence guard in existing job bridge: require every saved session to have its exact reverse ledger link (same job, entry and operation), including original voided entries which remain excluded from active totals. A missing or competing saved-session link otherwise could be invisible to the forward join. Synthetic regression injects competing and missing entry links and checks readiness is withheld, then restored on removing the injected rows. Candidate counts remain evidence readiness only, not calibration or automatic benchmark inclusion; existing worksheet fallback and small sample guard unchanged. No owner authenticated device or native sample available; physical iPhone check also includes calculating, switching to Photos and returning to ensure stale Apply is unavailable until recalculation. No customer evidence in fixtures, no external photo transfer, live job edits, workbook writes or provider changes. Hosted CI and deployment pending; independent recovery, actual reconciliation and authority cutover remain unverified.


## 7 December 11:00 UTC — #545 release verified; original timer event ownership guard proposed

#545 main `8b54ed0f56cd19e49bd99199c01a60148098790e` passed [post-merge CI 47795800525](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47795800525); Railway deployment `346dfd8c-f800-40cf-a373-d6821f4f503f` SUCCESS at 10:01:16 UTC matches main. No open PR at initial check. Managed backup listing still returned zero backups and schedules.

Proposed read-only guard rejects orphaned timer events (missing session or session belonging to a different job) and unknown/nonterminal timer session states before accepting a direct saved timer candidate. Previously an entire orphaned event stream could disappear from the replay of surviving valid entries. Discarded sessions remain allowed; no change to original events, saved minutes, quote math or existing small-sample/fallback rules. Synthetic route regression injects and removes an orphan event and unknown state. Candidate count remains readiness only, not a verified final total or comparable repair. No authenticated physical iPhone or real native repair verified; no new J0077 calibration claim. Independent recovery and cutover remain blocked. Hosted CI and release pending; no live business, worksheet, provider or infrastructure writes.


## 7 December — #546 release verified; independent private final timer review proposed

#546 main `028d81aedc3902ee30ca63ffbf99fcba7da3ef6a` passed [post-merge CI 47815432290](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47815432290); Railway deployment `9786ffa7-1074-4d22-90c9-7c751a0d97df` SUCCESS at 11:59:31 UTC matches main. Existing 1024 MB /data volume, no staged changes or active PR at initial inspection; read-only managed backup listing returned zero backups and schedules.

Source review found an early return in private original labour review: a completed Bodywork & Paint job without an explicitly approved original estimate could never display independently intact saved timer evidence. Proposed reversible read-only change evaluates the existing bounded direct timer replay independently of original approval, then retains all original estimate/journal gates and the explicit withheld comparable-scope result. Synthetic owner route regression covers ordinary approval without original estimate confirmation, paused/resumed timer (60 active minutes, excluding break), completion, unauthenticated denial, invalid pause evidence, unchanged price/deposit/revision and no inferred estimate approval. No new time, price, payment, benchmark or original approval writes. Hosted CI and deployment pending. Real J0077 native evidence, physical iPhone/PWA acceptance and independent production recovery remain unverified; no cutover. No real business records, workbook, credentials, providers or infrastructure settings changed.


## 7 December — #547 release verified; whole-job reference scope guard proposed

#547 main `9188e5e797abc22e2935b8afa7948aae757a16a4` passed [post-merge CI 47836449536](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47836449536), including integration/regression and browser steps. Railway deployment `1ea12362-c04c-4f83-bbdc-779dcb0de0ef` SUCCESS at 13:58:58 UTC matches main. No open PR at initial inspection; read-only managed backup listing returned zero backups and schedules.

Current linked candidate data verifies identity and intact directly saved entries, not explicit comparable final scope or complete whole-job labour coverage. No native hours promoted to a benchmark; the existing worksheet service-only statistics and three-sample guard remain. Proposed scope-specific owner warning replaces the directional under-estimate warning when history is not like-for-like; whole-job context explicitly cannot populate body-line, colour-match, blend or reserve stages. Exclude duplicate detailed worksheet identities even if the separate reference count incorrectly reports uniqueness. Added a manual local photo-framing prompt for a wider daylight shot of adjacent panels and joins; no scope or price inferred. Existing panel/blend/check customer draft scope retained; optional separately priced trade blend and explicit customer choice remain to be implemented after matching pricing basis is verified. Synthetic regressions added; hosted execution and release pending. No authorized physical iPhone or real native J0077 scope/coverage verification, no customer photo transfer, business records, worksheet or infrastructure changes, no cutover.

## 7 December — #548 release verified; optional trade blending preview proposed

#548 main `b4b0f4c8e171a0387fdbcc3f137e7e9e1885cd5a` passed [post-merge CI 47861544021](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47861544021). Railway deployment `aa8a9758-7ac8-44d8-a942-59be580dcf2f` SUCCESS at 16:03:24 UTC matches main; 1/1 replica running, no warnings/criticals or pending infrastructure changes. No open PR at initial inspection. Read-only backup listing returned zero backups and schedules.

Existing Bodywork scope supports included blend and panel/check-first, but not separately priced optional trade blend or choice. Proposed reversible local preview reuses Quick Quote's existing owner-entered proposed base selling price and takes an explicitly owner-reviewed incremental selling amount, named adjacent panels, shared VAT basis and owner-reported pending/declined/requested choice. No guessed rate, VAT status, material cost, or automatic price approval. Exact pence sum only; no changes to base scope, hours, materials or price. Explicit review tied to input signature, invalidated by edits/backgrounding; optionally carries a private review note via existing CSRF-protected draft prefill, not a separate structured approval or customer publication. Requested blend still requires normal revised quote and approval. Synthetic JS regressions exercise amount/basis validation, tier/scope eligibility, no auto changes, stale review, and choice. Hosted tests/deployment pending. No physical iPhone or live native job acceptance, migration, reconciliation, data recovery, real records, photos, workbook, credentials or provider changes. Independent recovery remains a cutover gate.


## 7 December — #549 release verified; optional blend choice revision guard proposed

#549 main `929a510d4f9d8685f538485fd96f8e9063569e8f` passed [post-merge CI 47886877996](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47886877996). Railway deployment `81683a73-590c-4f5e-82eb-1fe97e77f036` SUCCESS matches main. No open PR at initial inspection. Read-only backup listing returned zero backups and schedules.

Source review: #549 invalidated the private review checkbox after changes, but a reported requested/declined choice remained selected even after changing the actual offer. Proposed local guard resets the choice to pending when selling amounts, VAT basis, service, work description, optional panels, tier or paint scope change (including silent updates detected before handoff); in-page navigation also invalidates the review. Owner can explicitly record a fresh choice and review. No change to base hours, materials, price or scope. This is local draft hygiene, not durable structured customer choice or approval. Synthetic regression added; hosted tests and release pending. No physical iPhone or native reconciliation verified; no live business records, workbook or provider writes. Independent recovery remains a cutover gate.


## 7 December — #550 release verified; private draft search retention proposed

#550 main `c6a1255bc89570b4f58716c9583c3c94267e7d17` passed [post-merge CI 47906136603](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47906136603). Railway deployment `18b607d7-0523-4d5a-8a57-4378aa00f700` SUCCESS at 20:00:13 UTC matches main. No open PR at initial inspection; existing 1024 MB /data volume and no staged changes. Read-only backup listing returned zero backups and schedules.

The existing bodywork prefill customer search submits original hidden notes/tier instead of the current edited form and discards other unsaved fields. Proposed reversible fix associates the search controls with the live draft form and a distinct CSRF-protected non-saving search intent. Bounded field retention, exact selected customer/vehicle checks, same operation ID, no write or approval; unfinished fields can be searched before normal save validation. Synthetic route regressions added; hosted CI and deployment pending. No physical iPhone, real native reconciliation or automated photo estimation acceptance. Structured optional blend approval remains independent. No production business records, workbook, photos, provider or infrastructure changes. Independent recovery remains a cutover gate.

7 December follow-up: initial #551 head 9f79e85b failed integration run [47918972249](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47918972249) (1126 tests, one error in grouped-jobs form lookup due to attribute order; browser step skipped). Grouped-jobs test now locates nativeWorkForm by identity and retains existing validation, exact IDs and return-path assertions. Bodywork search remains the first non-saving submitter (including no-JS fallback); ordinary detail-field Enter is suppressed in the enhanced UI; explicit Save uses a distinct intent, and marked handoffs without a recognised intent fail closed. Validation failure retains the handoff controls. Added disposable search → native job draft → reload and idempotent retry assertions, plus Node browser-behaviour keyboard tests. New exact-head CI pending; no merge until both suites pass. Railway remains on #550 at 20:00:13 UTC; backup listing still zero schedules/backups. No owner/iPhone, J0077, or real photo estimate acceptance. No live records or provider changes.


## 8 December — #551 exact release verified; private photo observation handoff proposed

#551 merged at 00:06:40 UTC, main `4aec5cc970d467651d9a2214707e7775ba0d705f`. Exact PR head `55d03ce1949731cc91f6cffa80380a21fae90e18` passed [CI 47940182704](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47940182704); exact main [CI 47950716109](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47950716109) passed integration/regression and browser-behaviour steps. Railway deployment `985b468a-9d3e-4c99-afc4-7e879f4dfe24` SUCCESS at 00:07:15 UTC matches main. No active PR at initial inspection; read-only backup listing zero backups and schedules.

Next reversible photo-to-draft slice: the local manual observation previously did not survive the handoff. Add an opt-in text-only private note of the chosen observation and existing decisive inspection prompt when at least one local preview is accepted. New selections, changed observation, clearing and existing navigation invalidation reset the opt-in; pending decode cannot carry a note. No images, file names, EXIF, price, stage hours, confirmed scope or AI estimates are copied. Existing manual calculator, fresh saved-rate preview and approval remain unchanged. Combined notes exceeding the existing 1500-character limit are withheld with a clear message rather than silently truncated. Synthetic browser-behaviour test covers scuff/wider framing, pending decode, clear/navigation, opt-in and untouched hours/scope/price. Hosted CI and release pending. Physical iPhone camera/HEIC/JPEG and customer PDF Share/Back remain separate acceptance gates; J0077 and comparable native benchmarking remain unverified. No real customer photos, production records, worksheet, provider or infrastructure changes; independent recovery and cutover remain blocked.


8 December follow-up: #552 initial exact head `2733bcf482e8f07006538acdb40aad05253c90d1` [CI 47951682652](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47951682652) failed one of 1126 integration tests because a generated work ID contained the same four digits as the synthetic card suffix; browser checks were skipped. Corrected the existing Square privacy test to enforce the exact response field allowlist, exact work identity, opaque ID/digest formats, and absence of the card suffix in every non-opaque field and as an exact quoted value anywhere. Existing email, registration, no provider call, no mutation and no receipt/settlement confirmation checks retained. No production Square code changed. Railway read-only inspection still shows #551 SUCCESS at 00:07:15 UTC, exact main CI 47950716109 green; no backups or schedules. No duplicate PR or new feature started; rerun full exact-head checks before merging #552. No physical iPhone or real-job reconciliation acceptance.


## 8 December — #552 release verified; cancel stale local photo decoding

#552 main `fd60726007e7897026db0ab742c92e9670fdb1af` passed [post-merge CI 47966887942](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47966887942), including integration/regression and browser behaviour. Railway deployment `22e02fcf-4c7f-4afd-b625-31335d2b71c8` SUCCESS at 01:58:03 UTC matches main. No open PR at initial inspection; original volume instance read-only backup listing returned zero backups and schedules.

Source gap in the local photo intake: clearing during decode previously left the busy lock held until the old decode finished. If a new selection were permitted without isolating the old completion, its finally block could unlock the replacement review. Proposed reversible fix cancels the local image load, revokes its object URL and detaches the image source, releases the old selection lock on Clear/navigation, and scopes completion to its own abort controller. Persisted page restoration clears previews and private handoff review; normal picker return is not treated as navigation. Synthetic browser regressions cover replacement while an old decode is pending, stale completion, persisted pageshow, and local URL cleanup using a stub image decoder. Existing scope, hours, material costs, saved-rate range preview and price unchanged; no automatic estimate, upload, provider changes, customer publication, live records or workbook changes. Hosted CI and release pending. Actual iPhone Safari/PWA camera/gallery/HEIC/JPEG and PDF return/share remain unverified; J0077 native linkage/calibration, external AI photo data-flow approval, independent recovery and authority cutover remain separate gates. Next safe slice after this: validated same-job PDF return route, or photo-assisted estimate inputs with verified data controls; avoid duplicate branch work.


## 8 December — #553 exact release verified; same-job PDF return origin proposed

Railway SUCCESS at 04:08:11 UTC on main e3d140a8b01ec750c40e7fbc53d2abcc9af8f50e; exact post-merge [CI 47984119949](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47984119949) completed successfully. No open PR at start. The timer and labour-document entry links currently lose origin in the preselected customer PDF picker. Proposed reversible slice carries an enumerated timer/labour/job-card origin and exact origin job through customer-scoped picker, search, pagination and preview; server rechecks eligible same-customer exact selection, constructs only internal routes, and drops origin on changed, group or invalid selection. Existing group and single reviewed job fallback, opaque PDF tickets, 15-minute review expiry, Share/download and cost opt-in unchanged. Added synthetic integration tests for all three origins, search/paging/review, changed/mixed/empty selection and wrong customer/invalid origin. Hosted CI and deployment pending. Physical iPhone Share cancellation and return in Safari/PWA, camera/gallery/HEIC acceptance, automated image estimate, J0077 reconciliation and independent recovery remain unverified. No real customer data, photo transfer, production records, workbook or provider changes; no authority cutover.

## 8 December — #554 release verified; distinguish partial point estimates from reviewed zero

#554 main `45788961ab616bbf29ccc5e8ce52fdcf78b6deb4` passed [exact post-merge CI 47998631852](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/47998631852), including integration/regression and browser behaviour; Railway deployment `714d212f-5eda-4324-831b-225e8c02184e` SUCCESS at 06:00:44 UTC matches main. No active PR at initial inspection. Read-only backup listing still returned zero backups and zero schedules.

Source gap: the existing point-estimate path treats blank stage hours as arithmetic zero and labels the resulting sum reviewed, even in the photo-to-draft handoff; the optional range already distinguishes missing inputs. Proposed reversible UI-only slice labels the entered subtotal partial and lists pending applicable stages, carries that distinction into private draft notes, and prompts review before using copied hours to quote. Explicit reviewed zero is distinct; excluded blending stays excluded, and named included blends still require positive time. No changes to scope, entered hours, rate calculation, material charges, approval or existing manual fallback; no automatic estimate or customer data flow. Synthetic browser-behaviour regression added; hosted execution pending. Physical iPhone camera/gallery/PDF share and J0077 comparable evidence remain unverified; external photo AI data-flow approval and independent recovery remain open. No production records, photos, workbook or provider writes; no authority cutover.


## 8 December — #555 exact release verified; guard reviewed kit application against changed quote context

#555 main `4ba77b4547fad3621ce89a09bdb74600b94bcedb` passed [post-merge CI 48015864810](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48015864810), including integration/regression and browser behaviour. Railway deployment `58b8810d-624c-48da-b724-7b3aeab977c3` SUCCESS at 08:03:16 UTC matches main. No open PR at initial inspection.

Source gap: the single-quantity clearcoat Apply action retains a cached cost after a different service, tier or paint scope is selected, or after in-page calculator navigation. A silent quantity or kit change could also reuse the old cost. Proposed reversible UI guard binds the reviewed amount to the exact current saved kit ID/revision, entered mixed ml and repair context, invalidates on context changes and calculator departure, and rechecks before accepting a response or applying. A failed kit revision refresh no longer leaves the old catalogue marked loaded. Other materials remain explicitly editable; application still replaces (never adds to) the existing allowance. Synthetic regression includes changed service/tier/scope/panels, silent quantity/kit changes, navigation, late response and repeated replacement. Hosted tests and release pending. No automated photo estimation or VAT inference. No production records, photos, workbook or provider writes. Physical iPhone and J0077 comparable evidence remain unverified; independent recovery remains a cutover gate.


## 8 December — #556 exact release verified; editable point-stage starting values from owner bounds

#556 main `27d99f017f395aee485af375ccbd71ec20af07fb` passed [post-merge CI 48035841130](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48035841130). Railway SUCCESS at 10:04:30 UTC matches main. No open PR at initial inspection. Keep the already shipped kit Apply guard unchanged.

Next reversible photo-assisted manual workflow slice: the current optional planning bounds and combined saved-rate range are separate from the editable point-stage hours. Preview deterministic midpoints (round half-up to hundredths) for blank stages only, with explicit owner action to fill those blanks. Require complete applicable bounds including explicit zero, preserve existing point entries (including zero), withhold if an existing point falls outside its bounds, validate all proposed stages before editing, and exclude unselected blending. Reuse the existing point-estimate and Quick Quote calculator; no automatic changes to calculator hours, pricing, materials, VAT, selected scope, records or approvals. No AI-derived hours or photo upload. Synthetic browser-behaviour regressions cover incomplete and silently changed bounds, rounding, non-overwrite, scope and unchanged quote fields. Hosted CI/release pending. Physical iPhone camera/gallery/HEIC, 3.50h partial Copy/search, clearcoat fixture and Share/cancel/Back remain separate acceptance checks; no real J0077 comparison or independent recovery verified. No production records, workbook, photos or provider changes; no cutover.


## 8 December — #557 exact release verified; retain private labour range origin

#557 main `5bf143a7cee2165fb89526eab120159699bbf9bf` passed [post-merge CI 48056076253](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48056076253); Railway SUCCESS at 12:05:57 UTC matches main. No open PR at initial inspection. The midpoint action remains an explicit manual shortcut.

Proposed reversible client-side handoff records current owner-entered low/high bounds, individually filled midpoint origins and chosen stage hours (including explicit zero) in existing editable private draft notes. Point edits retain the earlier suggestion; scope, bounds, service or tier changes invalidate the origin, even after restoring previous input values through normal input/change events. The draft handoff rechecks current context; no automatic rates, price, approval, blend, customer publication or schema changes. Existing note length limit and explicit save remain; this is not immutable approved estimate evidence. New synthetic JS tests and HTTP draft/search/save and customer document privacy tests added; hosted CI and deployment pending. Physical iPhone, J0077 independent linked timer evidence, image estimation and actual off-platform recovery remain unverified. No live business records, provider, workbook, photos or infrastructure writes; no historical authority cutover.


## 8 December — #558 exact release verified; bounded local photo preview recovery

#558 main `50e3484737a15a7faeeada369aa5fe14e0601446` passed [post-merge CI 48077343359](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48077343359). Railway deployment `31bba1c3-11e8-4635-8a92-3bf786f9394f` SUCCESS at 14:05:58 UTC matches main. No open PR at initial inspection. Private range provenance remains editable planning evidence, not approved original estimate evidence.

Independent source gap: local image decode waits indefinitely for load/error unless manually cleared or navigated away. Proposed reversible local-only 15-second per-image load deadline, with clear JPEG/smaller-photo fallback, existing object URL and listener cleanup, and no stale completion or implicit carry into the draft. A slow file read or suspended browser timer is not guaranteed to meet this deadline; no claim of physical iPhone failure or acceptance. Added a deterministic stub-decoder regression for timeout, resource cleanup, late old load, replacement, explicit observation carry and unchanged scope/hours/price. Existing #553 cancellation is preserved. No photo uploads, external AI or automatic estimate, real job or workbook writes, migration, or infrastructure changes. Hosted tests and deployment pending; independent backup verification, J0077 matched timer evidence and physical iPhone acceptance remain open.


## 8 December — #559 exact release verified; private owner offer handoff

#559 main `a7a65f0aa7889e3faf37edbaf4ae8ca387007b40` passed [post-merge CI 48101280631](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48101280631). Railway deployment `185a37b0-8cc4-4b8d-9244-7e8557888d33` SUCCESS at 16:04:31 UTC matches main. No open PR at initial inspection.

Source gap: the bodywork prefill submits only tier and private notes; the existing owner-entered Quick Quote selling amount is not retained. Proposed optional reviewed private text handoff of that amount, never automatically saving an estimated or agreed price. Positive bounded pounds/pence only; VAT basis is explicitly unknown. Changes to point/bounds, scope, selected service/tier, description, figures or price invalidate review, as does leaving or suspending the page. Uses existing draft note limit and explicit save/review. No automatic pricing or image analysis, approval, scope or record changes. Synthetic controller regression added; hosted CI and deployment pending. Physical phone acceptance, independent J0077 timer evidence and off-platform recovery remain open; no customer photos, live records, Sheets or provider changes.


## 8 December — #560 exact release verified; local private draft preview and note budget

#560 main `236734d033246529adfc2e96ca8563302f0ff10e` passed [post-merge CI 48124882338](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48124882338), including integration/regression and browser behaviour. Railway deployment `6277ac98-c479-4877-9a79-d9d838bfb818` SUCCESS at 18:00:11 UTC matches main. No open PR at initial inspection.

Proposed independent reversible usability slice: the combined private notes (scope, pending stages, range provenance, optional blend, observation and reviewed offer) may exceed the existing 1500-character prefill limit without warning until Continue. Provide an explicit local read-only preview and exact Unicode character count using the same composer as Continue; warn before opening the draft, preserve the existing limit and revalidate current inputs at submission, never submit the preview itself. Clear preview on edits, Clear photos and calculator departure/page suspension. Existing description cap, opt-in reviews, calculator, draft search/save, customer document filtering and approval unchanged. Synthetic mounted-controller regression covers partial 3.50h, identical preview/prefill, changed/silent inputs, over-limit blocking, retry and unchanged quote figures. Hosted checks and deployment pending. No automatic photo estimates or upload, customer sends, live records, workbook or provider changes. Physical iPhone acceptance, matched J0077 evidence, approved external photo-data flow and independent detached recovery remain open; no authority cutover.


## 8 December — #561 exact release verified; private calculator hours comparison

#561 main `12205db7ddbaab889994adf8618046d2717954df` passed [post-merge CI 48148472305](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48148472305). Railway deployment `4cdf585e-a67e-4340-bfe7-ce0ede2b1a4e` SUCCESS at 19:59:36 UTC matches main. No open PR at initial inspection.

Source gap: the private handoff describes chosen stage hours but omits a different current Quick Quote hours field, and the estimate warns only when that field is smaller than the entered stage subtotal. Retain a concise private discrepancy note in the same preview and submit composer, distinguish explicit zero, blank and invalid hours, and invalidate the local preview on explicit Copy. A partial subtotal is not a complete estimate; neither field is evidence of the effective price basis or saved timer. No new approval, price, scope, VAT inference, customer disclosure, database change or automatic calculation. Synthetic mounted controller and pure comparison tests added; hosted checks and deployment pending. Physical iPhone, automatic photo estimation, matched J0077 and independent backup recovery remain open. No production record, photo, workbook or provider writes; no cutover.


## 8 December — #562 exact release verified; bind reviewed photo observations to repair context

#562 main `2200868455cfab0d8e986f3542a6098934beb0dc` passed [post-merge CI 48171769638](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48171769638), including integration/regression and browser behaviour. Railway deployment `b5bd8ac0-c089-4f81-8b7e-483238af4d95` SUCCESS at 22:02:02 UTC matches main. No open PR at initial inspection.

Source gap: an explicitly checked local photo observation can be silently carried into a different repair scope, panel description or selected Cost Library service because the checkbox is currently bound only to photo selection and observation changes. Proposed reversible local guard binds explicit review to current service, scope, panel names, work description, observation and photo revision. Normal edits invalidate review without removing photos; a silent changed context is rechecked at note composition. Labour and material edits do not change photo review, and no hours, scope, rates or price are inferred. The same private note composer is used for Preview and Continue; no photo upload, new schema, external AI, approval or customer disclosure. Synthetic controller regressions cover explicit review, changed and restored context, silent changes, re-review and retained pixels/figures. Hosted CI and release pending. Physical iPhone acceptance, independently linked J0077 timer evidence, approved external photo-data flow and detached recovery remain open; no production records, workbook, photos or provider writes; no cutover.


## 9 December — #563 exact release verified; selective local photo replacement

#563 main `db4dcd698e92e7d6911c249772ceecb51b48c01f` passed [post-merge CI 48191918035](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48191918035), including integration/regression and browser behaviour. Railway deployment `37fb4aeb-91b5-49d5-92fb-c5a337b78ba5` SUCCESS at 00:00:17 UTC matches main. No open PR at initial inspection.

Independent reversible multi-photo usability slice: the current Clear action discards every accepted local photo even if only one angle needs replacing. Add an explicitly selected numbered preview removal (no filename or metadata), release only that canvas pixel buffer, preserve remaining photos and all quote figures, invalidate observation carry and private draft preview, and disable removal during local decoding. Synthetic controller coverage includes middle/last removal, re-review, pending decode, invalid selection and replacement. Hosted CI and release pending. No automatic image estimates, upload, production records, provider changes or workbook writes. Physical iPhone camera/gallery/HEIC and customer PDF Share/Back, J0077 matched timer evidence and independent recovery remain unverified; no authority cutover.

## 9 December — #564 exact release verified; explicit inadequate-photo evidence gap

#564 main `1f98d5d488ee8b81f09d6f5d06ea6eacf7fc082a` passed [post-merge CI 48210162601](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48210162601), including integration/regression and browser behaviour. Railway deployment `1a515ef5-4809-4bae-9474-16a7faf44f1f` SUCCESS updated 02:05:28 UTC matches main. No open PR at initial inspection. Read-only backup listing returned zero backups and schedules.

Independent photo-to-draft slice: the current reviewed observation choices have no explicit way to record inadequate damage detail (blur, glare or obstruction) even when a local photo passes format/dimension checks. Add an optional owner-selected evidence gap and decisive close-up/whole-panel daylight prompt, with inspection if still unclear. Do not infer damage-specific labour, materials, blending or pricing. Carry only explicitly reviewed text using the existing private composer, preserve manual estimate fallback and existing scope/figures. Synthetic mounted preview/Continue coverage checks opt-in, no public scope leakage, no automatic save or price change, cleared review and no local URL in notes. Hosted checks and deployment pending. No external image analysis, production records, workbook or provider writes. Physical iPhone, matched J0077 timer evidence and independent backup recovery remain open; no authority cutover.

## 9 December — #565 exact release verified; work-description midpoint provenance guard

#565 main `f199f89f1ff0e39ca847fbb082c34fd0b8a13778` passed [post-merge CI 48225713486](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48225713486), including integration/regression and browser behaviour. Railway deployment `4f6a1540-1091-427a-9a0f-df1cd916ece4` SUCCESS updated 04:05:15 UTC matches main. No open PR at initial inspection.

Source review: existing midpoint provenance covers bounds, scope, panels, service and tier, but not the free-text work description, which can materially change the repair without changing those controls. Add description to context and input/change invalidation plus handoff-time check. Preserve chosen hours, manual zeros, calculator and price fields; a fresh deliberate fill after invalidation may establish new evidence only for newly filled stages, with the older origin explicitly invalidated. Synthetic controller regression extends the 4–5h/4.50h/4.75h fixture to description changes and restoration, silent description edits and new fill. Hosted tests and deployment pending; actual customer-search/PDF entry points not independently reverified in this slice. No production records, images, workbook, provider or infrastructure changes. Physical iPhone, J0077 saved timer evidence, automatic image estimation and independent recovery remain open; no authority cutover.


## 9 December — #566 exact release verified; historical range snapshot handoff

#566 main `0418c10648cdf4013efa103800f4a986a28d482b` passed [post-merge CI 48240788716](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48240788716), including integration/regression and browser behaviour. Railway deployment `e2ee5d96-5ca9-4537-a021-b7710d434d00` SUCCESS updated 06:04:22 UTC matches main. Initial open PR search returned none; read-only backup listing returned no backups or schedules.

Independent handoff safeguard: range notes become editable historical calculator snapshots on the native draft, where the owner can change scope/service/tier independently. Explicitly label the private range snapshot and require recheck after scope or tier changes, without reinterpreting notes, changing prices or adding approval or schema. Extend actual mounted Preview/Continue composition regression (4–5h, earlier 4.50h, chosen 4.75h, manual zero, silent description change) and synthetic HTTP prefill/exact identity search/deliberate idempotent save/single and grouped customer document regressions for both valid and invalidated origin text. These are separate browser and HTTP fixtures, not a physical device or production end-to-end run. Hosted checks pending. No production records, photos, workbook, provider, billing or backup changes. Physical iPhone acceptance, independently matched J0077 evidence, automatic image estimates and independent detached recovery remain open; no authority cutover.


## 9 December — #567 exact release verified; Square scheduled service evidence

#567 main `03ab8217934f4a1c983b70d9a4ac5141515c428f` passed [exact push CI 48266671860](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48266671860). Railway deployment `e0254791-a3d9-4b80-bcc1-b94345ed6067` SUCCESS at 09:03:00 UTC matches main. No open PR at initial inspection.

Source gap: the existing inbound Square booking snapshot retains location, exact booking ID, version, status and start only; it discards the service segments. Native maintenance has separate owner-controlled planned/completed visits and cannot safely infer a match from calendar text or amount. Proposed first independent slice: retain only valid service variation IDs/versions and scheduled minutes in a separate revision-scoped snapshot table on existing explicitly authorised refresh, and show them under one booking in the owner-only Integration Health > Square booking snapshot. No staff/customer/notes/addresses, pricing, payments, native visit creation, provider write or change to legacy snapshot readers. Existing snapshots without segments remain readable without migration on GET; missing/malformed or newer missing evidence is unknown, not zero; same-version contradictory valid evidence aborts the transaction. Synthetic owner-route and snapshot tests cover two segments in one booking, replay, stale version, conflicting revision, no provider call on GET and private field exclusion. Hosted checks and deployment pending.

Multi-calendar source identity/occurrence mapping is not implemented in the current primary-only live calendar check; the three-calendar-mirror regression and exact native maintenance/invoice/receipt linkage are still pending, not inferred by this slice. Scheduled source status is not completed work or paid revenue. No production refresh, customer record, booking, payment, workbook, billing or infrastructure change was performed. Physical iPhone acceptance, automatic image estimation, J0077 matching and independent backup/restore remain open; Sheets authority unchanged.


## 9 December — #568 exact release verified; separate Square source review in native maintenance

#568 main `61b1d3445dc614d2959d9f1abcd30c15df65549d` passed [exact push CI 48280092572](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48280092572), including integration/regression and browser behaviour. Railway deployment `e804e8b3-0148-4458-a6ee-b7818c59b808` SUCCESS at 10:20:46 UTC matches main. No open PR at initial inspection. Authenticated owner production route not independently exercised; no production refresh.

Independent reversible owner workflow slice: show existing bounded read-only upcoming Square evidence beside, not merged into, active native maintenance ledger; use stored exact booking ID/version and separate scheduled segment count, and link to existing booking snapshot and payment review. Explicitly label source scope (not necessarily washes), unmatched native visit, unknown completion/payment, no combined counts/revenue. Source failure must leave native visits accessible. Synthetic regression creates a native planned visit and one separate two-segment Square booking at the same time, replays snapshot, checks no new work or visit and no changed native revision, owner-only access and no private source in customer portal. This is not an exact identity join, invoice reconciliation, or three-calendar mirror regression. The live conflict checker is still primary-only, and native visits lack an exact provider booking identity; no inference from time/price/text and no wider calendar permissions or production writes. Hosted CI and deployment pending. Physical iPhone, automatic image estimation, independently matched J0077 timer/scope and independent backup/restore remain open. Read-only Railway backup check returned zero backups and schedules; no cutover.


## 9 December — debt desk release and reviewed single-row transfer

At inspection #570, #571 and #572 were merged. Exact pre-merge HQ tests 48295472147, 48296067298 and 48296900544 passed; exact push CI 48295702120, 48296373032 and 48297136982 passed. Railway SUCCESS on #572 main `80c73efdc706afea4d243077b55c1073f760f40e` at 12:00:52 UTC includes the preceding debt desk and payment comparison changes; prior individual Railway deployments now superseded. #569 exact head CI 48286972446 passed integration/regression and browser tests; merge `d19810ead56086f036524f2e07636e075e9c0a9a` Railway SUCCESS at 12:02:24 UTC; post-merge CI 48297415806 initially running. Authenticated live UI not independently exercised. No real sheet refresh.

New reversible slice: one unambiguous commitment row from the existing bounded Sheets comparison can be previewed then explicitly confirmed into the existing private creditor register. Re-read both sources before confirm, bind confirmation to source snapshot and session with server signature, and recheck candidates atomically within existing case save transaction. Existing revision and operation replay protections retained. Same-name or reference overlaps (including archived), incomplete native coverage, missing scope/reference, closure or casework overlap require manual review; separate accounts remain separate and no source totals are summed. Historical listed amount/date/status retained as a private source note, not a verified full balance, monthly commitment or affordability input. No casework auto-import, real case data, Sheet write, payments, creditor outreach or new debt store. Synthetic route tests added; hosted CI and deployment pending. Next: broader manual reconciliation of ambiguous/distinct accounts and phone-first reviewed letter evidence using the existing evidence timeline. Real-data affordability and statement reconciliation, physical iPhone acceptance, automatic image estimation and independently matched J0077 remain open. Railway read-only backup inspection returned zero backups and schedules; no authority cutover.

## 9 December — Today checklist follow-up dates

#574 is live on main b72d4fd850d7619c66227c7b1e387c7951139400; Railway 7e381a68-3bcb-4768-a760-2740e8cc71fb SUCCESS, updated 13:04:43 UTC; exact push CI 48308273725 successful. No open PR or unreleased main at initial inspection. #573 is included in this release. Owner acceptance remains separate.

Independent Today slice: explicit Waiting date or no deadline, reschedule or clear for existing active items, unchanged due-today default for quick add, dated Waiting items remain due/overdue when review arrives. Atomic revision protection, no changes to completed tasks through date forms, no assistant task mutations or external action. Old forms without explicit waiting date decision reject safely. Synthetic HTTP tests added; CI/release pending. Owner phone acceptance and private digest/opt-in delivery remain separate. No live checklist writes in development.

## 9 December — Today daily summary preview

#575 verified live on main c8b6f3a0e366f87d0d47c25c2ed83bbb3c656e9a; Railway 923a7d3a-ed58-4f3d-9833-57df7615e439 SUCCESS at 14:29:11 UTC, exact push CI 48324326904 success. No open PR at start. Owner device acceptance remains separate.

New slice: owner-only Today → Preview daily summary. Read-only London-date counts of currently done today (not limited to the recent list), active due today, overdue and waiting for later/no date. Waiting reviews reaching their dates count as due/overdue instead. Reopened tasks no longer count as done. No titles, external data, push subscription or sends, no scheduler or preference writes; this is preview only, not opt-in delivery. Synthetic tests cover privacy, counts across midnight, more than 20 completions, reopen and waiting semantics. Hosted checks and release pending; opt-in preferences, reuse of existing push enrolment and physical phone receipt remain separate gates. Railway read-only backup inspection returned zero backups and schedules. No live records modified.


## 9 December — Today device preference and typed notification boundary

#576 main `83a5724590c9ce6894a8d74dc3ab8c80ecd008d7` passed [exact push CI 48336786966](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48336786966), including integration/regression and browser behaviour. Railway deployment `2ca32a90-a4e7-4645-a1f3-7ece959e4ccb` SUCCESS at 15:29:03 UTC matches main. No open PR at initial inspection. Private owner route not independently exercised; this release is only a read-only count preview.

Proposed next slice: Today summary links to existing owner-only private phone device manager. Shared device registration, separate explicit per-device Today consent default off, revision-bound and independently revocable even if key becomes unavailable; revocation/re-enrolment cannot carry previous consent forward. Timer preview consent unchanged. Worker uses fixed generic text, distinct tag and same-origin /hq/today for typed Today payload; typed timer and legacy payload-free timer keep existing route/tag. Unknown/malformed kinds ignored; arbitrary payload text and destinations never used. Synthetic HTTP and worker tests added. This is consent/preferences and worker routing only, not a sender, schedule, daily delivery deduplication, or phone acceptance. Future delivery must recheck current consent, application key, London date/window, device revision, eligible action counts and one-per-day delivery evidence. No phone sends or production data writes. Railway read-only backup check returned zero backups and zero schedules; historical cutover remains blocked.


## 9 December — #577 exact release verified; dormant daily reminder eligibility gate

#577 main `60c2e4d773e9d5df06416ef4bea9c82ad1efcabf` passed [exact push CI 48355691433](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48355691433); Railway `348f39be-cef1-4fa1-bda9-b9e106dc5039` SUCCESS updated 16:58:23 UTC on exact main. No open PR at initial inspection. Authenticated owner UI and physical iPhone notification tap remain unverified.

Next independent slice: canonical private count-only preview also shows open tasks without deadlines. Dormant internal attempt reservation gate uses a proposed 17:00–20:00 Europe/London review window (not an active schedule), current owner/device/key and consent revisions, due/overdue counts only, no completion claim for undated work, and durable atomic device/London-day uniqueness across revocation/re-enrolment. Returns only typed generic payload; reservation is not delivery evidence. No caller, network sender, schedule, live attempts or phone messages; actual transport must recheck consent at handoff and separately record provider outcome, with no blind retry of uncertain attempts. Synthetic tests include DST, no-action suppression, stale consent/key, independent devices and concurrent reservations. Hosted CI/release pending. Railway read-only backup listing remains zero backups and schedules; no live data, infrastructure, payment, booking or Sheets changes. Debt/quote/maintenance and detached backup gates remain open.


## 9 December — #578 exact release verified; dormant transport handoff

#578 main `0222d0359cc93f00cd1293daf01dca3e155e6487` passed exact push CI [48381093198](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48381093198). Railway `9c5f0946-b330-4258-89e6-eb9aaa484f82` SUCCESS updated 19:02:55 UTC matches main. No open PR at initial inspection. The previous private preview and device preference remain live; physical owner acceptance remains unverified.

Next slice: dormant internal transport handoff, durable per-device London-day reservation before handoff, final current revision/key/consent/action/window recheck serialized with revocation, fixed typed Today payload and separate withheld/provider-accepted/uncertain outcome without subscription or error details. No concrete Web Push transport, credentials, caller or schedule. Provider acceptance is not phone receipt; never blindly retry an uncertain same-day attempt. Synthetic tests cover typed payload, timeout, revocation or action completion between reservation and handoff, suppression and concurrent attempts. Actual bounded, non-retrying transport and authenticated owner-scoped dispatch integration still require implementation and review; the handoff currently holds the registration store write lock, so a future transport must have a strict short timeout and no database callbacks. No real sends, live data writes, billing or schedule changes. Existing debt, photo workflow, maintenance and backup/cutover gates unchanged. Hosted CI/release pending.

## 9 December — #579 exact release verified; dormant bounded Web Push adapter

#579 main `2c7619385ed533e0a242ce727bb9aba854a81258` passed [exact push CI 48404693974](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48404693974). Railway `f44e96a4-0fbb-41a9-bb81-f63db7fc1d30` SUCCESS updated 21:03:49 UTC on exact main. No open PR at initial inspection. Backup read-only inspection remains zero backups and schedules.

Next slice: dormant Apple-only typed Today transport using pinned pywebpush, strict public/private P-256 match, explicit mailto contact, no redirects/proxy/retries, two-second request timeout and four-second isolated process timeout, zero TTL, suppressed output and minimal child environment. Synthetic key generation and mocked HTTP only; provider acceptance remains distinct from physical receipt. No caller, schedule, production credential inspection or changes, phone sends, or live data edits. Configuration and authenticated dispatch integration, exact CI/release, owner consent and actual iPhone tap remain separate gates. No debt, quote, maintenance or cutover gate removed.


## 10 December — #580 exact release verified; reviewed manual handoff

#580 main `e49ea0588edc59b2a7e60a5531c1690b812fa268` passed [exact push CI 48426919230](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48426919230). Railway deployment `e06f555f-9087-46e1-8ca1-4873be98a721` SUCCESS at 23:06:26 UTC on 9 December matches main. No open PR at initial inspection. Read-only backup listing remains zero backups and schedules.

Next slice: owner-authenticated, CSRF-protected explicit manual request from existing private phone devices, separate deployment gate HQ_TODAY_PUSH_MANUAL_ENABLED (off by default), matching key/contact configuration and current device opt-in/revisions. Reuse London window, due/overdue, daily reservation, final consent check and bounded Web Push transport. Private no-store outcome distinguishes provider acceptance from receipt, skipped/withheld and uncertain without automatic retry. No automatic scheduler, configuration changes, production credential inspection or actual phone sends. Synthetic HTTP test uses disposable records and a fake transport, hosted CI/release pending. Once separately configured and authorised, owner must request on opted-in Home Screen iPhone and verify lock-screen tap; this is manual acceptance groundwork, not verified automatic delivery. Existing debt, maintenance, quote and detached backup/cutover gates unchanged.

## 10 December — #581 exact release verified; configuration readiness

#581 main `2de6d424110779af97d310bdf7a7947929897796` passed [exact push CI 48444577926](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48444577926). Railway deployment `50b0d391-9279-4923-a0d3-0349d1c72520` SUCCESS at 01:00:02 UTC matches main; no open PR at initial inspection. Read-only backup listing remains zero backups and schedules. Railway variable names-only inspection returned none of the four required push configuration names (HQ_TIMER_PUSH_PUBLIC_KEY, HQ_TODAY_PUSH_PRIVATE_KEY, HQ_TODAY_PUSH_CONTACT, HQ_TODAY_PUSH_MANUAL_ENABLED). No credentials read, generated or changed.

Next reversible slice: private device view shows allowlisted local configuration states (missing, invalid, disabled, configured), with synthetic key validation tests. Local validity is not device opt-in, provider acceptance, phone receipt or scheduled delivery. No network calls or live writes from readiness check. Configuration requires separately authorised secure provisioning of a matched P-256 pair, contact and manual gate, then owner registration/opt-in and actual Home Screen iPhone receipt and tap. No automatic delivery or duplicate schedule. Hosted CI/release pending; all creditor, maintenance, quote and detached backup/cutover priorities remain.


## 10 December — #582 exact release verified; private letter intake

#582 main `86a1bb5a647c0f31719214a9ce4df7d98a20ccbd` passed [exact push CI 48460643636](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48460643636). Railway deployment `eb00adfa-64d9-46b1-bc3b-a431b0f073a6` SUCCESS at 02:58:02 UTC matches main. No open PR at initial inspection; read-only backup listing still zero backups and schedules. Push credential provisioning and actual Home Screen iPhone receipt/tap remain separate blockers; no credentials or schedules changed.

Next independent reversible slice: owner-only Debt desk > Review a creditor letter, manually transcribed facts (no upload/extraction), strict original creditor/reference/liability match with bounded completeness and ambiguity guards, signed explicit preview and transactional recheck against existing cases before append to the existing evidence log. Separate arrears/full/unknown amount, requested/reported-confirmed hold, external date and internal proposed date as evidence text only. No change to current balances/status/deadlines, no new cases, no payment, sending or provider calls. Exact replay idempotent; new possible duplicate letter reference/date withheld. Synthetic route tests cover no write on preview, consent, stale case, new overlap, same-name distinct accounts and unchanged case values. Hosted CI and deployment pending; physical iPhone and actual letter use unverified. All existing quote, maintenance, creditor reconciliation and detached backup/cutover gates remain.


## 10 December — #583 exact release verified; casework reconciliation hints

#583 main `886239a8a35aa5b965c08286df98ae19cceb49f4` passed [exact push CI 48476743848](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48476743848); Railway deployment `7fdd9cfb-7377-4601-bb93-5bca16a28bfd` SUCCESS at 05:04:58 UTC matches main. Initial inspection found no open PRs. Read-only backup check returned zero backups and schedules. Physical owner acceptance is not established.

The current Sheets review already has a signed, explicit single-new-case preview/confirm and transactional duplicate guard; do not rebuild it. New read-only slice shows casework candidates in both HQ and commitment rows (individual reference overlap vs name-only distinct-account review). Casework does not prove original creditor or liability; no new balance, exact match, or import inferred. Close a duplicate-transfer gap where a short reference was hidden in a concatenated multi-reference casework row: any individual overlap now withholds new-case transfer. Synthetic tests cover casework-only rows, short references, name-only overlaps, cross-claimant hints and incomplete native coverage. No production data read/write, messages, payments, credential or schedule changes. Hosted CI and deployment pending. Push provisioning, physical iPhone, actual reconciliation, maintenance, quote and independent backup gates remain open.


## 10 December — #584 exact release verified; maintenance occurrence contract

#584 main `861a39afeb30a8649082ec8cf312ca0078914942` passed [exact push CI 48492803759](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48492803759); Railway `f62f0a9f-8e8c-4241-8a2f-5dc7e492e442` SUCCESS at 07:06:37 UTC matches main. No open PRs at initial inspection. Railway reports zero managed backups and schedules.

Owner Maintenance > native visit ledger: existing read-only Square snapshot now explicitly distinguishes accepted scheduling from unestablished completion and payment. Pure occurrence review uses already verified Square location, booking ID, version and UTC-normalized occurrence, never calendar event ID alone or price/name. Synthetic three mirrors across two calendars remain one source booking with two segments; later occurrence, stale revision and foreign/unverified identity do not create a native match. Unrelated different-value invoice stays separate. The existing live calendar reader remains primary-only; no verified cross-calendar origin metadata feed is connected, so the mirror review is synthetic-only and is not used to remove availability conflicts. No native visit creation/link, provider write, payment, credentials, schedules or cutover. Hosted checks and release pending; physical iPhone, notification configuration, actual reconciliation, quote calibration and independent backup gates remain open.


## 10 December — #585 exact release and next scoped timing contract

#585 exact head `262fcda2adb6c2434d16404aed101e697599c58e` passed [CI 48502127576](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48502127576). Main `05cabc61a09dc9657f7ca3d507585712e9426af9` deployed to Railway `9e578a7f-cac6-453d-bb1d-f0449ef2a356` SUCCESS at 09:02:50 UTC and [exact push CI 48510459731](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48510459731) passed. Read-only Railway backup inspection still returns zero backups and schedules. No authenticated production or physical phone acceptance established.

Next reversible slice validates explicit native location_id and retained location aliases against the configured location before review. Pure timing contract separates 70 service minutes from explicitly supplied 30 seller transition minutes; 09:30 start gives 11:10 diary end only with known gap evidence. Missing transition remains unknown, explicit zero is distinct, a 10:40 mirror cannot supply transition, and later occurrence is separate. Native timing is not yet persisted or surfaced; no availability changes, booking creation, receipt linkage, production data or provider writes. Complete-scoped refresh presence/last-seen retention and partial-failure regression remain the next follow-up, along with previously approved owner workflows and independent backup/phone gates. Hosted CI and release for this slice pending.


## 10 December — #586 exact release; scoped booking presence observations

Main `d5b56adb0dec93d4d444886f9d7b50d2cf9be6ba` passed [exact push CI 48521459679](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48521459679); Railway deployment `04c98ffb-0e9a-46fd-885c-2046cbc5c680` SUCCESS at 10:06:30 UTC matches main. No open PRs at initial check. Backup inspection returned zero managed backups and schedules. Native timing remains a synthetic contract, not a live diary calculation.

Next slice stores separate last-seen and missing observations scoped to location, booking ID, version and occurrence, only after all pages are retrieved with explicit lists and in-window evidence. Retained upcoming ACCEPTED records absent within the covered window are flagged for owner review, not cancelled; original status and availability are untouched. Missing or partial pages, repeated cursors and out-of-window responses cannot establish absence; failed fetches leave prior evidence intact. Exact reappearance clears the observation; stale revisions cannot. Older snapshots without observation history explicitly show unknown last seen. Owner native maintenance view only, no customer exposure, real booking edits, payment or revenue inference. Synthetic regression covers pagination, absence, failure, scope and reappearance. Hosted checks/release and real owner/phone acceptance pending. Existing notification, quote, creditor and independent recovery gates remain.


## 10 December — #587 exact release; Today scoped refresh

Main `fd4dd35a93b69bababadf29cc802e1d8b09fa9db` passed [exact push CI 48541486040](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48541486040); Railway deployment `67dd5d90-a4d7-4404-ba8a-13de57d0d9f9` SUCCESS at 12:03:01 UTC matches main. No open PRs at initial inspection. Actual Square parity and phone acceptance remain unverified.

Owner Today refresh uses its existing private no-store GET, not the separate build-version reload action. Quick add remains outside replaced content; edited/focused task rows block replacement, expanded groups retained. Explicit button in Safari, dedicated touch surface in standalone mode only; threshold, eased progress, single in-flight request, Checked for unchanged, Updated only after complete changed fragment, failure for redirect/locked/offline/incomplete or changed session. No document reload, writes, sounds or haptic promises. Synthetic route and JS behavior tests added; physical iPhone safe-area, native gesture interaction and tactile feel remain unverified. Hosted CI/release pending. Notification credential provisioning, actual opt-in and receipt/tap, optional tick/sound/seasonal preferences, native maintenance linkage, creditor/quote and recovery gates remain open. No duplicate schedule or production records changed.


## 10 December — #588 exact release; 14-day cash evidence contract

Main `23b2fdaf9970054a319fde134881eadcba161713` passed [exact push CI 48562975433](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48562975433). Railway deployment `2b768322-4ff6-4c95-b93b-6a7bc0d3c376` SUCCESS at 14:02:27 UTC matches main; no open PRs at initial inspection. Read-only backup inspection returns zero managed backups and schedules. Today refresh is deployed, physical iPhone not accepted.

Owner finance priority: existing retained statement review proves arithmetic, not provider authentication; workbook read timestamps and owner balance snapshots do not establish current cleared bank cash. First independent reversible slice is a pure integer-pence 14-day scenario contract with exact account/GBP/business scope and offset-aware cutoff, deduped canonical obligation and cleared debit IDs, matched debit already included in opening balance reducing only outstanding commitment, disputed/uncertain context excluded, London date bounds and first checked-only shortfall. Same-day independently verified opening required for current scenario; stale snapshot preserved as historical evidence, missing/ambiguous values withheld. No persistence or owner route yet. Synthetic tests only. Next integrate authenticated cleared balance coverage and explicit verified commitment/settlement identities from canonical sources; do not treat manually entered bill allocation references, statement arithmetic or workbook refresh as provider proof. Multi-account scope, earmarked deposits, split settlement, expected receipts context, stock purchase vs consumption, real parity and UI remain open. No changes to existing finance values, records, Sheets, payments or providers. Paint stock, push delivery, core quote/job, creditor, maintenance, optional effects and independent backup gates retained.

### 10 December — 14-day cash evidence owner view
#589 exact main `44bf1823aca3955ddd36590160bbdb6a95fe198a` passed [exact push CI 48586931184](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48586931184); Railway deployment `f28895db-b3db-4eef-90a8-691c62688085` SUCCESS at 15:59:25 UTC on that commit. No open PR at initial inspection. #576 production and exact CI were already recorded above; the later Today consent, handoff and manual configuration readiness slices are separate from actual receipt.
Next reversible slice: existing owner Money visual links to a separate evidence card in Finance command. No bank adapter or new ledger: production view deliberately supplies no independent opening evidence and displays unavailable, not zero. Actual template tests cover incomplete £500 opening / £100 checked obligation with source/time and due reference, withholding £400 and any shortfall claim; complete fixture only shows labelled no-new-income scenario, not spendable cash. London window today plus 13 dates, historical snapshots separately labelled, exact integer-pence display, no pending receipt or owner estimate promotion. Owner-only route and no-store synthetic regression; hosted checks and deployment pending. Bank adapter, real verified commitment/settlement identities, earmarks, multi-account and coverage evidence and real parity are still outstanding. Existing planning views retained. No production record, payment, provider, credential, schedule or workbook changes; existing paint stock, push, creditor, maintenance, quote and independent backup gates retained.


### 10 December — #590 exact release; workshop shopping intentions
#590 exact main `3e46f3674efef77ed32dbb74392cfb24d449d193` passed [push CI 48610988181](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48610988181); Railway `c289b5dc-05ba-4add-adb2-d7f74cb06c27` SUCCESS at 18:00:51 UTC. No open PR found at start. Bank-authenticated opening cash and complete matched commitment/settlement coverage remain unverified; no bank adapter, real cash scenario or owner acceptance claimed. Railway backup and schedule lists remain empty; no changes made.
Independent approved stock slice: owner-only Workshop material stock > Shopping list, linked solely to existing stock IDs, with manual Low/Out, unreviewed/needed for booked work/can wait priority, optional exact pack size in saved unit and count, shopping tick/undo, remove and browser print layout. Repeated Low/Out cannot create duplicate lines or silently overwrite an active plan; revision guard, archived and unknown-quantity protections. First slice supports one editable pack choice per material (separate existing stock identities stay separate); simultaneous variants for one material, supplier SKU and Octoral group mapping, verified ex-VAT prices/rates/effective dates, checkout totals and explicit purchase reconciliation remain outstanding. Shopping tick never posts cost, inventory movement or purchase. Synthetic unit/template/auth tests added; exact CI and deployment pending. No real materials, supplier contacts/orders, finance writes, bookings, credentials or workbook changes. Continue approved finance evidence, phone opt-in/delivery, creditor, quote/job, maintenance, backup and UI priorities; no duplicate schedule.

### 10 December — #591 exact release; searchable stock flag view
#591 main `14e5d8c38ab85eebb7d2522ea8178b5c051abcdd` exact push [CI 48627009646](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48627009646) completed successfully; Railway deployment `0dd18a8d-13e1-4b29-b9e5-25e9192c23fd` SUCCESS (updated 19:21:07 UTC). No open PR at initial check. Grouped shopping checklist is released, owner/physical iPhone acceptance pending. Next slice separates Flag stock from grouped list, searches saved labels (including codes already in labels), excludes archived, preserves query and focuses confirmed saved row, no match creates nothing. Existing revision/idempotency gates and pack choice preserved. Copy/print explicitly unordered and missing pack values retained. Tests use fictional 86-label catalogue and isolated POST/redirect fixtures. No separate SKU mapping, supplier price, VAT, delivery, purchase or bank change. Hosted CI and physical device acceptance separate; all existing priorities retained.


### 10 December 2026 — workshop receipt combined acceptance

- #600 exact main `f45a373272607bffcd8f1af6cc2d7b460a28af78`, Railway `95731abe-496e-4630-82d4-9a908cb332f6` SUCCESS. Private quote receipt handoff is a single editable estimate only.
- #601 exact PR CI 48646794713 passed; merged main `eaeb49c7d1b4c173de1d4d19f46aab5b521ab55c`, Railway `aa814493-65f7-49d1-a18e-dfd34b5e0a59` SUCCESS at 21:58:39 UTC, exact push CI 48657251345 passed. Synthetic combined receipt preview and actual job usage regression only; no new production workflow or physical iPhone acceptance.
- Proposed catalogue-only Add material in this branch: one canonical material label, service group, optional pack quantity; unknown physical stock until explicit unreversed count. Receipt and actual usage remain separate. Do not treat the new branch as released before exact CI, review of other quantity consumers, and Railway verification. No financial or historical migration, or backup cutover.

- 10 December 23:02 review: #601 exact main push 48657251345 green and Railway SUCCESS rechecked; #602 original head e147333e7d924d08fe11fb470d573910e6239261 passed HQ tests 48657790380. Extended draft with an optional local usual-pack suggestion on blank shopping forms only, no inferred count or submission. The complete plan save requires both size and count (or both blank), and each pack size/count must be whole. Synthetic 500 ml versus 1 L override and DOM-stub click tests added. New exact-head CI and remaining quantity consumer review/physical iPhone checks pending; no stock, price, order or cash writes from suggestion. No new deployment claimed.


### 11 December — #602 release and multi-receipt estimate contract

#602 main `250ea94bb9dfe26e7066137066107ad1dce02859` reverified: [exact push CI 48703253515](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48703253515) success; Railway `744e5057-1c64-4d38-88e0-44053f80fd41` SUCCESS at 03:06:36 UTC, exact main. Earlier #601 test-only deployment superseded. Catalogue-only Add material and explicit usual pack selection released; physical iPhone and authenticated owner acceptance still outstanding. No new claim of physical stock or cash.
Next independent draft: bounded multi-receipt calculation on existing workshop receipt evidence, one explicit material/receipt/quantity per line, rejects repeated or mismatched, reversed, missing-cost, zero-use and invalid quantities, no partial result; exact fractional pence aggregated and rounded once. Synthetic regression uses £7.50 + £4.00 + two half-penny lines = £11.51 rather than £11.52; read-only SQL and unchanged stock rows checked in test. No route, UI or persistence, no existing materials field overwrite, no price/stock/cash changes. A later owner-reviewed line picker and explicit application to empty editable field, manual Octoral total separation and rounding explanation are still required. Hosted CI/review pending. Existing photo draft #596 left independent; no duplicate schedule, no paid calls or production writes.


### 11 December — #603 exact release and private picker draft

#603 main `744e311d28b08e392060b1ce14457dced798f38c`, [exact push CI 48717238036](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48717238036) passed, Railway `7e875889-efe8-4d81-a02a-bf5ef7384347` SUCCESS 04:59:14 UTC. Calculation-only, no owner surface in that release. #602 remains shipped. New branch: owner-only read-only picker (latest 200 eligible receipts; up to twelve explicit lines), exact total, revalidated batch handoff into existing empty-field-only Quick Quote control. Manual paint remains separate; no automatic combination or overwrite. Synthetic HTTP tests written; hosted CI, review, full mobile and physical iPhone acceptance pending. No real data, stock/cash/job write, order, provider call or schedule change.


### 11 December — #604 exact release and reviewed manual mix draft

#604 main `028e4306542939266626f1a285a93d96e6997538`, Railway `65dfc676-cee2-40eb-b844-d3f6f39c9ba0` SUCCESS and [exact push CI 48741048931](https://github.com/tommyday5/TOMMY-TINTS-HQ/actions/runs/48741048931) green, rechecked. Cost Library → Workshop material stock → Review multiple receipt estimates. Owner-only receipt subtotal into blank editable Materials on explicit tap, no stock or cash mutation. Authenticated production and physical iPhone acceptance still outstanding. This branch adds optional manual paint mix and explicit per-receipt overlap (additional/included/unreviewed); uncertain overlap withholds combination; revalidation at Quick Quote, no toner prices. Synthetic £18 + £7.50, excluded thinner, unresolved overlap, malformed requests and reversed receipt coverage. Draft pending hosted checks and full review; no deployment claim.


11 December — #605 exact prior head fc7b9c15349b4cf7fd41eafd1085ba69e8c20cf9 CI 48751300605 green; still draft. Add explicit reconciliation of the current separate Consumables field before copying combined mix/receipt Materials. No silent default clearance; explicit entire overlap sets this editable quote only to zero, distinct costs kept, partial overlap requires manual remainder. New composed browser-behaviour regression asserts real calculator request payload, kit replacement and ordinary edits/zero. Paint-only without eligible receipts points to manual Quick Quote. New exact CI and review still required; no production or physical phone acceptance claim.


- 12 December: #613 exact head `7ad50bdad5338d51068c4443a15149923305a747`, CI 49000898773 green. Local exact-blob review reproduced two synthetic manual test handoffs on one London date when the first request reserved on the previous date and crossed midnight before handoff. Detached correction on the existing PR head rejects elapsed London dates before reservation and immediately before handoff; explicit expired result, no automatic retry. Three isolated SQLite tests passed (before reservation, between reservation/handoff, summer London midnight); dependency interfaces and transport mocked, no real push or provider. No new hosted CI, branch push or release. Full authenticated tests and exact revised-head CI, configuration approval and physical iPhone receipt remain required. Production main 95cee5f66dfc53f5e0cfe1da67000fb037d57e74, exact push 48983279241 and Railway 096be778-67d9-4f14-97e4-204d71ffc1c3 SUCCESS rechecked. Existing photo and calendar candidates remain separate; no duplicate Tuesday lookup.

- 14 December: detached owner-only Case Assistant follow-through slice from #618. Reuses existing recorded scope/status/evidence, reported external date and separate internal check-back; no inferred active hold, court stay, guarantee or missed deadline. Eight isolated Jinja rendering tests passed on synthetic inputs, including escaped untrusted text and scope separation. Existing authenticated integration test extended, not run here. No new legal claims, mailbox access, status writes, sends, provider or billing changes. Exact hosted CI and authenticated owner/staff/public isolation checks still required; no deployment. Separate from Bookings and director-duties/approval workflow.

- 14 December — Case Inbox detached access gate follow-through: seven isolated checks on the existing owner auth predicate with synthetic SQLite session rows (signed out, non-owner email, expired, unknown, malformed, valid owner, missing configuration). Added full Flask test for signed-out/non-owner/expired/unknown GET and POST denial before case or mailbox lookup, owner positive render and no-store, and public /book absence of the private panel. Framework test not executed in this environment; non-owner email fixture is not physical staff sign-in. No production release, mailbox access, provider, cost or schedule change.

- 14 Dec detached Case Inbox follow-through: narrow the existing creditor draft clause/page field to document locators, not free-text assertions. Fourteen isolated regex boundary controls passed; full application regression and primary-source verification remain separate gates. No automatic legal advice, mailbox access or external action. Exact hosted CI and release pending.

- 14 Dec detached Case Inbox: prevent a stale creditor review from producing a fresh draft after the selected case or evidence changes. Bind disposable form context to exact saved case snapshot, retained evidence history and count; reject missing/changed context, with new explicit review required. Twelve isolated helper controls passed on synthetic data; added full Flask missing/stale/fresh case regression, not executed here. This is freshness only, not immutable approval, recipient verification or permission to send. No branch push, CI, deployment, live case data, additional mailbox access or spending.

- 14 Dec detached Case Inbox: saved creditor reference was copied into the draft verbatim, including sentence-like admissions. Reuse existing ordinary-reference allowlist for creditor drafts only; ambiguous reference formats require manual preparation, without changing saved data or invoice drafts. Isolated reference/rendering controls: four ordinary references and eight negative cases passed. Full application test added but not run here. No live data, sending, CI, release or spend.

- 14 Dec detached Case Inbox continuation: creditor difference drafts now require distinct, non-placeholder source labels per entered amount. Reconciliation preview remains unchanged; no silent deduplication, and intentionally distinct same-price source lines remain additive. Ten isolated extracted arithmetic checks passed; full route/hosted CI and legal-source/attachment gates remain open. No release or external actions.

- 15 December — Case Assistant test readiness: compared f83c1355 to exact #618 main; seven commits ahead, none behind, six scoped files only. Corrected two malformed bytes literals in detached c4413459 that prevented route test collection. Added a same-reference changed-demand full route regression: stale review with new amount rejected; fresh review with old amount rejected; fresh matching amount yields an unsent request and does not change case history. New route test not executed: full checkout and Flask unavailable in this environment. Eight previously passing exact-blob Jinja tests reconfirmed, not a full app or authorization test. No hosted CI, branch update, deployment, live data or external action.

- 15 December — chaser acceptance, detached only: an isolated SQLite probe of the existing evidence append/snapshot and review-context functions retained the original reported sent complaint and acknowledgement requesting evidence when a newer generic no-reply chaser was recorded. One case, three unchanged notes, replay idempotent, recorded disputed status unchanged, stale draft context rejected. Added the corresponding full route regression (not executed here). Existing event types are owner-reported correspondence, not independently verified send/engagement or structured outstanding evidence-request state; those gates remain open. No legal conclusion, hold, final response, live data, provider access, branch push or release.

- 15 December: reconciled detached Case Assistant candidate `674a0519c41c99bf9e9ba3dddfd840b160580145` to #620 production `b97783a695275313283d4eb60c1b57d04cfeee95` (exact push CI 49538298519 green, Railway 26f1136a-3f1a-4a03-86e9-439476892d28 SUCCESS). #620 changes five separate workshop files; no overlap with candidate. Preserved all five code/template/test blobs exactly. Local full checkout and Flask dependency unavailable; full application permission, changed-demand and engagement/approval regressions not executed. No hosted run, ref update, deployment, live records, mailbox access or sends. Signed-in paint acceptance not available; no inference about live label coverage.

- 15 December: Case Assistant candidate follow-through, exact #620 remains production; isolated SQLite reproduction with 8 newer synthetic chasers showed that the recent eight-note view hides an earlier complaint and acknowledgement/evidence request although all 10 entries remain recorded. Add explicit bounded-preview count/warning, including corrected entries, and extend the existing synthetic chaser route regression; no inference of engagement, hold, final response or completed evidence request. Five isolated Jinja warning cases passed; full Flask test unexecuted (checkout DNS and dependencies unavailable). This is a visibility guard only, not structured verified engagement or attachment approval. No branch push, hosted CI, production data access, release, send, or spend.

- 15 December 18:04 review — #621 production main `75b536eba0a69795f1ef7b281c3f9050a365a84a`, Railway `cd15cc01-fb34-48b8-b077-1ae33b8b8b82` SUCCESS, exact push CI 49589944673 green. Reconciled Case Assistant parent `72f07ca2115444d1f3d594a4180e3b3aa1cd60fb` one ahead, six scoped files. Existing POST CSRF comparison reproduced a TypeError for a non-ASCII submitted token; detached narrow guard rejects malformed or missing tokens before case lookup. Eight isolated Python predicate checks passed; added authenticated route regression, not executed (checkout DNS and Flask unavailable). No approval, verified engagement, live mail, status writes, deployment, branch update, hosted CI or spend. Signed-in paint acceptance still pending. Bookings and push separate.

- 15 December 21:58 review: #621 exact main `75b536eba0a69795f1ef7b281c3f9050a365a84a` remains Railway `cd15cc01-fb34-48b8-b077-1ae33b8b8b82` SUCCESS and push CI 49589944673 green. Detached Case Assistant follow-through: bind selected message preview to the thread returned in metadata, require the same thread on explicit read and again in the full provider response. Reject missing, malformed or changed thread without displaying unrelated message content. Nine isolated Python controls passed using the copied proposed function and a mocked provider; added repository regression, full Flask suite remains unexecuted (checkout DNS and dependencies unavailable). This is correspondence identity consistency only, not verified sender, engagement, immutable approval or live ingestion. No real mail access, branch push, CI, deploy, live records or spend; other candidates separate.

- 15 December — detached Case Assistant text preview coverage: reproduced a five-part synthetic message whose fifth part (an outstanding evidence request) was silently omitted by the existing four-section cap while the character excerpt flag remained false. Preserve existing retrieval bounds and expose a separate incomplete-preview warning for traversal limits, malformed or unreadable plain text and unavailable nested parts. Keep HTML and attachments excluded and explicitly label all previews as partial. Nine isolated copied traversal controls passed; added exact application module regression, not run here (checkout DNS and Flask unavailable). No live mail, source verification, external action, branch push, CI, deployment or spending. Full owner/staff/guest, structured engagement and approval gates remain outstanding. #621 remains exact production.

- 16 December — detached Case Assistant reference matching: the previous ASCII-looking boundary with Unicode case-insensitive matching accepted synthetic `éCASE-1234`, `CASE-1234é` and `CAſE-1234` as the exact ordinary reference. Use Unicode word boundaries and ASCII-only case-insensitive matching within the reference; preserve punctuation and suffix exclusions. Twelve isolated Python regex checks passed; new mocked-provider application regression added, not executed here (checkout DNS and Flask unavailable). This does not verify sender identity or creditor engagement. #621 remains exact production, no hosted CI, ref update, live mailbox, external action, deploy or spend. Full application, immutable approval, structured evidence state and signed-in paint checks remain open.

- 16 December — detached Case Assistant exact subject boundary follow-through: four synthetic matches with combining marks or invisible format controls adjacent to the reference were falsely accepted by b1613beb. Reject these boundary characters without normalising or stripping the original subject; allow a separate genuinely delimited occurrence. Sixteen isolated Python controls passed using the proposed helper; mocked-provider module regression added but not executed. Main 75b536eba0a69795f1ef7b281c3f9050a365a84a and Railway cd15cc01-fb34-48b8-b077-1ae33b8b8b82 SUCCESS, exact push CI 49589944673 rechecked. Full Flask/checkout still unavailable; no hosted CI, branch update, deployment, live mail, stock or other production data access, or spending. Structured engagement and immutable approval gates remain open.


### 16 Dec — detached Case Assistant source-locator ambiguity
Three synthetic duplicate locators (zero-width format control, fullwidth digit, canonically equivalent accent) bypassed the previous casefold/space comparison. Conservative NFKC comparison and rejection of control/format/surrogate characters are draft-only; original labels and sums are retained, no deduplication or source verification implied. Ten isolated copied-guard checks passed, including distinct actual source lines and the missing-source sentinel. Added application regression remains unexecuted: checkout DNS and Flask dependencies unavailable. No ref update, CI, release or live records. Full integration, evidence-linked engagement and immutable approval still required.

### 16 December — detached Case Assistant checked-itemisation server gate
Existing candidate 766fa6b8 reconciled to unchanged production #621. Add one disposable session-bound digest over case/evidence context, exact validated demand text and original itemisation text (including sources), issued only after explicit successful calculation and consumed on next valid route visit. Rejected draft requests do not render submitted amounts as checked. Creditor reply uses the actual visible amount inputs via native form association, not stale hidden copies; invoice reply stays separate. Ten isolated Python helper/consumption controls passed on copied proposed helpers; expanded changed-demand and direct-submission route regression not executed. Full checkout DNS and Flask unavailable, prior mobile prototype unavailable: live edit/clear/revert and old reply text invalidation still need the existing client prototype and full owner/staff/guest/Bookings checks. No strong approval/replay claim, no branch ref update, hosted CI, deploy, live records, contact or spending.

### 16 December — detached Case Assistant immediate client invalidation
Extend existing 74975d1f server candidate, not main. Prior local prototype still inaccessible; adapted the existing visible creditor form with a small scoped script instead of reconstructing a parallel workflow. Any changed amount or source-text input clears inclusion and source confirmation, hides the stale snapshot and clears/hides any previously generated reply; reverting does not restore it. A synthetic persisted pageshow event invalidates state; a direct form submit after a silent edit is blocked unless it is an explicit calculation. Nine Chromium controls passed at 390px using simplified HTML with the same form associations, including clear, revert, source-only, unchanged control and noncreditor control. Full route/template, physical iPhone, genuine back-forward cache and owner/staff/guest/Bookings regressions still unexecuted; Flask and checkout DNS unavailable. Server exact checked-itemisation gate retained. No branch ref update, hosted CI, deploy, live case or external actions. #621 exact production Railway cd15cc01-fb34-48b8-b077-1ae33b8b8b82 SUCCESS, CI 49589944673 rechecked. Finance, paint, push, rework remain separate.

### 16 December — detached Case Assistant durable calculation receipt
Replace the replayable checked digest in the signed session cookie with a random per-calculation token; reuse the existing owner-security SQLite store and session identity, store only the token hash, exact context digest and bounded expiry. Consume atomically on each valid route visit; fail closed on missing, expired, revoked, replaced or replayed receipts. Ten isolated tests passed using the exact existing auth store blob and new helper on temporary SQLite, including simultaneous consumption. New route integration and old-token regression not executed: checkout DNS and Flask unavailable. This is a proposed ten-minute maximum receipt lifetime, capped by session expiry, not legal approval or a general auth change. Main #621, exact push 49589944673, Railway cd15cc01-fb34-48b8-b077-1ae33b8b8b82 SUCCESS. No branch ref update, hosted CI, live data, sends, deploy or spend. Full app/permissions, authenticated paint and other gates remain outstanding.


### 16 December — reconcile Case Assistant response freshness against #624
Production advanced independently to #624 (main eadc696953074589d9cca1d4525b10fc27290551, Railway c9e86e6b-a701-4b94-ba55-0c0387547214 SUCCESS, exact push CI 49889373946 green). #622 dashboard shopping shortcut, #623 PDF controls and #624 direct supplier-paint catalogue shopping are retained unchanged; physical iPhone and signed-in paint acceptance remain separate. Candidate d64972061b733a6705b754c5ed09144beaee4d3c was ten commits ahead and three behind, with no overlapping changed files. Preserve existing durable calculation receipt, server checks and no-send boundaries. Native form responses now require a matching one-use, opaque tab-local submission nonce before creditor calculation or reply outputs are revealed; associated input edits and history restoration invalidate display, inclusion and reply text, including source-only changes. No case values stored in browser storage. Ten isolated Chromium 390px fixture assertions passed with simulated storage/submission/response and persisted pageshow events. This is not a native-network or genuine BFCache test: local browser HTTP navigation was blocked by administrator policy. Checkout DNS and Flask/Werkzeug unavailable; exact app route, concurrent server receipt ordering, permissions, physical Safari/PWA and hosted CI still unverified. Server receipts may fail closed and require a new calculation if a late request replaces the current receipt; do not represent this as fully race-tested. No branch push, paid CI, release, stock/customer/finance mutation, messages or payments.

### 30 December 21:58 UK — Price Room native route acceptance (unexecuted)
Follow exact planning-floor candidate 1d57f89f6e8fa08299d25e70de3eb9fd9d84e370. Extend its existing test file with an authenticated Flask route fixture using a real synthetic saved £100 labour entry, £100 expected materials and £20 expected other costs. Assert rejection at £121 with inputs retained/no planning output; accept £220 and the upward-rounded £220.01; separately verify the protected slider and unchanged native price/revision/time/cost evidence. No mocks of costing, route or browser; this new route regression is NOT executed here because complete checkout and Flask remain unavailable. Run full PriceRoom suite and owner browser on the exact candidate before any release. No live data, hosted reruns, refs moved, provider calls, deploy or spend. Main c9e9e982 exact push 52469937218 green; #649 green continuity blocked, #650 red startup gate, Railway aaa8e403 online 1/1, no managed backups or schedules. Preserve other lanes.
