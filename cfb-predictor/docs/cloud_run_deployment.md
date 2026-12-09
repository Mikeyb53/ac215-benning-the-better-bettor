# Deploying to Cloud Run

The app runs serverless on Cloud Run: four services that scale to zero, so the VM can stay off.
`docker compose` remains the way to run it locally.

## Gamehut unavailable quote notice: 2026-12-01

Frontend revision `bettor-web-00070-qof` receives 100% of traffic; rollback is
`bettor-web-00068-tud`. No backend services were redeployed. Cloud Build
`ab5f4f11-9d25-4cd0-8772-60cb1c8db9aa` produced image digest
`sha256:a98b19eee5e3420d4d66efce64c7637abcc251ccc9e9e7e7fa72a44c141b7e93`.
Gamehut uses saved quotes without a notice on 404, 503 or an empty quote list;
other errors remain visible. All 151 frontend tests, lint and build passed.
Staged and production routes and status returned 200; their JavaScript matched
the local build. Signed-in production views were not verified end-to-end.
Cloud Build reported 16 npm vulnerabilities (11 moderate, 2 high, 3 critical),
with production impact unassessed.

## Gamehut spread-cover agreement: 2026-12-01

Frontend revision `bettor-web-00068-tud` receives 100% of traffic; rollback is
`bettor-web-00066-keq`. No backend services were redeployed. Cloud Build
`a3a5f4b2-c860-46ea-a2bc-78ba68cb2f79` produced image digest
`sha256:0c1c394eb04df1dfeb7eb579f2c6f7dcc35d5b02ea3e7536a431c817d2d232d5`.
Reima's spread node uses the final covering side for the selected line, with no
result agreement on pushes or missing lines. All 148 frontend tests, lint and
build passed. Staged and live routes and status returned 200, and JavaScript
matched the local build. Signed-in production views were not verified end-to-end.
Cloud Build reported 16 npm vulnerabilities (11 moderate, 2 high, 3 critical),
with production impact unassessed.

## Pavlos participant rename: 2026-12-01

Frontend revision `bettor-web-00066-keq` receives 100% of traffic; rollback is
`bettor-web-00064-yow`. No backend services were redeployed. Cloud Build
`d5613ccc-9c63-4df7-ab66-65fc12e28d19` produced image digest
`sha256:ebba9685b7efb6119a4dc2892f3124606d3cea6d60343674a578938c115189c4`.
All 144 frontend tests, lint and build passed. Staged and live routes and status
returned 200, and JavaScript matched the local build. Signed-in production views
were not verified end-to-end. Cloud Build reported 16 npm vulnerabilities (11
moderate, 2 high, 3 critical), production impact unassessed.

## Comparison participant names and card notes: 2026-12-01

Frontend revision `bettor-web-00064-yow` receives 100% of traffic; rollback is
`bettor-web-00062-cim`. No backend services were redeployed. Cloud Build
`bb56733e-2c63-4e3a-bb51-bc5141339923` produced image digest
`sha256:36d0cb34421a8ccd17ea057cb797e4222f257312c7394e87dca76b1231c9596a`.

Comparison views use Mike, Liwei, Delzy and Reima, with their meanings in page
notes. Requested warnings were moved outside game cards. All 144 frontend tests,
lint and build passed; staged and production JavaScript matched the local build,
and frontend routes and status returned 200. Signed-in production views were not
verified end-to-end. Cloud Build reported 16 npm vulnerabilities (11 moderate,
2 high, 3 critical), with production impact unassessed, and a bundle-size warning.

## Gameplan comparison snapshots and Gamehut MI: 2026-12-01

Backend `market-intel-00031-cut` and frontend `bettor-web-00062-cim` each
receive 100% of traffic. Roll back the frontend to `bettor-web-00060-dac`
before the backend to `market-intel-00029-ruw`; the new frontend requires the
new save contract. The orchestrator was not redeployed.

Cloud Builds `edcb4b89-d123-45dc-b22d-511cffaa1054` and
`2c927f20-38e1-47bb-be73-135c974e1b51` produced image digests
`sha256:b97c61b57d1cf32db74598819b09d0e136ab07090a4c3e335e459a3758b69fb7`
and `sha256:1c76e3135354bb623e96f439521dd2cce5c50283c68d17c85d5d322b585a9b7f`,
respectively. Runtime specifications matched the preceding revisions apart from
the images.

Gameplan saves available GI and MI comparison values separately from the
server-owned settlement forecast; Gamehut shows saved MI values and omits GI.
All 143 frontend tests, lint, build, 28 backend tests and two disposable
PostgreSQL integration tests passed. Staged and live JavaScript matched,
frontend routes and APIs returned 200, backend health and save schema passed,
and unauthenticated plan access returned 401/no-store. Signed-in production
save and results were not verified end-to-end. Frontend Cloud Build reported
16 npm vulnerabilities (11 moderate, 2 high, 3 critical), production impact
unassessed, and a bundle-size warning.

## Gamehut shortest-name fallback: 2026-12-01

Frontend revision `bettor-web-00060-dac` receives 100% of traffic; rollback is
`bettor-web-00058-nah`. No backend services were redeployed. Cloud Build
`c74a8427-5e48-4bbf-9006-b189b4eb4e71` produced image digest
`sha256:55db64ef2167e7ea2b19ca108f8a93129026d769ef3dcd09384e5cd365e5eb75`.
The runtime specification matched the previous revision apart from the image.

If a later name word eliminates all catalog matches, Gamehut uses the shortest
name from the preceding candidate list, breaking ties in catalog order. The 50
targeted frontend tests, lint and build passed. Staged and live JavaScript
matched, and frontend routes, status and the team-color catalog returned 200.
Signed-in production cards were not verified end-to-end. Cloud Build reported
16 npm vulnerabilities (11 moderate, 2 high, 3 critical), production impact
unassessed, and a bundle-size warning.

## Gamehut progressive team matching: 2026-12-01

Frontend revision `bettor-web-00058-nah` receives 100% of traffic; rollback is
`bettor-web-00056-zin`. No backend services were redeployed. Cloud Build
`921fdb5d-1985-44f2-8260-560ce4237ce3` produced image digest
`sha256:03044f5de171028f8d270396af785cbba73f4615ac4de4b00ac59163537e8b6c`.
The runtime specification matched the previous revision apart from the image.

Gamehut now narrows catalog matches one word at a time until one candidate
remains; missing and ambiguous matches stay neutral. The 48 targeted frontend
tests, lint and build passed. Staged and live JavaScript matched, and frontend
routes, status and the team-color catalog returned 200. Signed-in production
cards were not verified end-to-end. Cloud Build reported 16 npm vulnerabilities
(11 moderate, 2 high, 3 critical), production impact unassessed, and a
bundle-size warning.

## Gamehut team helmet colors: 2026-11-30

