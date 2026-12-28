# ERPNext16 Ashan UI/UX and Defect Closeout

**Status as of 2026-12-18:** In progress. Repository has a dirty `main` working tree and is seven commits behind `origin/main`. All pre-existing modifications and untracked files are preserved. No business documents were created, submitted, deleted, or uploaded by this audit.

## Scope and design basis

- Print Template Studio, procurement workbench, reimbursement picker, tax-invoice center, stock ledger, Jizhong payroll, and the shared UI kit were reviewed.
- UI direction: retain Frappe-native operational surfaces and the existing Ashan UI kit; do not replace with a second component framework. Priorities are keyboard/accessibility, clear action hierarchy, dense-but-readable tables, fluid overflow where needed, low-compute paint, and progressively disclosed print-editor tools.
- Print Studio is powerful rather than minimal. Keep its expert spreadsheet canvas, but stage secondary controls (format ribbon/tool panes/history/import-export) behind task-oriented sections and make primary tasks predictable: choose template/document -> preview -> adjust -> save/test. Measure against keyboard and 1366x768 use before visual restyling.

## Implemented in this working tree (not deployed)

1. `print_template_service.py`: selected-template company/doctype scope checks, company-filtered lists, inactive-template rejection, and no factory-template seeding from read/preview APIs. Added per-document read checks to template versions, historical preview and JSON export.
2. `scripts/tests/test_print_template_service_contract.py`: regression contracts for read-only template bootstraps, explicit missing-template handling, legacy payroll upload authorization ordering, and template document permission checks.
3. `scripts/capture_ui_context.py`: privacy-preserving structural DOM/error/overflow capture. Correctly counts a same-origin Frappe canonical route (`/desk/<page>` to `/desk/<module>/<page>`) as matched only when Frappe route evidence confirms the requested page; cross-origin redirects still fail closed.
4. Live-verifier safety: removed live employee/insurance confirmation clicks, real proof file selection/upload, and reimbursement-payee create/delete from verification scripts. Payroll smoke script now runs only under its explicit main entrypoint and does not change the tested period.

## Findings from sanitized, read-only live visual capture

Captured live rendered screenshots locally (not committed) at 1366x768 for six routes: print-template-studio, procurement-execution-workbench, reimbursement-picker, tax-invoice-center, stock-ledger-workbench, and jizhong-hr-salary-workbench. Evidence folder: `C:\Users\ashan\.codex\visualizations\2026\12\11\01a262db-238b-7eb0-b6b6-a6522bb6ed86\live-readonly-ui-audit`.

- All six routes actually loaded and Frappe's client route matched.
- Tax Invoice Center: the original capture showed summary/linked-document truncation at 1366px. The summary column now uses canonical `col-w-details` rather than generic fluid sizing; this preserves horizontal scrolling while giving detail text a stable minimum. The post-change capture still shows the deployed environment serving the old `col-w-fluid` class, proving local changes have not been hot-synced yet.
- Reimbursement list: several supplier/description cells are truncated. They expose full values with title/ARIA attributes in inspected paths, but 1366px scanning is still dense.
- Print Studio: the editor now keeps save/preview/test-print visible and moves low-frequency template management and structural/border tools behind accessible disclosure controls. Local accessibility now includes ARIA `tabindex`/`aria-hidden` synchronization and left/right arrow switching. A post-change live screenshot and keyboard pass against the currently deployed environment still serve the pre-change toolbar, proving local changes have not been hot-synced yet.
- Frappe Desk emits a common `desk.bundle` console error in all captured routes; source is framework bundle, so likely platform-level, not yet tied to Ashan code. Stock ledger also had a Socket.IO polling 400/noise; isolate before attributing.
- The original capture tool initially marked shorthand routes redirected despite verified Frappe route. This was fixed and unit tested.

## Additional logic risk fixed in this working tree

`page/tax_invoice_center/tax_invoice_center.py:get_tax_invoices()` previously called `update_tax_invoice_match_state()` while serving a list read, and that matcher could save `Tax Invoice` with a permission bypass. The matcher now accepts `persist=False`; the list read uses that mode, so stale-match repair is derived in memory and does not mutate business records. The regression contract test covers both list call and matcher save branches. An explicit authorized POST rematch remains available for intentional repair.

## Verification achieved locally

- `python scripts/verify_ai_architecture_governance.py`: PASS, 0 blockers / 0 warnings.
- `python scripts/verify_ui_style_governance.py`: PASS, 549 inline styles versus 1,588 ceiling.
- `python -m unittest discover -s scripts/tests -p "test_*.py" -q`: 53 tests passed after read-only reconciliation, error-message handling, accessibility contracts, and live-verifier hardening.
- `node --test scripts/tests/test_print_template_studio.js`: 13 passed.
- `python scripts/verify_version_sync.py`: local metadata consistent at 2.0.3.
- `python scripts/verify_version_sync.py --check-remote`: reports GitHub `main` 2.0.4 / SHA `57a3531d...` while Unraid is 2.0.3 / revision `f19ab625...`; local HEAD is 2.0.3 / SHA `d48961c...`.
- `python scripts/fast_sync.py --check`: after adding the app-only Unraid mount, persistent source is now confirmed. The current container has RW bind mounts for both `sites` and `/mnt/cache/appdata/erpnext16/ashan_cn_procurement` -> `/home/frappe/frappe-bench/apps/ashan_cn_procurement`.
- `fast_sync.py` initially exposed an argument-index bug during the first real Python hot-sync attempt; it was fixed from `sys.argv[0]` to `sys.argv[1]`, covered by the test suite, and the five reviewed files were then synced successfully with remote hash verification.
- `git diff --check`: no content errors; Git only reports normal LF/CRLF conversion warnings for existing Windows working-tree files.

## Remaining work / gates

1. Completed: after adding the persistent writable app-only mount, the container was rebuilt healthily, the reviewed local files were hot-synced with remote SHA-256 verification, and the six-page post-change live read-only UI capture completed successfully. The local custom image overlay was also built on Unraid as `ghcr.io/ashanzzz/erpnext16:ashan-local-hotfix-20261218` and passed offline app import, Python AST, manifest, and hotfix-content checks; it was not deployed over the live container.
2. Completed the script scan for direct network mutation calls in the remaining `verify_*.py` and `test_live*.py` files; no additional direct write API call was found beyond the separately gated billing-lock script. The UI click scripts were not run broadly because their create/confirm paths are not all read-only.
3. Diagnose live-console/400 findings while keeping outputs privacy-safe.
4. Revisit reimbursement truncation only if post-change evidence shows a user-visible failure; current cells expose full values through title/ARIA.
5. Run the supported Frappe app unit tests in an isolated bench/test DB only (not production).
6. Continue post-hot-sync read-only regression checks, then decide whether to create a separate image-build/release change. Do not pull, checkout, reset, cherry-pick, or push over the current dirty state.
7. The app-only mount and hot-sync are now live on Unraid; GitHub merge/push and rebuilding the AIO image have not been performed.

