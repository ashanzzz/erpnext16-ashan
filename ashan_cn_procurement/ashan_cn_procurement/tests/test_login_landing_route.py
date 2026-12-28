from unittest import TestCase
from unittest.mock import patch

from ashan_cn_procurement import boot, hooks
from ashan_cn_procurement.services import authorization_service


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

	def test_page_read_and_module_policies_prevent_leaks(self):
		"""Boot page policies align strictly with actual DocType and Page permissions."""
		self.assertEqual(boot.PAGE_READ_DOCTYPES.get("contract-workbench"), ("Procurement Contract",))
		self.assertEqual(boot.PAGE_READ_DOCTYPES.get("purchase-invoice-center"), ("Purchase Invoice",))
		self.assertNotIn("print-template-studio", boot.PAGE_READ_DOCTYPES)

		self.assertEqual(
			boot.PAGE_MODULE_POLICY.get("meal-settlement-workbench"),
			("payroll", ("Ashan Monthly Meal Settlement",)),
		)
		self.assertNotIn("Purchase Invoice", boot.PAGE_MODULE_POLICY["meal-settlement-workbench"][1])

	def test_sidebar_item_visibility_gates_pages_without_403_leaks(self):
		"""_can_view_sidebar_item must block print-template-studio, meal, contract, closing, and permission-center leaks."""
		def link(page_name: str) -> dict:
			return {"type": "Link", "link_type": "Page", "link_to": page_name, "child": 1}

		# Purchase User: can read Purchase Order & Purchase Invoice & Ashan Print Template (All=1),
		# but NOT Procurement Contract, Ashan Monthly Meal Settlement, or Monthly Invoice Closing.
		purchase_readable = {"Purchase Order", "Purchase Invoice", "Ashan Print Template"}
		with (
			patch.object(authorization_service, "_load_permission_groups_runtime", return_value=[]),
			patch.object(authorization_service, "_get_user_role_profile_names", return_value=set()),
			patch.object(authorization_service.frappe, "get_roles", return_value=["Purchase User", "Desk User"]),
			patch.object(
				authorization_service,
				"_get_page_baseline_roles",
				side_effect=lambda p, *_: {
					"print-template-studio": {"System Manager", "Accounts Manager"},
					"meal-settlement-workbench": {"System Manager", "Payroll Manager", "Payroll Operator", "HR Manager", "HR User", "Accounts Manager"},
					"contract-workbench": {"System Manager", "Purchase Manager", "Stock Manager", "Accounts Manager"},
					"monthly-closing-center": {"System Manager", "Payroll Manager", "Payroll Operator", "Compliance Manager", "Compliance Operator", "Accounts Manager", "Accounts User", "HR Manager", "HR User"},
				}.get(p, {"System Manager"}),
			),
			patch.object(boot, "_can_read_any", side_effect=lambda dts: bool(set(dts) & purchase_readable)),
		):
			for hidden_page in (
				"permission-center",
				"print-template-studio",
				"meal-settlement-workbench",
				"contract-workbench",
				"monthly-closing-center",
			):
				with self.subTest(role="Purchase User", page=hidden_page):
					self.assertFalse(
						boot._can_view_sidebar_item(
							link(hidden_page),
							user="purchase.user@example.invalid",
							is_system_manager=False,
							home_route="/desk/Workspaces/Procurement Management",
						)
					)

		# Accounts User: cannot see meal-settlement-workbench, contract-workbench, print-template-studio, or permission-center
		accounts_readable = {"Purchase Invoice", "Ashan Print Template", "Monthly Invoice Closing"}
		with (
			patch.object(authorization_service, "_load_permission_groups_runtime", return_value=[]),
			patch.object(authorization_service, "_get_user_role_profile_names", return_value=set()),
			patch.object(authorization_service.frappe, "get_roles", return_value=["Accounts User", "Desk User"]),
			patch.object(
				authorization_service,
				"_get_page_baseline_roles",
				side_effect=lambda p, *_: {
					"print-template-studio": {"System Manager", "Accounts Manager"},
					"meal-settlement-workbench": {"System Manager", "Payroll Manager", "Payroll Operator", "HR Manager", "HR User", "Accounts Manager"},
					"contract-workbench": {"System Manager", "Purchase Manager", "Stock Manager", "Accounts Manager"},
					"monthly-closing-center": {"System Manager", "Accounts Manager", "Accounts User"},
				}.get(p, {"System Manager"}),
			),
			patch.object(boot, "_can_read_any", side_effect=lambda dts: bool(set(dts) & accounts_readable)),
		):
			for hidden_page in (
				"permission-center",
				"print-template-studio",
				"meal-settlement-workbench",
				"contract-workbench",
			):
				with self.subTest(role="Accounts User", page=hidden_page):
					self.assertFalse(
						boot._can_view_sidebar_item(
							link(hidden_page),
							user="accounts.user@example.invalid",
							is_system_manager=False,
							home_route="/desk/Workspaces/Accounting and Finance",
						)
					)
			self.assertTrue(
				boot._can_view_sidebar_item(
					link("monthly-closing-center"),
					user="accounts.user@example.invalid",
					is_system_manager=False,
					home_route="/desk/Workspaces/Accounting and Finance",
				)
			)

		# Compliance Operator & HR User: monthly-closing-center is visible; HR User sees meal-settlement-workbench
		for role_name, expected_meal in (("Compliance Operator", False), ("HR User", True)):
			with (
				patch.object(authorization_service, "_load_permission_groups_runtime", return_value=[]),
				patch.object(authorization_service, "_get_user_role_profile_names", return_value=set()),
				patch.object(authorization_service.frappe, "get_roles", return_value=[role_name, "Desk User"]),
				patch.object(
					authorization_service,
					"_get_page_baseline_roles",
					return_value={"System Manager", "Compliance Operator", "HR User"},
				),
				patch.object(boot, "_can_read_any", side_effect=lambda dts: "Ashan Monthly Meal Settlement" in dts and role_name == "HR User"),
			):
				self.assertTrue(
					boot._can_view_sidebar_item(
						link("monthly-closing-center"),
						user=f"{role_name.lower()}@example.invalid",
						is_system_manager=False,
						home_route="/desk/Workspaces/Home",
					),
					f"{role_name} must see monthly-closing-center",
				)
				self.assertEqual(
					boot._can_view_sidebar_item(
						link("meal-settlement-workbench"),
						user=f"{role_name.lower()}@example.invalid",
						is_system_manager=False,
						home_route="/desk/Workspaces/Home",
					),
					expected_meal,
				)

		# Accounts Manager sees print-template-studio, NOT permission-center
		with (
			patch.object(authorization_service, "_load_permission_groups_runtime", return_value=[]),
			patch.object(authorization_service, "_get_user_role_profile_names", return_value=set()),
			patch.object(authorization_service.frappe, "get_roles", return_value=["Accounts Manager", "Desk User"]),
			patch.object(authorization_service, "_get_page_baseline_roles", return_value={"System Manager", "Accounts Manager"}),
			patch.object(boot, "_can_read_any", return_value=True),
		):
			self.assertTrue(
				boot._can_view_sidebar_item(
					link("print-template-studio"),
					user="accounts.mgr@example.invalid",
					is_system_manager=False,
					home_route="/desk/Workspaces/Accounting and Finance",
				)
			)
			self.assertFalse(
				boot._can_view_sidebar_item(
					link("permission-center"),
					user="accounts.mgr@example.invalid",
					is_system_manager=False,
					home_route="/desk/Workspaces/Accounting and Finance",
				)
			)

		# System Manager sees permission-center
		self.assertTrue(
			boot._can_view_sidebar_item(
				link("permission-center"),
				user="Administrator",
				is_system_manager=True,
				home_route="/desk/Workspaces/Home",
			)
		)

		# Single-company Accounts User only sees their authorized company's billing workbench
		with (
			patch.object(authorization_service, "_load_permission_groups_runtime", return_value=[]),
			patch.object(authorization_service, "_get_user_role_profile_names", return_value=set()),
			patch.object(authorization_service.frappe, "get_roles", return_value=["Accounts User", "Desk User"]),
			patch.object(
				authorization_service,
				"_get_page_baseline_roles",
				return_value={"Accounts Manager", "Accounts User", "System Manager"},
			),
			patch.object(authorization_service, "get_allowed_companies", return_value={"天津吉众科技有限公司"}),
			patch.object(boot, "_can_read_any", return_value=True),
		):
			self.assertFalse(
				boot._can_view_sidebar_item(
					link("qifu-billing-workbench"),
					user="jz.accounts@example.invalid",
					is_system_manager=False,
					home_route="/desk/Workspaces/Accounting and Finance",
				)
			)
			self.assertTrue(
				boot._can_view_sidebar_item(
					link("jizhong-billing-workbench"),
					user="jz.accounts@example.invalid",
					is_system_manager=False,
					home_route="/desk/Workspaces/Accounting and Finance",
				)
			)