The ETL, orchestrator and frontend revisions `bettor-etl-00002-laf`,
`bettor-orchestrator-00009-zuj` and `bettor-web-00056-zin` each receive 100%
of traffic. Roll back in reverse dependency order: frontend to
`bettor-web-00054-vib`, orchestrator to `bettor-orchestrator-00007-til`, then
ETL to `bettor-etl-00001-ppg`. Market Intelligence was not redeployed.

Cloud Builds `60cb4544-93ee-4bf4-801b-c7f442291a51`,
`f7351e7a-6499-4d8a-a3d6-382c89806959` and
`952ed7de-c2b3-4975-88a2-fcdb0c842ea4` produced image digests
`sha256:f09d2891504b2cfafba02f17d60ee3b65904512a7c2340b5c01baed2ac6ee825`,
`sha256:3eac0c68a34d62334f160a63250dbcf2ad37e7f2f903fbfbc4bb3ccda49b9fa4` and
`sha256:1d338f7c95b24e14fb570abfe9c0a4456201dc0684c9abde735ce7d43487d889`,
respectively. Runtime specifications matched the prior revisions except for images.

Saved Gamehut teams use uniquely matched FBS primary and alternate colors.
All 136 frontend tests, lint, build and targeted service tests passed. The live
catalog returned 138 teams, staged and live JavaScript matched, routes and status
returned 200, and unauthenticated plan access returned 401/no-store. Signed-in
production cards were not verified end-to-end. Cloud Build reported 15 npm
vulnerabilities (11 moderate, 2 high, 2 critical), production impact unassessed,
and a bundle-size warning.

## Gameplan GI spread estimate: 2026-11-30

Frontend `bettor-web-00054-vib` receives 100% of traffic; rollback is
`bettor-web-00052-gos`. The backend remains `market-intel-00029-ruw`; the
orchestrator was not redeployed. Cloud Build
`d4539113-88e6-463a-b6e1-f0403283df7a` produced image digest
`sha256:442ad037a54544c479d1d608518e03f212c0d9cb0c71ad8c31edda40109d9599`.
Runtime configuration matched the previous revision apart from the image.

Gameplan now uses the Gametime GI spread calculation for the selected bookmaker
and displays its complement in the opponent's color. All 131 frontend tests,
lint, and build passed. Staged and live JavaScript matched, routes and status
returned 200, and unauthenticated plan access returned 401/no-store. Signed-in
production behavior was not verified end-to-end. Cloud Build reported 15 npm
vulnerabilities (11 moderate, 2 high, 2 critical), with production impact
unassessed, and a bundle-size warning.

## Gametime GI spread colors: 2026-11-30

Frontend `bettor-web-00052-gos` receives 100% of traffic; rollback is
`bettor-web-00050-nem`. The backend remains `market-intel-00029-ruw`; the
orchestrator was not redeployed. Cloud Build
`359a0fa8-b302-4ea9-92a9-0f33313c6d06` produced image digest
`sha256:08b0c63c21799f19d4089b4c54230331a0bfe153f714ce52649fd410aea95a49`.
Runtime configuration matched the previous revision apart from the image.

The approximate GI spread complement now uses the opponent's color in compact
and expanded Gametime cards; the footnote retains the push caveat. The 46
targeted frontend tests, lint, and build passed. Staged and live JavaScript
matched, routes and status returned 200, and unauthenticated plan access returned
401/no-store. Signed-in production behavior was not verified end-to-end.
Cloud Build reported 15 npm vulnerabilities (11 moderate, 2 high, 2 critical),
with production impact unassessed, and a bundle-size warning.

## Gametime selected-book GI spread: 2026-11-30

Frontend `bettor-web-00050-nem` receives 100% of traffic; rollback is
`bettor-web-00048-quh`. The backend remains `market-intel-00029-ruw`; the
orchestrator was not redeployed. Cloud Build
`fd3bd139-a969-46c4-846c-ecfeb70bb55c` produced image digest
`sha256:1102cf2b7329a60052b7aa422d47e1cc447515bc34f68b85db1ce8497f0d2eb7`.
The runtime specification matched the previous revision apart from the image.

Gametime recalculates GI's approximate spread probability for the selected
bookmaker's line, blending GI with the bookmaker's no-vig prices. Previously
pending footnote changes were also deployed. All 124 frontend tests, lint, and
build passed. Staged and live JavaScript matched, routes and status returned 200,
and unauthenticated plan access returned 401/no-store. Signed-in production
behavior was not verified end-to-end. Cloud Build reported 15 npm vulnerabilities
(11 moderate, 2 high, 2 critical), with production impact unassessed, and a
bundle-size warning.

## Gamehut inline plans and team search: 2026-11-30

Frontend `bettor-web-00048-quh` and backend `market-intel-00029-ruw` each receive
100% of traffic. Roll back the frontend to `bettor-web-00046-liv` before rolling
the backend back to `market-intel-00027-suy`, because the new frontend requires
the team-filter API. The orchestrator was not redeployed.

Cloud Builds `5c9d60eb-c5d2-46e8-9a27-d712b70a52d6` (frontend) and
`095dcdb5-dd0b-46df-be86-637f3358cf44` (backend) produced image digests
`sha256:7cdb32209e53e77c13d0a2b2681eb967ee68181b738a853def1c9770b9e05ad6`
and `sha256:678bd4067a05c1d9639a254edf0928db49f3617f98401d02cd9210105c08e143`,
respectively. Runtime specifications matched the previous revisions except for
their images.

Gamehut now lists compact results inside saved plans and searches owned plans
across pages by frozen team name. All 122 frontend tests, 27 targeted backend
tests, and the disposable PostgreSQL ownership/search test passed; lint and
build passed. Staged and live frontend assets matched the release build, backend
health and the new API contract were verified, and unauthenticated plan search
returned 401/no-store. Signed-in production search was not verified end-to-end.
Cloud Build reported 15 npm vulnerabilities (11 moderate, 2 high, 2 critical),
with production impact unassessed, and a bundle-size warning.

## Gamehut saved results: 2026-11-30

Frontend revision `bettor-web-00046-liv` receives 100% of traffic; rollback is
`bettor-web-00044-qog`. Cloud Build `0f8910e6-f4ac-4e4f-bbe3-f80084f5950d`
produced image digest `sha256:729cd62634909e4c5bd8ef6af0129abd63615ab35c81c17e1c8ac3842498e645`.
The runtime specification matched the previous revision except for the image.
Backend and orchestrator were not redeployed.

Saved games now use compact and expandable comparison cards, with a table of
frozen Moneyline and Spread results. All 120 frontend tests, lint, and build
passed. Staged and live HTML and JavaScript matched the tested build, the status
endpoint returned 200, and unauthenticated plans returned 401/no-store. Signed-in
production results were not verified end-to-end. Cloud Build reported 15 npm
vulnerabilities (11 moderate, 2 high, 2 critical), with production impact
unassessed, and a bundle-size warning.

## Gameplan weekly GI preview: 2026-11-30

