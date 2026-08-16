"""Tests for billing rate bulk upload. Skipped when NEMO-billing.rates is not installed."""

from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest import skipUnless

from django.apps import apps
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from NEMO.models import Consumable, Tool, User
from NEMO.tests.test_utilities import login_as

from NEMO_bulk_upload.parse import parse_upload
from NEMO_bulk_upload.registry import get_type
from NEMO_bulk_upload.validate import create_from_check, run_check

BILLING_AVAILABLE = apps.is_installed("NEMO_billing.rates")


def _perm(codename, app_label="bulk_upload"):
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


def _ensure_rate_types():
    from NEMO_bulk_upload.types.rate import register_types

    register_types()


if BILLING_AVAILABLE:
    from NEMO_billing.rates.models import Rate, RateCategory, RateType


@skipUnless(BILLING_AVAILABLE, "NEMO_billing.rates is not installed")
class BulkRateUploadTests(TestCase):
    def setUp(self):
        _ensure_rate_types()
        self.upload_type = get_type("rates")
        self.assertIsNotNone(self.upload_type, "rates upload type should register when billing is installed")

        self.tool_usage, _ = RateType.objects.get_or_create(
            type=RateType.Type.TOOL_USAGE,
            defaults={"category_specific": True, "item_specific": True},
        )
        self.tool_usage.category_specific = True
        self.tool_usage.item_specific = True
        self.tool_usage.save()

        self.consumable_type, _ = RateType.objects.get_or_create(
            type=RateType.Type.CONSUMABLE,
            defaults={"category_specific": False, "item_specific": True},
        )
        self.consumable_type.category_specific = False
        self.consumable_type.item_specific = True
        self.consumable_type.save()

        self.staff_type, _ = RateType.objects.get_or_create(
            type=RateType.Type.STAFF_CHARGE,
            defaults={"category_specific": True, "item_specific": False},
        )
        self.staff_type.category_specific = True
        self.staff_type.item_specific = False
        self.staff_type.save()

        self.local, _ = RateCategory.objects.get_or_create(name="Local", defaults={"code": "LOC"})
        self.industry, _ = RateCategory.objects.get_or_create(name="Industry", defaults={"code": "IND"})

        self.tool = Tool.objects.create(name="AIX200")
        self.consumable = Consumable.objects.create(
            name="Acetone",
            quantity=100,
            reminder_threshold=10,
            reminder_email="stock@example.com",
        )
        self.operator = User.objects.create(
            username="rateadmin",
            first_name="Rate",
            last_name="Admin",
            email="rate@example.com",
            is_staff=True,
        )

    def test_happy_create_tool_usage_rates(self):
        csv = (
            "Rate type,Item,Category,Amount,Effective date,Flat\n"
            "Tool usage,AIX200,Local,55.00,2026-09-01,No\n"
            "Tool usage,AIX200,Industry,150.00,2026-09-01,No\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="rates.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertTrue(check.ok, check.summary_errors())
        created = create_from_check(check)
        self.assertEqual(len(created), 2)
        self.assertEqual(Rate.non_deleted().filter(tool=self.tool, effective_date=date(2026, 9, 1)).count(), 2)
        local_rate = Rate.non_deleted().get(tool=self.tool, category=self.local, effective_date=date(2026, 9, 1))
        self.assertEqual(local_rate.amount, Decimal("55.00"))

    def test_missing_effective_date(self):
        csv = (
            "Rate type,Item,Category,Amount,Effective date\n"
            "Tool usage,AIX200,Local,55.00,\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="rates.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertFalse(check.ok)
        self.assertTrue(any("Effective date" in (i.column or "") for i in check.rows[0].issues))

    def test_unknown_tool(self):
        csv = (
            "Rate type,Item,Category,Amount,Effective date\n"
            "Tool usage,NoSuchTool,Local,55.00,2026-09-01\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="rates.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertFalse(check.ok)
        msgs = " ".join(i.message for i in check.rows[0].issues).lower()
        self.assertIn("could not find a tool", msgs)

    def test_duplicate_fy_row_in_file(self):
        csv = (
            "Rate type,Item,Category,Amount,Effective date\n"
            "Tool usage,AIX200,Local,55.00,2026-09-01\n"
            "Tool usage,AIX200,Local,60.00,2026-09-01\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="rates.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertFalse(check.ok)
        self.assertTrue(any("duplicates row" in i.message.lower() for i in check.rows[1].issues))

    def test_duplicate_existing_db_rate(self):
        Rate.objects.create(
            type=self.tool_usage,
            tool=self.tool,
            category=self.local,
            amount=Decimal("50.00"),
            effective_date=date(2026, 9, 1),
            flat=False,
        )
        csv = (
            "Rate type,Item,Category,Amount,Effective date\n"
            "Tool usage,AIX200,Local,55.00,2026-09-01\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="rates.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertFalse(check.ok)
        msgs = " ".join(i.message for i in check.rows[0].issues).lower()
        self.assertTrue("already exists" in msgs or "overlap" in msgs)

    def test_consumable_must_be_flat(self):
        csv = (
            "Rate type,Item,Category,Amount,Effective date,Flat\n"
            "Consumable/Supply,Acetone,,33.00,2026-09-01,No\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="rates.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertFalse(check.ok)
        msgs = " ".join(i.message for i in check.rows[0].issues).lower()
        self.assertIn("flat", msgs)

    def test_consumable_flat_ok(self):
        csv = (
            "Rate type,Item,Amount,Effective date,Flat\n"
            "CONSUMABLE,Acetone,33.00,2026-09-01,Yes\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="rates.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertTrue(check.ok, check.summary_errors())
        created = create_from_check(check)
        self.assertEqual(len(created), 1)
        self.assertTrue(created[0].flat)
        self.assertEqual(created[0].consumable_id, self.consumable.pk)

    def test_staff_charge_no_item(self):
        csv = (
            "Rate type,Item,Category,Amount,Effective date,Flat\n"
            "Staff charge,,Local,100.00,2026-09-01,No\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="rates.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertTrue(check.ok, check.summary_errors())
        created = create_from_check(check)
        self.assertEqual(len(created), 1)
        self.assertIsNone(created[0].tool_id)
        self.assertEqual(created[0].category_id, self.local.pk)

    def test_staff_charge_rejects_item(self):
        csv = (
            "Rate type,Item,Category,Amount,Effective date\n"
            "Staff charge,AIX200,Local,100.00,2026-09-01\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="rates.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertFalse(check.ok)
        msgs = " ".join(i.message for i in check.rows[0].issues).lower()
        self.assertIn("staff charge", msgs)


@skipUnless(BILLING_AVAILABLE, "NEMO_billing.rates is not installed")
class BulkRateUploadViewTests(TestCase):
    def setUp(self):
        _ensure_rate_types()
        self.client = Client()
        self.tool_usage, _ = RateType.objects.get_or_create(
            type=RateType.Type.TOOL_USAGE,
            defaults={"category_specific": True, "item_specific": True},
        )
        self.tool_usage.category_specific = True
        self.tool_usage.item_specific = True
        self.tool_usage.save()
        self.local, _ = RateCategory.objects.get_or_create(name="Local")
        self.tool = Tool.objects.create(name="AIX200")
        self.user = User.objects.create(
            username="ratestaffer",
            first_name="Rate",
            last_name="Staff",
            email="rs@example.com",
            is_staff=True,
        )
        self.user.user_permissions.add(_perm("use_bulk_upload"))
        self.user.user_permissions.add(
            Permission.objects.get(content_type__app_label="rates", codename="add_rate")
        )
        login_as(self.client, self.user)

    def test_picker_shows_rates(self):
        resp = self.client.get(reverse("bulk_upload"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Billing rates")

    def test_check_create_flow(self):
        csv = (
            "Rate type,Item,Category,Amount,Effective date\n"
            "Tool usage,AIX200,Local,55.00,2026-09-01\n"
        ).encode()
        uploaded = SimpleUploadedFile("r.csv", csv, content_type="text/csv")
        resp = self.client.post(
            reverse("bulk_upload_type", args=["rates"]),
            {"action": "check", "file": uploaded},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "No errors")
        resp = self.client.post(
            reverse("bulk_upload_type", args=["rates"]),
            {"action": "create"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Created 1 billing rate")
        self.assertEqual(Rate.non_deleted().count(), 1)

    def test_template_download(self):
        resp = self.client.get(reverse("bulk_upload_template_xlsx", args=["rates"]))
        self.assertEqual(resp.status_code, 200)
        from openpyxl import load_workbook

        wb = load_workbook(BytesIO(resp.content))
        headers = [c.value for c in next(wb.active.iter_rows(min_row=1, max_row=1))]
        self.assertIn("Rate type", headers)
        self.assertIn("Effective date", headers)
        self.assertNotIn("Username", headers)
