# Feature Implementation Contract — Print Studio Usability and Safe Preview

## Outcome
Reduce the first-use complexity of the existing Print Template Studio and close specific verified usability and print-consistency defects without creating a parallel editor or changing stored template schemas.

## Page and reuse
- Page type: existing Frappe Desk Page `print-template-studio` (complex cross-document layout editor).
- Canonical owner: `page/print_template_studio/print_template_studio.js/.css`, `services/print_template_service.py`, `print_engine/schema_renderer.py`; reuse existing `AshanUI` print and shared UI kit tokens.

## User and company scope
- Real-document preview remains read-only, requires document read and print permission, company access and the applicable payroll authorization.
- Unsaved schema preview carries the selected template and its company so the server can reject cross-company mismatches.
- Do not auto-select a real payroll or accounting document; default to synthetic sample data.

## Mutations and transaction
- No new business document or data mutation endpoint. Only use synthetic templates in a rollback-only isolated test transaction for save, import, revision, default and deletion checks. Never overwrite a user template during a preview.

## Coverage and regression evidence
- The editor and its consumers are tracked separately under PRN01–PRN07 in `PROJECT_STATUS.md`. Regenerate `print_sites` before changing calls or workbook print areas.
- Verify totals, line sequence, A4 or custom media size, repeating headers, original attachment pages and print counters. Count successful PDF generation separately from physical delivery.
- Keep company templates and snapshots separate. Never auto-bind an unscoped payroll template or use a missing historical salary field as a zero value.

## UX scope
- During editing, keep Save as the primary action. During preview, surface Test Print and Return to Editing. Keep sample data selected until explicit document selection.
- Make grid cells keyboard focusable; arrows move selection, Enter/F2 edit, Delete clears only when grid has focus; editable inputs are protected.
- Preserve current schema, printer output data, page routes, and standard print output.

- Show frequent cell tools directly. Separate screen zoom from changes to saved column widths. Place document fields and page controls in mutually exclusive panes. Show paper warnings only on exceptions.
- On keyboard edit, the focus, selection and entry bar must identify the same cell. Escape cancels the current edit, Enter confirms it, and inserting a field respects the selected text. Keep an accessible way to reopen a dirty editor from the list.

## Tests
- Node behavior tests: create-only undo/redo, grid keyboard navigation and editable-target guard, preview carries template/company and defaults to sample, latest version response is ignored on template switch.
- Python contract tests: preview authorization/scope, version history read permission and ownership, merged-print orientation, translation helper shadowing.
- Run governance and focused suites; do not use real-data write scripts.