Frontend revision `bettor-web-00044-qog` receives 100% of traffic. Cloud Build
`2170bbb0-5a10-4f5a-a3b8-b2c73b2e1751` produced image digest
`sha256:4defd10a08f2c0e2e6c816412ec13be2cdd58ecc3dda47148fc2d89d35bc5be3`.
The runtime specification matched `bettor-web-00042-rir` except for the image;
that revision is the rollback target. Backend and orchestrator were not redeployed.

Gameplan automatically loads all current GI-week preview pages, filters out games
without a unique GI match or usable GI picks, and retains each contest's source
preview ID for saving. The saved-plans navigation link was removed. All 117
frontend tests, lint, and build passed; staged and live assets matched the tested
build, routes and status returned 200, and unauthenticated plans returned
401/no-store. Signed-in production loading and saving were not verified end-to-end.
Cloud Build reported 15 npm vulnerabilities (11 moderate, 2 high, 2 critical),
with production impact unassessed, and a bundle-size warning.

## Gameplan preview control: 2026-11-30

Frontend revision `bettor-web-00042-rir` receives 100% of traffic; rollback is
`bettor-web-00040-piy`. Cloud Build `5e54559d-4917-4444-86f4-2031b1d74532`
produced image digest
`sha256:d98dd04dccb52fcb621f68d558127a6b0eadb9b39fd76324cd2ab197813332ba`.
The runtime specification matched the previous revision except for the image.
The Market selector was removed and the button renamed Preview; both markets
remain included. Automatic loading and GI-eligible filtering are not implemented.
Frontend focused tests, lint, and build passed; staged and live assets matched
the tested build, routes and status returned 200, and unauthenticated plans
returned 401/no-store. Signed-in production behavior was not tested end-to-end.
Cloud Build reported 15 npm vulnerabilities (11 moderate, 2 high, 2 critical),
with production impact unassessed. Backend and orchestrator were not redeployed.

## Gametime TRUEUP and animated comparisons: 2026-11-30

Frontend revision `bettor-web-00040-piy` receives 100% of traffic. Cloud Build
`028b06a9-a182-4dc2-9e2c-675190475597` built the prior release snapshot with
the tested frontend changes overlaid. Image digest:
`sha256:e63c9af277125cd16ca6c8ed6027eb65c8281ae409e8b3e0d9c8fdb3c8d9b3a9`.
The runtime specification matched `bettor-web-00038-xij` except for the image;
that revision is the rollback target. Backend and orchestrator were not redeployed.

TRUEUP groups games with missing GI matches or picks; compact charts show
per-node probability bars and agreement edges animate in compact and expanded
views, with a toggle and reduced-motion support. All 114 frontend tests, lint,
and build passed. A local fixture was visually checked including a narrow
viewport and reduced-motion setting. Staged and live assets matched the tested
build, routes and API status returned 200, and unauthenticated plans returned
401/no-store. Signed-in production behavior was not verified end-to-end.
Cloud Build again reported 15 npm vulnerabilities (11 moderate, 2 high,
2 critical), with production impact unassessed, and a bundle-size warning.

## Gametime date grouping and Gameplan charts: 2026-11-30

Frontend revision `bettor-web-00038-xij` receives 100% of traffic. It was built
by Cloud Build `733d8b2c-56af-49c7-a7c5-022850f0d540` from the previous release
snapshot with the tested frontend changes overlaid. Image digest:
`sha256:d690f9b49f8e9b61a8470050f35f1dfc3da556842b48bb30785b3be2a7fe1fc2`.
The runtime configuration matched `bettor-web-00036-but` except for the image;
that revision is the frontend rollback target. Backend and orchestrator were not
redeployed.

Gametime groups games by local kickoff date and orders undecided games within
each day. Gameplan displays grouped Moneyline and Spread probability charts,
hides unavailable bars, and moves incomplete games to the bottom of their day.
All 112 frontend tests passed; lint and build passed, and the date tests also
passed in a different timezone. Staged and live assets matched the tested build;
routes and status returned 200, and unauthenticated plans returned 401/no-store.
Signed-in production behavior was not verified end-to-end. Cloud Build again
reported 15 npm vulnerabilities (11 moderate, 2 high, 2 critical), with
production impact unassessed, and a bundle-size warning.

## Gameplan manual paper wagers release: 2026-11-30

| Service | Revision (100% traffic) | Previous revision | Image digest |
|---|---|---|---|
| Market Intelligence | `market-intel-00027-suy` | `market-intel-00025-ziv` | `sha256:2852433a3e68e97fef00a5f5396fffad3931636a630e892b48e927fe47e27974` |
| Web | `bettor-web-00036-but` | `bettor-web-00034-vur` | `sha256:75b20c625c2773f0355cab0a41671a906faac133dd1b30045e0d84c0571f6758` |

Cloud Builds `aa9844f9-a595-4434-bf22-6d8d7d246fc3` (backend) and
`6d9b9b87-7618-4948-9d63-42ef7276cbc7` (web) used the previous deployed
sources overlaid with the tested changes. The new backend was staged and
promoted before the web. Both staged runtime specs matched their predecessors
except for image; no database migration or orchestrator change was deployed.

Gameplan now saves contest-named paper plans with selected sides and frozen
prices, supports bookmaker switching and per-team selection, and places
explanations in page notes. Manual wager settlement remains separate from the
MI model result. Frontend rollback can use `bettor-web-00034-vur` while keeping
the new backend. **Do not roll back the backend without addressing plans saved
with explicit wager sides**: the prior backend cannot correctly settle those
new fields.

All 109 frontend tests, lint and build, 25 backend tests, and two disposable
PostgreSQL save/settlement integration tests passed. Staged and live web assets
matched the local build; routes and API status returned 200, subscriber plans
returned 401/no-store without authentication, and IAM-authenticated staged and
live backend health and save-schema checks passed. Signed-in production
preview/save/settlement was not verified end-to-end. The web build reported
15 npm dependency vulnerabilities (11 moderate, 2 high, 2 critical), whose
production impact was not assessed, and a bundle-size warning.

## Gametime compact cards release: 2026-11-30

Web revision `bettor-web-00034-vur` receives 100% of traffic; rollback target
is `bettor-web-00032-hif`. Image digest:
`sha256:47abe329acbf9631fdee690880a122b1166ddfd277ce2709eae404d58c24977d`
(Cloud Build `4913a04c-5858-4b91-8588-29a5d5060fb5`). This frontend-only
release initially collapses all Gametime cards and displays compact GI, MI and
BM agreement diagrams for Moneyline and Spread. No backend or database changes
were deployed.

All 107 frontend tests, lint and build passed. The staged revision's runtime
spec matched its predecessor except for the image. Staged and live assets
matched the tested build, routes and API status returned 200, and the
unauthenticated subscriber plans endpoint returned 401 with `no-store`.
Signed-in production screens were not verified end-to-end. Cloud Build
reported 15 npm dependency vulnerabilities (11 moderate, 2 high, 2 critical);
production impact was not assessed.

## Gametime card actions release: 2026-11-30

