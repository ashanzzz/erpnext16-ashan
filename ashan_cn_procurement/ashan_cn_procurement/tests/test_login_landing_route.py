from unittest import TestCase

from ashan_cn_procurement import boot, hooks


class TestLoginLandingRoute(TestCase):
	def test_root_redirect_and_login_fallback_target_home_workspace(self):
		"""Keep first login on Home instead of Frappe's desktop/App chooser."""
		self.assertIn(
			{
				"source": "/",
				"target": "/desk/Workspaces/Home",
				"redirect_http_status": 302,
			},
			hooks.website_redirects,
		)
		self.assertEqual(
			hooks.add_to_apps_screen[0]["route"],
			"/desk/Workspaces/Home",
		)
		self.assertEqual(
			hooks.role_home_page["System Manager"],
			"desk/Workspaces/Home",
		)

	def test_workbench_visibility_follows_doctype_read_permission(self):
		"""Workbench visibility is derived from DocType read permission.

		The retired role matrix (``PROCUREMENT_PAGE_ROLES``) drifted from the
		permissions ERPNext actually enforces and silently hid workbenches from
		users who could read the underlying documents. ``PAGE_READ_DOCTYPES`` is
		the single source of truth; keep it populated for the procurement entry
		points so nobody re-introduces a second role table.
		"""
		for page in (
			"material-request-workbench",
			"procurement-execution-workbench",
			"material-receipt-workbench",
		):
			with self.subTest(page=page):
				self.assertIn(page, boot.PAGE_READ_DOCTYPES)
				self.assertTrue(boot.PAGE_READ_DOCTYPES[page])

		self.assertIn(
			"Purchase Order",
			boot.PAGE_READ_DOCTYPES["material-receipt-workbench"],
		)
		self.assertIn(
			"Purchase Receipt",
			boot.PAGE_READ_DOCTYPES["material-receipt-workbench"],
		)
		self.assertFalse(
			hasattr(boot, "PROCUREMENT_PAGE_ROLES"),
			"the retired role matrix must not be reintroduced",
		)
