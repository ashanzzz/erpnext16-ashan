# Feature Implementation Contract — Print Studio Usability and Safe Preview

## Outcome
Reduce the first-use complexity of the existing Print Template Studio and close specific verified usability and print-consistency defects without creating a parallel editor or changing stored template schemas.

## Page and reuse
- Page type: existing Frappe Desk Page `print-template-studio` (complex cross-document layout editor).
- Canonical owner: `page/print_template_studio/print_template_studio.js/.css`, `services/print_template_service.py`, `print_engine/schema_renderer.py`; reuse existing `AshanUI` print and shared UI kit tokens.

## User and company scope
- Real-document preview remains read-only, requires the caller's document read permission and company access.
- Unsaved schema preview carries the selected template and its company so the server can reject cross-company mismatches.
- Do not auto-select a real payroll or accounting document; default to synthetic sample data.

## Mutations and transaction
- No new business document or data mutation endpoint. Saving templates, default changes, imports, rollback, deletion are existing intentional actions and were not executed in this audit.

## UX scope
- Keep save as the single primary action; group preview/test print together and progressively disclose low-frequency management and formatting controls.
- Make grid cells keyboard focusable; arrows move selection, Enter/F2 edit, Delete clears only when grid has focus; editable inputs are protected.
- Preserve current schema, printer output data, page routes, and standard print output.

## Tests
- Node behavior tests: create-only undo/redo, grid keyboard navigation and editable-target guard, preview carries template/company and defaults to sample, latest version response is ignored on template switch.
- Python contract tests: preview authorization/scope, version history read permission and ownership, merged-print orientation, translation helper shadowing.
- Run governance and focused suites; do not use real-data write scripts.