Web revision `bettor-web-00032-hif` receives 100% of traffic; rollback target
is `bettor-web-00030-nep`. Image digest:
`sha256:4f25d292303ae167a9a8020902af0e1ad02cfe090e98582160e527085956d80b`
(Cloud Build `d87ac41f-21c5-43bb-9f4d-ae2afd4a383f`). This frontend-only
release moves shared game-card notes to the page footer and places icon-only
analysis, paper-plan and expand/collapse actions in each card header.
No backend or database changes were deployed.

All 106 frontend tests, lint and build passed. The staged revision's runtime
spec matched its predecessor except for the image. Staged and live assets
matched the tested build, routes and API status returned 200, and the
unauthenticated subscriber plans endpoint returned 401 with `no-store`.
Signed-in production screens were not verified end-to-end. Cloud Build
reported 15 npm dependency vulnerabilities (11 moderate, 2 high, 2 critical);
production impact was not assessed.

## Gametime card ordering release: 2026-11-30

Web revision `bettor-web-00030-nep` receives 100% of traffic; rollback target
is `bettor-web-00028-kud`. Image digest:
`sha256:3bd69c0ea5aaa824190fbf8425f8ddb802a847bee387f8b99bb43ef270f91858`
(Cloud Build `19ed79b3-d588-4b75-8470-e2a2bd366205`). This frontend-only
release orders games with two or more undecided nodes in either comparison
after other games and initially collapses them, with a card-level toggle.
No backend or database changes were deployed.

All 106 frontend tests, lint and build passed. The staged revision's runtime
spec matched its predecessor except for the image. Staged and live assets
matched the tested build, routes and API status returned 200, and the
unauthenticated subscriber plans endpoint returned 401 with `no-store`.
Signed-in production screens were not verified end-to-end. Cloud Build
reported 15 npm dependency vulnerabilities (11 moderate, 2 high, 2 critical);
production impact was not assessed.

## Gametime probability nodes release: 2026-11-30

Web revision `bettor-web-00028-kud` receives 100% of traffic; rollback target
is `bettor-web-00026-sap`. Image digest:
`sha256:41bc08743abfdde91668eb9ee7f65afa11b0ce3a8d6e23e189efa24b856e4544`
(Cloud Build `c88ba203-7471-4da8-9312-21a5fba65f32`). The previous deployed
frontend source was overlaid with the tested subscriber UI changes. The
revision was staged with no traffic and its runtime spec matched its
predecessor except for the image; no backend or database changes were deployed.

The release adds subscriber team searches, general footer disclaimers, and
full-width Gametime cards with responsive comparison panels and node probability
bars. GI spread's not-cover complement includes possible pushes; BM spread
probabilities are conditional on no push.
All 105 frontend tests, lint and build passed. Staged and live assets matched
the tested build; route, API status and subscriber 401/no-store checks passed.
Signed-in production screens were not verified end-to-end. Cloud Build
reported 15 npm dependency vulnerabilities (11 moderate, 2 high, 2 critical);
production impact was not assessed.

## Gameplan and Gamehut UI release: 2026-11-29

Web revision `bettor-web-00026-sap` receives 100% of traffic; rollback target
is `bettor-web-00024-hoz`. The image digest is
`sha256:7a798bea2fc4b9dbf8188d1fe7d2992bc792615746516fe27d280e937bb0f7a7`
(Cloud Build `fcb9d1c9-c833-44f5-a54e-6c32c5e40182`). The build used the
previously deployed frontend source with the tested UI changes overlaid.
The revision was staged at zero traffic and its runtime spec matched the
previous revision apart from the image. No backend or database changes were
deployed.

The release includes Gameplan layout and probability bars, Gametime helmets,
and Gamehut saved-plan comparison diagrams with verified final results and
selectable current or saved pregame quotes. The subsequently discussed
year/week browser and retrospective MI projections are not implemented.
All 98 frontend tests, lint and build passed. Staged and live assets matched
the tested build; routes, API status and subscriber 401/no-store checks passed.
Signed-in production screens were not verified end-to-end. Cloud Build
reported 15 npm dependency vulnerabilities (11 moderate, 2 high, 2 critical);
production impact was not assessed.

## Merged dark theme and margin chart release: 2026-11-29

Web revision `bettor-web-00024-hoz` and orchestrator revision
`bettor-orchestrator-00007-til` each receive 100% of traffic. Their rollback
targets are `bettor-web-00022-hub` and `bettor-orchestrator-00005-ber`,
respectively. The orchestrator was promoted first; the previous web revision
simply omits its optional score-distribution image with the new API. The new
web revision displays an unavailable message rather than an invalid margin
chart if an older API does not provide margin uncertainty.

The web image digest is
`sha256:04f0382b3351873cfe0c18f0f57f10f06cdcbaa223fd99040dc0577569d16564`;
the orchestrator image digest is
`sha256:96d09de9720f620c29061689926ac89a66cac7de6852f0d378668232aca5f679`.
Each build used its previous deployed source snapshot with the approved merged
changes overlaid. Both revisions were staged without traffic; their runtime
specifications matched their predecessors apart from the image. This release
includes the approved home-field adjustment to Gameintel displayed scores.

Frontend tests (80), lint and build, and orchestrator tests (42, plus three
subtests) passed. Staged asset bytes matched the local build; staged health,
status and subscriber 401/no-store checks passed. Live assets, status, subscriber
401/no-store and the logged-out Gametime view were checked after promotion.
The staged web pointed to the production API, so a staged frontend/backend
pair and signed-in production screens were not verified end-to-end.
Cloud Build reported 15 npm dependency vulnerabilities (11 moderate, 2 high,
2 critical); production impact was not assessed.

## Gametime projected spread nodes release: 2026-11-28

The Spread diagrams show each model's away/home projected spreads and total,
and GI, MI and BM appear in crimson node badges. Web revision
`bettor-web-00022-hub` receives 100% of traffic; rollback revision is
`bettor-web-00020-non`. Image tag `spread-nodes-20261128-1623` has digest
`sha256:2c02b60824c6f5cfe80eb34c010e45bbf1ca1bfa96277b13e02dce47c59bc4da`.
The image uses the previous deployed source snapshot with only the two updated
card components overlaid. The revision was staged at zero traffic and its
runtime spec matched the previous revision except for the image. No backend
or database changes were deployed.

The staged and live assets matched the tested local build, and subscriber
401/no-store and paper/uncalibrated status checks passed. Twenty-two focused
frontend tests, lint and build passed, and a mobile-width component fixture
was visually checked. Signed-in production cards were not visually verified.
Cloud Build reported 15 dependency vulnerabilities (11 moderate, 2 high,
2 critical); production impact was not assessed.

## Gametime stacked comparison release: 2026-11-28

The Moneyline and Spread diagrams are stacked, with picks and larger values
inside distinctly shaded nodes. Web revision `bettor-web-00020-non` received
100% of traffic; rollback revision is `bettor-web-00018-wag`. Image tag
`stacked-cards-20261128-1433` has digest
`sha256:ce171944eef0022ca919f86d4c2f06431b042ad25651f4baa199c376fa348998`.
The build used the previous deployed source snapshot with only the two updated
card components overlaid. The revision was staged at zero traffic and its
runtime spec matched the previous revision except for the image. No backend
or database changes were deployed.

