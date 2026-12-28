# -*- coding: utf-8 -*-
"""Install the unified business sidebar for Frappe 16.62+.

Frappe 16.62 replaced `Workspace Sidebar` with the server-driven `Sidebar` model.
The v16_0 migration merged our sixteen legacy sidebars into a single document,
which dropped the 祺富账单 / 吉众账单 entries and left empty section headers
behind. This patch writes the curated arrangement back.

Idempotent: the rows are compared before writing, so repeated runs are no-ops.
Sidebar documents are app-owned and normally refuse saves outside developer
mode; patches run with `frappe.flags.in_patch`, which is one of the allowed
system write flags.
"""

import frappe

SIDEBAR = "Ashan CN Procurement"
MODULE = "Ashan CN Procurement"

ITEMS = [
    {
        "label": "我的业务",
        "type": "Link",
        "link_type": "Workspace",
        "link_to": "Home",
        "icon": "home",
        "child": 0,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "采购业务流程总览",
        "type": "Link",
        "link_type": "Page",
        "link_to": "procurement-flow-overview",
        "icon": "git-branch",
        "child": 0,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "采购与报销",
        "type": "Section Break",
        "link_type": "DocType",
        "icon": "shopping-cart",
        "child": 0,
        "indent": 1,
        "collapsible": 1,
        "keep_closed": 1,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "物料申请",
        "type": "Link",
        "link_type": "Page",
        "link_to": "material-request-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "采购执行",
        "type": "Link",
        "link_type": "Page",
        "link_to": "procurement-execution-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "收货入库",
        "type": "Link",
        "link_type": "Page",
        "link_to": "material-receipt-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "采购合同",
        "type": "Link",
        "link_type": "Page",
        "link_to": "contract-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "月结补录",
        "type": "Link",
        "link_type": "Page",
        "link_to": "monthly-settlement-picker",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "自办电汇",
        "type": "Link",
        "link_type": "Page",
        "link_to": "wire-transfer-picker",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "整算申请",
        "type": "Link",
        "link_type": "Page",
        "link_to": "reimbursement-picker",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "仓库与库存",
        "type": "Section Break",
        "link_type": "DocType",
        "icon": "package",
        "child": 0,
        "indent": 1,
        "collapsible": 1,
        "keep_closed": 1,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "材料出库工作台",
        "type": "Link",
        "link_type": "Page",
        "link_to": "stock-issue-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "库存收发流水台账",
        "type": "Link",
        "link_type": "Page",
        "link_to": "stock-ledger-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "物料主数据",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Item",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "仓库管理",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Warehouse",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "物料收发",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Stock Entry",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "库存台账明细",
        "type": "Link",
        "link_type": "Report",
        "link_to": "Stock Ledger",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "库存余额",
        "type": "Link",
        "link_type": "Report",
        "link_to": "Stock Balance",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "销售与收款",
        "type": "Section Break",
        "link_type": "DocType",
        "icon": "trending-up",
        "child": 0,
        "indent": 1,
        "collapsible": 1,
        "keep_closed": 1,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "销售订单",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Sales Order",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "销售出库",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Delivery Note",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "销售发票",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Sales Invoice",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "收付款凭证",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Payment Entry",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "客户档案",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Customer",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "财税与结算",
        "type": "Section Break",
        "link_type": "DocType",
        "icon": "credit-card",
        "child": 0,
        "indent": 1,
        "collapsible": 1,
        "keep_closed": 1,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "月度核定中心",
        "type": "Link",
        "link_type": "Page",
        "link_to": "monthly-closing-center",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "税局发票资料库",
        "type": "Link",
        "link_type": "Page",
        "link_to": "tax-invoice-center",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "祺富账单",
        "type": "Link",
        "link_type": "Page",
        "link_to": "qifu-billing-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "吉众账单",
        "type": "Link",
        "link_type": "Page",
        "link_to": "jizhong-billing-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "订餐与工作餐月结",
        "type": "Link",
        "link_type": "Page",
        "link_to": "meal-settlement-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "采购发票",
        "type": "Link",
        "link_type": "Page",
        "link_to": "purchase-invoice-center",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "整算单据",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Reimbursement Request",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "付款凭证",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Payment Entry",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "打印模板中心",
        "type": "Link",
        "link_type": "Page",
        "link_to": "print-template-studio",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "祺富人事薪酬",
        "type": "Section Break",
        "link_type": "DocType",
        "icon": "users",
        "child": 0,
        "indent": 1,
        "collapsible": 1,
        "keep_closed": 1,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "祺富薪酬工作台",
        "type": "Link",
        "link_type": "Page",
        "link_to": "qifu-hr-salary-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "祺富员工薪酬档案",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Ashan Employee Salary Profile",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "祺富人员类型计算规则",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Qifu Employee Type Policy",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "月度出勤记录",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Ashan Monthly Attendance",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "月度薪酬核定",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Ashan Monthly Payroll Settlement",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "社保公积金设置",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Ashan Insurance Setting",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "吉众人事薪酬",
        "type": "Section Break",
        "link_type": "DocType",
        "icon": "user-check",
        "child": 0,
        "indent": 1,
        "collapsible": 1,
        "keep_closed": 1,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "吉众薪酬工作台",
        "type": "Link",
        "link_type": "Page",
        "link_to": "jizhong-hr-salary-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "吉众月度考勤工时",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Jizhong Monthly Attendance",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "吉众月度薪酬核定",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Ashan Monthly Payroll Settlement",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "吉众员工薪资档案",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Jizhong Employee Salary Profile",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "吉众社保公积金设置",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Ashan Insurance Setting",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "吉众人员类型计算规则",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Jizhong Employee Type Policy",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "法定日历与节假日",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Ashan Holiday Calendar",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "物业与租赁",
        "type": "Section Break",
        "link_type": "DocType",
        "icon": "building",
        "child": 0,
        "indent": 1,
        "collapsible": 1,
        "keep_closed": 1,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "水电费月结工作台",
        "type": "Link",
        "link_type": "Page",
        "link_to": "property-settlement-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "房租与物业费工作台",
        "type": "Link",
        "link_type": "Page",
        "link_to": "lease-settlement-workbench",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "租赁物业档案",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Property Lease",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "水电表配置",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Utility Meter",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "月结历史总账",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Property Monthly Settlement",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "车辆与用油",
        "type": "Section Break",
        "link_type": "DocType",
        "icon": "truck",
        "child": 0,
        "indent": 1,
        "collapsible": 1,
        "keep_closed": 1,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "油卡综合台账",
        "type": "Link",
        "link_type": "Page",
        "link_to": "oil-card-ledger",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "高速费月度台账",
        "type": "Link",
        "link_type": "Page",
        "link_to": "vehicle-toll-ledger",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "车辆档案",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Vehicle",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "油卡档案",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Oil Card",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "油卡充值流水",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Oil Card Recharge",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "加油与能耗记录",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Oil Card Refuel Log",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "油票批量录入",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Oil Card Invoice Batch",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "企业合规",
        "type": "Section Break",
        "link_type": "DocType",
        "icon": "shield",
        "child": 0,
        "indent": 1,
        "collapsible": 1,
        "keep_closed": 1,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "环保管理工作台",
        "type": "Link",
        "link_type": "Page",
        "link_to": "environmental-management",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "特种设备管理工作台",
        "type": "Link",
        "link_type": "Page",
        "link_to": "special-equipment-center",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "特种设备档案",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Special Equipment",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "法定检验记录",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Special Equipment Inspection",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "年度检查记录",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Special Equipment Annual Inspection",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "环保事项台账",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Environmental Compliance Item",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "员工证书资质",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Employee Certificate Item",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "普通设备管理",
        "type": "Link",
        "link_type": "DocType",
        "link_to": "Compliance Equipment Item",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "系统管理",
        "type": "Section Break",
        "link_type": "DocType",
        "icon": "lock",
        "child": 0,
        "indent": 1,
        "collapsible": 1,
        "keep_closed": 1,
        "show_arrow": 0,
        "open_in_new_tab": 1
    },
    {
        "label": "权限中心",
        "type": "Link",
        "link_type": "Page",
        "link_to": "permission-center",
        "child": 1,
        "indent": 0,
        "collapsible": 0,
        "keep_closed": 0,
        "show_arrow": 0,
        "open_in_new_tab": 1
    }
]


def _normalised(rows):
    """Return comparable tuples for the rows a sidebar currently holds."""
    out = []
    for row in rows:
        out.append(tuple(row.get(field) for field in (
            "label", "type", "link_type", "link_to", "icon", "child", "indent",
            "collapsible", "keep_closed", "show_arrow", "url", "navigate_to_tab",
            "open_in_new_tab",
        )))
    return out


def execute():
    if not frappe.db.exists("DocType", "Sidebar"):
        return

    if frappe.db.exists("Sidebar", SIDEBAR):
        doc = frappe.get_doc("Sidebar", SIDEBAR)
    else:
        doc = frappe.new_doc("Sidebar")
        doc.title = SIDEBAR
        doc.module = MODULE

    if _normalised(doc.items or []) == _normalised(ITEMS):
        return

    doc.items = []
    for item in ITEMS:
        row = {"doctype": "Sidebar Item"}
        row.update(item)
        doc.append("items", row)

    doc.flags.ignore_links = True
    doc.save()