The staged and live assets matched the tested local build, and subscriber
401/no-store and paper/uncalibrated status checks passed. Twenty focused frontend
tests, lint and build passed; a mobile-width component fixture was visually
checked. Signed-in production cards were not visually verified. Cloud Build
reported 15 dependency vulnerabilities (11 moderate, 2 high, 2 critical);
production impact was not assessed.

## Gametime comparison panels release: 2026-11-28

The Moneyline and Spread panels show projected scores and selected bookmaker
values inside the agreement nodes, replacing the separate projected-scores panel.
Web revision `bettor-web-00018-wag` received 100% of traffic; rollback revision
is `bettor-web-00016-nol`. Image tag `comparison-panels-20261128-1404` has digest
`sha256:4d6e94efa5e39b5f73fea53b6f8071f1825e0fbc0770860c1d4439f3425708fd`.
The build used the previous deployed source snapshot with only the two updated
card components overlaid. The revision was staged at zero traffic, and runtime
specs matched the prior revision except for the image. No backend or database
changes were deployed.

The staged and live assets matched the tested local build; subscriber 401/no-store,
paper/uncalibrated status and staged logged-out view were verified. Signed-in
production cards were not visually verified. Eighteen focused frontend tests,
lint and build passed. Cloud Build reported 15 dependency vulnerabilities
(11 moderate, 2 high, 2 critical); production impact was not assessed.

## Gametime status tabs release: 2026-11-28

The frontend separates Upcoming and Started games and combines projected scores
and bookmaker odds in one card panel. Web revision `bettor-web-00016-nol` received
100% of traffic; rollback revision is `bettor-web-00014-yoz`. Image tag
`status-tabs-20261128-1333` has digest
`sha256:b261004df39f1087588333c595516a267ce4f6d0b6cc4cc829e46c5f0bb666b8`.
The build used the previous deployed source snapshot with only the updated card
component overlaid from the dirty worktree. The revision was staged at zero
traffic, and runtime specs matched the prior revision except for the image. No
backend or database changes were deployed.

The live asset, subscriber 401/no-store, paper/uncalibrated status and logged-out
view were verified; a signed-in production card check remains outstanding. The 17
focused frontend tests, lint and build passed. Cloud Build again reported 15
dependency vulnerabilities (11 moderate, 2 high, 2 critical); production impact
was not assessed.

## Gametime comparison cards release: 2026-11-28

Moneyline and spread agreement diagrams are again visible on each card. Detailed
match, quote and forecast context remains in the expanded analysis. No backend
or database changes were deployed. Web revision `bettor-web-00014-yoz` receives
100% of traffic; rollback revision is `bettor-web-00012-qeg`. Image tag
`card-diagrams-20261128-1221` has digest
`sha256:7f997ae799076c54d4f204ae243a7dbeea67f9333e8c9193e92398e31e47b274`.
The image used the previously deployed source snapshot with the updated card
component overlaid from the dirty worktree. The revision was staged at zero
traffic, and runtime specs matched the prior revision except for the image.
The live asset, subscriber 401/no-store, paper/uncalibrated status and logged-out
view were verified; a signed-in production card check remains outstanding.
Sixteen focused tests, lint and build passed. Cloud Build again reported 15
dependency vulnerabilities (11 moderate, 2 high, 2 critical); production impact
was not assessed.

## Gametime clean cards release: 2026-11-28

The frontend now uses compact Gametime cards with agreement diagrams in the
expandable analysis, simpler kickoff display, the requested page subtitles, and
MI as the Market Intelligence abbreviation. No backend or database changes were
deployed. Web revision `bettor-web-00012-qeg` receives 100% of traffic; rollback
revision is `bettor-web-00010-bes`. Image tag `clean-cards-20261128-1206` has
digest `sha256:795bcb78c88a4150c2bf8273348bb9d55e5fadf6815a060ed3dcd65cd6018c39`.

The image used the previously deployed source snapshot with only the related
frontend files overlaid from the dirty worktree. The revision was staged at zero
traffic, and its runtime spec matched the previous revision except for the image.
The production SPA routes, new asset, subscriber 401/no-store, paper and
uncalibrated status, and logged-out Gametime view were verified. A signed-in
production card check remains outstanding. The 27 focused frontend tests, lint
and build passed. Cloud Build again reported 15 dependency vulnerabilities
(11 moderate, 2 high, 2 critical); production impact was not assessed.

## Gametime kickoff reconciliation release: 2026-11-28

The schedule display now uses the most recently observed source kickoff, marks
conflicts, supports team search across the first 100 eligible games, and shows
recently started contests for up to six hours unless an unambiguous final score
is known. The original conservative cutoff remains in force for pregame quotes,
replay, and paper plans. Current analysis after that cutoff is labeled as such.
No database migration, gateway update, or wager execution was introduced.

| Service | Deployed revision (100%) | Rollback revision | Image digest |
|---|---|---|---|
| Market Intelligence | `market-intel-00025-ziv` | `market-intel-00023-heb` | `sha256:949a41dd7928ea4446eccd7a15dc16965f250eb5449958d450088ed1aa885e54` |
| Web | `bettor-web-00010-bes` | `bettor-web-00008-nip` | `sha256:226e4813b1e5b07fc5cdd7d2c408c43a0fba403427b34aff9f1e72708916e862` |

Both images use tag `kickoff-20261128-1027`. Their build contexts used the previous
deployed source snapshots with only the task's backend or frontend files overlaid
from the dirty worktree. The revisions were staged at zero traffic, runtime specs
matched the prior revisions except for the image, then backend and web were promoted
in order. Production health, SPA assets, subscriber 401/no-store and paper/uncalibrated
status were verified. A read-only production database check verified the reported
UCLA and Northwestern kickoff times, started-game detail and the pregame quote
cutoff. The signed-in production card flow has not been verified.

Focused checks passed: 22 backend tests, 17 frontend tests, frontend lint and build.
Two disposable PostgreSQL integration tests were skipped because Docker storage was
full. The web build's `npm ci` reported 15 dependency vulnerabilities (11 moderate,
2 high, 2 critical); production impact was not assessed.

## Gametime release: 2026-11-28

The subscriber Gameday screen is now Gametime at `/gametime`; `/gameday` redirects
there. The release adds GI/GT/bookmaker agreement diagrams, selectable bookmaker
comparisons, paged historical odds, and current GI/GT probability reference lines.
GT probabilities are explicitly research-only and unvalidated, and require at least
100 calibration-period games; GI remains uncalibrated. Missing estimates are shown
as unavailable. These reference lines are not historical model forecasts. No
Vertex AI API activation, database migration, or wager execution was introduced.

| Service | Deployed revision (100%) | Rollback revision | Image digest |
|---|---|---|---|
| Market Intelligence | `market-intel-00023-heb` | `market-intel-00020-les` | `sha256:116b97a32d0fe1afa9c85cc4705cb641cc14b5a914597181e78f4b173a1fecc3` |
| Orchestrator | `bettor-orchestrator-00005-ber` | `bettor-orchestrator-00002-tug` | `sha256:277ba2db04c558580657a0dc806d527700965bec04b37fd25f251f2cd1d1b270` |
| Web | `bettor-web-00008-nip` | `bettor-web-00005-qiy` | `sha256:c267926275d91c5fed031d6069fc9523a299cdf96033b6b3432d764ca7aa3c40` |

Images use tag `gametime-20261128-0223` in the existing Artifact Registry repository;
the source was a dirty worktree, not a commit snapshot. All revisions were staged at
zero traffic, and runtime specs matched their rollback revisions. Promotion proceeded
backend, orchestrator, then web. The live SPA, legacy redirect, health, paper and
uncalibrated status, and unauthenticated history endpoint (401, no-store) were checked.
The browser confirmed the logged-out Gametime view; a real signed-in subscriber
check of odds history and model values remains outstanding. Focused backend and proxy
tests passed (65 and 9), as did all 62 frontend tests, lint, and build. The Cloud
Build `npm ci` audit reported 15 dependency vulnerabilities (11 moderate, 2 high,
2 critical); their production impact was not assessed as part of this deployment.

## Gameday card frontend release: 2026-11-27

The Gameday card comparison and inline analysis UI was deployed as frontend-only
revision `bettor-web-00005-qiy`, receiving 100% traffic. The previous rollback
revision is `bettor-web-00002-dew`. The image is
`us-east1-docker.pkg.dev/ac215-l3d-labs/market-intel/bettor-web:gameday-cards-20261127-1248`
with SHA-256 `8230b4978bfe9d6510ca09ad0f373714467dff767a2526814c4bafd405fc8fcf`.
The source worktree was dirty; the tag is not a commit identifier.

The frontend was staged at 0% traffic, and its runtime identity, environment,
resources, volumes and port matched the previous revision. The staged and live SPA
routes and updated asset bundle were verified. The subscriber Gameday endpoint
rejected an unauthenticated request with 401, and `/api/status` remained
`paper_mode=true`, `uncalibrated=true`. No backend or database changes were deployed.
Focused tests passed (22), lint and build passed. A fresh authenticated browser
check of the card contents remains outstanding.

Cards load in pages of 10 with at most two concurrent analysis requests per page.
Gameintel scores require the existing access code and come from its current-week slate.
The score is shown only when exact oriented names and kickoff dates within one UTC
day uniquely match in both directions. Other games are labeled unavailable.

## Active unified subscriber tools: 2026-11-26

This release supersedes the deferred subscriber-tool status in the initial deployment
record below. The user confirmed working signup/login and approved the full paper workflow:
Gameday, creating/saving personal Gameplans, and Gamehut results for personal plans.
All three are now React screens in the existing Gameintel crimson/cream shell, with
navigation at `/gameday`, `/gameplan` and `/gamehut`. The legacy analyst dashboard
remains separate; subscribers are not redirected to it.

| Service | Current revision (100% traffic) | Previous rollback revision |
|---|---|---|
| Market Intelligence | `market-intel-00020-les` | `market-intel-00017-nem` |
| CFB gateway | `bettor-orchestrator-00002-tug` | `bettor-orchestrator-00001-ll2` |
| Unified web | `bettor-web-00002-dew` | `bettor-web-00001-jcr` |

Images use the source tag `subscriber-tools-20261126-0330` in the existing registry.
Recorded SHA-256 digests:

| Image | Digest |
|---|---|
| `market-intel` | `545d90d1f46aeff70582597afc0dd07d4eb73cd7f87c78f4cc019426d3873cb8` |
| `bettor-orchestrator` | `2633f1269af0c363584b3916e0f89b4ba104513e59e7720ad232322ba9f59505` |
| `bettor-web` | `b66e7d2589a6e9bd8dde2cd376b2810a15f6d74fb5851e2b1891644e89091557` |

All three were staged without production traffic, checked, and promoted in
backend/gateway/web dependency order. Environment, secrets, runtime identities,
resources, Cloud SQL attachment and storage mounts were compared with the previous
revisions and preserved. ETL/regression revisions and the legacy uncalibrated
paper-only Gameintel settings remain unchanged. No database migration or grants
were applied during this subscriber-tools release.

Subscriber authorization rechecks the active account for every request. Plan ownership
is server-derived `subscriber:<subscriber UUID>`, isolated from email-owned staff plans
and other subscribers. Existing immutable Gameplan calculations and settlement rules
are reused; no shared balance, portfolio migration, calibrated probabilities or live
wagers are introduced. Gamehut exposes own-plan results, not global staff replay runs.
Staff routes and Gameadmin remain allowlist-protected.

Verification: 80 focused backend tests, 4 proxy tests, 18 frontend tests, clean frontend
lint/build, and 23 real disposable PostgreSQL integration tests. The database tests
covered persistent preview/save/results, retry idempotency, cross-owner preview/plan
denial, immutable snapshots, pending net handling and least-privilege source access.
The integration suite must run in its existing sequence because some tests depend on
earlier fixture mutations. Production no-token probes returned 401 with no-store for
all seven subscriber tool routes; all three SPA paths returned 200. Browser inspection
confirmed navigation, crimson/cream styling and the logged-out gate.

A read-only production data check verified the selected subscriber's active account,
71 upcoming canonical games at check time, an available Gameday forecast with 12 quotes,
and the runtime's required Gameplan insert/source-lock permissions. It found no personal
saved plans yet. No test plans were written to production. A fresh Google-authenticated
subscriber save/result browser flow remains to be exercised by the user; automated
end-to-end persistence was verified against disposable PostgreSQL.

After refreshing the web app, log in again: credentials remain in page memory only.
Navigate using the SPA links to retain the session; a full reload clears it.

## Active Gameintel paper deployment: 2026-11-26

The user-approved deployment is live in `ac215-l3d-labs`, `us-east1`:

| Service | Initial ready revision | Access |
|---|---|---|
| `bettor-web` | `bettor-web-00001-jcr` | [Gameintel web app](https://bettor-web-473303516748.us-east1.run.app/) |
| `bettor-orchestrator` | `bettor-orchestrator-00001-ll2` | Public API, access-code guarded actions |
| `bettor-etl` | `bettor-etl-00001-ppg` | Private |
| `bettor-regression` | `bettor-regression-00001-9q5` | Private |

All four services use the explicitly selected shared identity
`market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com`.
This is an accepted deviation from separate least-privilege identities: even the web
runtime inherits the shared account's storage, secrets, and existing Market Intelligence
permissions. Do not describe the web identity as permission-free for this deployment.
The shared identity received secret accessor on `CFBD_API_KEY`, `ANTHROPIC_API_KEY`,
and `app-access-code`, object admin on the data/plans buckets, object viewer on the
model bucket, and invoker on the two private CFB services.

Cloud Build used the existing `market-intel` Artifact Registry repository and the
unique source tag `gameintel-20261126-legacy-paper`. The source worktree was dirty;
this tag is not a claim that the images match a committed revision.

Recorded image digests in `us-east1-docker.pkg.dev/ac215-l3d-labs/market-intel`:

| Image | SHA-256 |
|---|---|
| `bettor-web` | `b4f4afcc015d7fd5e13e005f0760c24832c3d5f066f7ccbb867282a6737eca0d` |
| `bettor-orchestrator` | `d45e193ec091bc2a1261c2860892cc412ba8c2a1eb73934cc5a6c3b7ceecac19` |
| `bettor-regression` | `9fd6a1fad9dc52260b3539c024b62829681e2d90e8a1e8a9de744679801b9c9a` |
| `bettor-etl` | `e74f866a6190982e48c905da859eab1cccae1ec2dd59ab3ff21e7d0cc0dbc131` |

The approved checked-in legacy model was uploaded create-only to
`gs://better-bettor-ml/production/model.joblib`, generation `1795677932929759`.
Its SHA-256 is `89e0abcae97ec57c9562192adf0a272a38e329fedb5f9a414604d7d93bd0f67b`;
the local and cloud MD5 values match. No calibration file was fabricated.
`LEGACY_PAPER_MODE=true` clears `CALIBRATION_PATH` and forces paper mode, with
home field 3, margin SD 15, and model weight 0.5. Probabilities and EV are
experimental, not validated estimates. The live prediction path's target-kickoff
cutoff concern remains unresolved; these outputs are not approved wagering advice.

Verified: web `/api/health` and `/api/status`; `paper_mode=true`,
`uncalibrated=true`; missing access code rejected with 401 on POST `/api/week`;
private ETL refresh using service OIDC produced 1,521 rows and 80 columns for 2026
(data version `cfbd-2026-e67458fa`); private regression returned finite scores and
50% ranges for Ohio State / Michigan, with no skipped prediction.
The browser's existing session loaded the Week 13 board with 67 FBS game cards and
the explicit uncalibrated paper warning. This verifies the board and data/model path,
not LLM narratives or locking a weekly plan. The configured Anthropic model identifier
has not been validated.

The subscriber proxy points to the private Market Intelligence service with service
authentication enabled, and its OAuth configuration responds. **Signup/login activation
is still deferred**: migration 010, database grants, preapproval and production subscriber
endpoints were not applied. No real Google login was tested. Market Intelligence remains
at `market-intel-00016-cx5`, 100% traffic, unchanged by this rollout.

For a repeat deployment, preserve these explicit overrides rather than running setup:

```bash
export PROJECT_ID=ac215-l3d-labs REGION=us-east1 AR_REPO=market-intel
export DATA_BUCKET=better-bettor-app-data ML_BUCKET=better-bettor-ml
export PLANS_BUCKET=better-bettor-weekly-plans
export RUNTIME_SA=market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com
export CFBD_SECRET=CFBD_API_KEY ANTHROPIC_SECRET=ANTHROPIC_API_KEY
export LEGACY_PAPER_MODE=true BUILD_METHOD=cloud
export SUBSCRIBER_API_URL=https://market-intel-ufdantg4cq-ue.a.run.app
export SUBSCRIBER_SERVICE_AUTH=true
export TAG=YOUR_UNIQUE_RELEASE_TAG
bash scripts/deploy_cloud_run.sh
```

## Subscriber rollout preparation: ac215-l3d-labs

### Backend activation update: 2026-11-26

After the user authorized subscriber activation, the live database inspection found
both migration 010 tables already present, owned by `better_bettor`, with the expected
columns and constraints. The migration was not reapplied. The selected approval email
is `liliwei365@gmail.com`; its invitation was absent at inspection.

The runtime had direct `SELECT, INSERT, UPDATE, DELETE` grants on both subscriber
tables, broader than the intended invitation `SELECT` and account `SELECT, INSERT`.
An owner-authenticated DBA connection is required to narrow those grants; the user
selected Cloud SQL Studio for that step. No invitation or grant changes were made
through the runtime inspection connection.

The subscriber-enabled backend was built as `market-intel:subscriber-20261126-0300`,
staged and tested with no production traffic, then promoted as
`market-intel-00017-nem` at 100% traffic. Its environment, service identity, container
resources and Cloud SQL attachment match `market-intel-00016-cx5`. The previous
revision remains the rollback target. Both live Gameintel subscriber proxy routes
now return the expected 401 without a Google user token, rather than upstream 404.
Staged health/config returned 200; invalid Google tokens and unauthenticated analyst
requests returned 401. Subscriber and existing API tests passed (51 tests).

Email preapproval and owner grant correction remain pending. Real Google signup/login
must be verified after the DBA step; successful authentication does not unlock analyst
tools, the Gameintel access-code workflow, or a portfolio.

### Google sign-in: `400 origin_mismatch`

This error occurs at Google before the subscriber API is called. In
[Google Auth Platform > Clients](https://console.cloud.google.com/auth/clients?project=ac215-l3d-labs),
edit the existing **Web application** client matching the client ID returned by
the deployed web app's `/api/subscriber/config`. At the deployment check, that ID was
`473303516748-vmdmqcaim4ev1cuo547849p9eb0indvn.apps.googleusercontent.com`.
Preserve existing entries and add both deployed web origins under
**Authorized JavaScript origins**:

```text
https://bettor-web-473303516748.us-east1.run.app
https://bettor-web-ufdantg4cq-ue.a.run.app
```

Use the browser page's origin, not the API upstream, and omit paths and trailing
slashes. These two Cloud Run hostnames are distinct origins even though they serve
the same application. Save, allow the Google configuration change to propagate,
then reload the page and retry sign-in. This GIS integration uses a JavaScript
callback; adding a redirect URI or changing CORS does not fix this error.
No application redeployment is needed when updating origins on the existing client.

For local testing, register the exact local frontend origin including its port
separately; do not add unused local origins to the production client.
Fixing the OAuth origin does **not** activate the deferred subscriber migration,
preapprovals, or production API endpoints. OAuth test-user configuration and
Better Bettor subscriber approval are also separate requirements.

The initial preparation check on 2026-11-26 found Market Intelligence and Cloud SQL
but no CFB services, and Secret Manager API was disabled. The deployment above
supersedes that infrastructure inventory; subscriber preparation remains outstanding. The
`bettor-project` defaults in the scripts below do **not** target this deployment.
This section is a checklist, not evidence that any resource or subscriber is active.

1. A database administrator must verify the database identity and privileges, inspect the
   existing migration state, apply `010_subscriber_accounts.sql` to `bettor_db`, grant only
   the privileges documented in the Market Intelligence README, and preapprove the
   confirmed email. The Cloud SQL user inventory includes `better_bettor` (underscore);
   its administrator privileges and credentials have not been verified. Do not assume it
   is the same as the supplied `better-bettor` name.
2. Use the confirmed data bucket `gs://better-bettor-app-data` and model bucket
   `gs://better-bettor-ml`, with model artifacts under `production/`. Select a separate
   plans bucket (`better-bettor-weekly-plans` is now confirmed). Prefer separate
   service identities and least-privilege storage/Secret Manager permissions. Enable Secret
   Manager through an authorized administrator and populate required secrets securely.
   Confirm an approved, compatible CFB model and calibration exist in the chosen model
   bucket; the weekly betting-agent artifacts are not CFB regression models.
3. Give the CFB orchestrator's runtime service account `roles/run.invoker` on the private
   Market Intelligence service. Configure the Google OAuth client's authorized JavaScript
   origins for the actual web URL. Preserve both the service identity token and the user's
   Google ID token; the subscriber proxy sends them in separate headers.
4. Build immutable images and stage revisions without traffic. The scripts below use
   `gcloud run deploy` without `--no-traffic`, and the setup script modifies APIs, IAM,
   buckets, and secrets. **Do not run either script as a staging command.** First-time
   service creation, exposure, costs, and any traffic promotion require an approved rollout.
5. Test signup and login with the preapproved account and a rejected account, token expiry,
   revocation, and staff authorization. Subscriber login does not yet unlock the CFB
   access-code flow, analyst endpoints, or a portfolio. Record the previous revision and
   rollback target before moving traffic.

When deploying an orchestrator through `deploy_cloud_run.sh` after approval, explicitly set
`PROJECT_ID`, `REGION`, the bucket names, and a unique image `TAG`, plus:

```bash
export PROJECT_ID=ac215-l3d-labs
export REGION=us-east1
export DATA_BUCKET=better-bettor-app-data
export ML_BUCKET=better-bettor-ml
# Set PLANS_BUCKET to the separately approved plans bucket before running setup/deploy.
export SUBSCRIBER_API_URL="https://YOUR-MARKET-INTELLIGENCE-SERVICE"
export SUBSCRIBER_SERVICE_AUTH=true
```

`ML_BUCKET` takes only the bucket name, not `gs://` or `/production/`; the deployment
script mounts only the `production` prefix at `/app/production`. On 2026-11-26,
the bucket check found both confirmed buckets, but the model prefix listing showed
only a prefix object, not `model.joblib` or `calibration.json`. The active deployment
above subsequently uploaded the approved legacy model and explicitly disabled calibration
for paper testing; calibrated deployments still require validated artifacts.

The script updates its declared orchestrator environment variables rather than replacing
unlisted values. Omitting both subscriber settings preserves any already configured values;
it does not disable subscriber access. The service-account invoker grant and OAuth origins
remain separate manual prerequisites.

| Service | Access | Role | Reads / writes |
|---|---|---|---|
| `bettor-web` | **Public URL**: the app people open | The React app in nginx; forwards `/api/*` to the orchestrator | Nothing |
| `bettor-orchestrator` | **Public URL**; costly actions need the access code | API, the original one-page UI, embedded vector store | Season stats (read), `production/calibration.json`, plans bucket |
| `bettor-etl` | Private | CFBD scraping, odds | Season stats (write) |
| `bettor-regression` | Private | Score predictions | Season stats (read), `production/model.joblib` |

How it differs from Docker Compose:

- **Shared data:** the `cfb_data` volume becomes bucket `gs://bettor-project-app-data`, mounted at
  `/app/data` in all three services, so the code's paths don't change.
- **Vector store:** there's no Qdrant server. With `QDRANT_URL` empty, Qdrant runs in memory inside
  the orchestrator, and a snapshot in the plans bucket (`vector-store/snapshot.json`) restores it
  at startup. The vector store is in one process, so the orchestrator runs as a single instance.
- **Model and calibration:** the app serves what the Vertex AI Pipeline promoted to
  `gs://bettor-project-ml/production/`, mounted read-only. New promotions reach the app on the next
  cold start or redeploy.
- **Paper mode:** the promoted home-field and margin values are used, but the model weight stays
  at 0.5. A calibrated weight of 0 means the backtest found no edge, so the UI labels picks as
  paper picks rather than turning them off.
- **Service sign-in:** the orchestrator sends a Google ID token to the private services
  (`SERVICE_AUTH=true`); each private service allows only the orchestrator's service account.
- **Secrets:** API keys and the access code come from Secret Manager, not `.env`.
- **The web app:** as in Compose, nginx serves the app and forwards `/api/*` to the orchestrator,
  here to its public `https://…run.app` URL (`API_UPSTREAM`, set by the deploy script). The browser
  sees one origin, so no CORS setup is needed, and the page asks for the access code the first time
  a guarded action needs it.

## First deploy

Run from `cfb-predictor/` on a machine with Docker and `gcloud`, signed in as yourself
(`gcloud auth login`). The Vertex AI setup and at least one promoted pipeline run must come first.

```bash
bash scripts/setup_cloud_run.sh       # one-time and safe to rerun; asks for the Anthropic key and access code
bash scripts/deploy_cloud_run.sh      # builds, pushes and deploys all four services
```

The script finishes by checking `/health` and `/status`, checking that the web app reaches the API,
and printing both URLs. The stats bucket starts empty, so open the web app's URL, click
**Refresh data** and enter the access code. That first scrape takes several minutes, and also
fills the coach's vector store for every team.

## Redeploying

```bash
bash scripts/deploy_cloud_run.sh                       # all four services
bash scripts/deploy_cloud_run.sh bettor-web            # one service
```

Commit first: images are tagged with the git commit, and the script warns about uncommitted changes.

## Rolling back

Every deploy creates a revision. List them, then send all traffic to an earlier one:

```bash
gcloud run revisions list --service=bettor-orchestrator --region=us-central1 --project=bettor-project
gcloud run services update-traffic bettor-orchestrator --to-revisions=REVISION_NAME=100 --region=us-central1 --project=bettor-project
```

## Changing the access code

```bash
printf 'NEW_CODE' | gcloud secrets versions add app-access-code --data-file=- --project=bettor-project
bash scripts/deploy_cloud_run.sh bettor-orchestrator
```

## Turning on team news (Exa)

The matchup analysis can add recent injury, suspension and weather news from [Exa](https://exa.ai).
It's off until an `exa-api-key` secret exists; the deploy script passes it to the orchestrator when it does.

```bash
printf 'EXA_KEY' | gcloud secrets create exa-api-key --data-file=- --project=bettor-project
gcloud secrets add-iam-policy-binding exa-api-key --project=bettor-project \
  --member=serviceAccount:bettor-orchestrator@bettor-project.iam.gserviceaccount.com \
  --role=roles/secretmanager.secretAccessor
bash scripts/deploy_cloud_run.sh bettor-orchestrator
```

`setup_cloud_run.sh` also offers to store the key (press Enter to skip).

## Logs

Each service's logs are under Cloud Run > the service > Logs, and in Cloud Logging.
