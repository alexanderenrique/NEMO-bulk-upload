from datetime import datetime
from io import BytesIO
from pathlib import Path

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils.timezone import get_current_timezone, make_aware

from NEMO.models import Account, Project, Tool, UsageEvent, User
from NEMO.tests.test_utilities import login_as

from NEMO_bulk_upload.excel import build_errors_xlsx
from NEMO_bulk_upload.models import BulkUploadLog
from NEMO_bulk_upload.parse import parse_upload
from NEMO_bulk_upload.registry import get_type
from NEMO_bulk_upload.resolve import parse_datetime, resolve_project, resolve_tool, resolve_user
from NEMO_bulk_upload.tests.make_fixture import build_ebpg_shaped_fixture
from NEMO_bulk_upload.types.usage_event import register_types
from NEMO_bulk_upload.validate import create_from_check, run_check

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "ebpg_cancellations_shaped.xlsx"


def _perm(codename, app_label="bulk_upload"):
    return Permission.objects.get(content_type__app_label=app_label, codename=codename)


class BulkUploadResolveTests(TestCase):
    def setUp(self):
        register_types()
        self.account = Account.objects.create(name="Acct A")
        self.project = Project.objects.create(
            name="Project Alpha", application_identifier="1-AAA-111", account=self.account
        )
        self.user = User.objects.create(
            username="alice", first_name="Alice", last_name="Example", email="alice@example.com"
        )
        self.user.projects.add(self.project)
        self.tool = Tool.objects.create(name="EBPG Late Cancel")

    def test_resolve_user_exact(self):
        r = resolve_user("ALICE")
        self.assertIsNone(r.error)
        self.assertEqual(r.value.username, "alice")

    def test_resolve_user_missing(self):
        r = resolve_user("nobody")
        self.assertIn("could not find a user", r.error.lower())

    def test_resolve_tool_missing_and_duplicate(self):
        r = resolve_tool("Missing Tool")
        self.assertIn("could not find a tool", r.error.lower())
        # Simulate duplicate names (DB uniqueness normally prevents this)
        from unittest.mock import patch

        with patch("NEMO.models.Tool.objects.filter") as mock_filter:
            mock_filter.return_value = [self.tool, self.tool]
            r2 = resolve_tool("EBPG Late Cancel")
            self.assertIn("more than one tool", r2.error.lower())

    def test_resolve_project_by_pta_then_name(self):
        r = resolve_project("1-AAA-111")
        self.assertEqual(r.value.pk, self.project.pk)
        r2 = resolve_project("Project Alpha")
        self.assertEqual(r2.value.pk, self.project.pk)

    def test_resolve_project_default_first_active(self):
        r = resolve_project("", user=self.user, allow_default=True)
        self.assertIsNone(r.error)
        self.assertIsNotNone(r.warning)
        self.assertEqual(r.value.pk, self.project.pk)
        self.assertIn("1-AAA-111", r.warning)

    def test_resolve_project_no_active(self):
        lonely = User.objects.create(username="lonely", first_name="L", last_name="O", email="l@e.com")
        r = resolve_project(None, user=lonely, allow_default=True)
        self.assertIn("no active project", r.error.lower())

    def test_parse_datetime_iso_and_serial(self):
        r = parse_datetime("2026-08-10 15:30:00")
        self.assertIsNone(r.error)
        self.assertEqual(r.value.year, 2026)
        serial = (datetime(2026, 8, 3, 22, 45) - datetime(1899, 12, 30)).total_seconds() / 86400.0
        r2 = parse_datetime(serial)
        self.assertIsNone(r2.error)
        self.assertEqual(r2.value.hour, 22)
        self.assertEqual(r2.value.minute, 45)

    def test_parse_datetime_naive_uses_django_time_zone(self):
        from django.conf import settings

        r = parse_datetime("2026-01-15 15:30:00")
        self.assertIsNone(r.error)
        self.assertEqual(str(r.value.tzinfo), settings.TIME_ZONE)


class BulkUploadParseCheckTests(TestCase):
    def setUp(self):
        register_types()
        self.upload_type = get_type("usage_events")
        self.account = Account.objects.create(name="Acct A")
        self.project = Project.objects.create(
            name="Project Alpha", application_identifier="1-AAA-111", account=self.account
        )
        self.alice = User.objects.create(
            username="alice", first_name="Alice", last_name="Example", email="alice@example.com"
        )
        self.bob = User.objects.create(
            username="bob", first_name="Bob", last_name="Example", email="bob@example.com"
        )
        self.alice.projects.add(self.project)
        self.bob.projects.add(self.project)
        self.tool = Tool.objects.create(name="EBPG Late Cancel")
        self.operator = User.objects.create(
            username="adminop", first_name="Admin", last_name="Op", email="op@example.com", is_staff=True
        )
        build_ebpg_shaped_fixture(FIXTURE)

    def test_parse_ebpg_shaped_file(self):
        data = FIXTURE.read_bytes()
        parse = parse_upload(BytesIO(data), self.upload_type, filename="ebpg.xlsx")
        self.assertEqual(parse.sheet_name, "EBPG Cancellations")
        self.assertFalse(any("id column" in e.lower() for e in parse.errors))
        # Extra columns warned
        warns = " ".join(parse.warnings)
        self.assertIn("Name", warns)
        self.assertIn("Charge check", warns)
        self.assertIn("Project / PTA", warns)
        self.assertGreaterEqual(len(parse.rows), 5)

    def test_reject_id_column(self):
        csv = b"id,Username,Tool name,Start,End\n1,alice,EBPG Late Cancel,2026-08-10 15:30:00,2026-08-10 16:00:00\n"
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="bad.csv")
        self.assertTrue(any("id column" in e.lower() for e in parse.errors))

    def test_check_defaults_pta_and_flags_junk_rows(self):
        data = FIXTURE.read_bytes()
        parse = parse_upload(BytesIO(data), self.upload_type, filename="ebpg.xlsx")
        check = run_check(parse, self.upload_type, operator=self.operator)
        # Extra column warnings at file level
        self.assertTrue(any("Name" in w for w in check.file_warnings))
        # Rows for alice/bob should default PTA with warning
        good_rows = [r for r in check.rows if r.raw.get("User") in ("alice", "bob")]
        self.assertTrue(good_rows)
        for r in good_rows:
            self.assertFalse(r.has_errors, msg=r.issues)
            self.assertTrue(any(i.level == "warning" and "first project" in i.message for i in r.issues))
            self.assertEqual(r.preview.get("Project / PTA"), "1-AAA-111")
        # Junk August rows
        junk = [r for r in check.rows if r.raw.get("Tool") == "August"]
        self.assertEqual(len(junk), 2)
        for r in junk:
            self.assertTrue(r.has_errors)
            msgs = " ".join(i.message for i in r.issues)
            self.assertTrue("August" in msgs or "empty" in msgs.lower())

    def test_errors_xlsx_highlights_warnings_yellow_and_errors_red(self):
        data = FIXTURE.read_bytes()
        parse = parse_upload(BytesIO(data), self.upload_type, filename="ebpg.xlsx")
        check = run_check(parse, self.upload_type, operator=self.operator)
        from openpyxl import load_workbook

        wb = load_workbook(BytesIO(build_errors_xlsx(check)))
        ws = wb.active
        headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
        name_idx = headers.index("Name") + 1
        tool_idx = headers.index("Tool") + 1
        self.assertEqual(ws.cell(row=1, column=name_idx).fill.start_color.rgb[-6:].upper(), "FFF2CC")
        # Extra column cells stay yellow
        self.assertEqual(ws.cell(row=2, column=name_idx).fill.start_color.rgb[-6:].upper(), "FFF2CC")
        # Junk Tool=August rows are errors (red)
        found_red = False
        for row in ws.iter_rows(min_row=2, max_col=tool_idx, max_row=ws.max_row):
            cell = row[tool_idx - 1]
            if cell.value == "August":
                self.assertEqual(cell.fill.start_color.rgb[-6:].upper(), "FFC7CE")
                found_red = True
        self.assertTrue(found_red)

    def test_explicit_pta_overrides_default(self):
        other = Project.objects.create(
            name="Project Beta", application_identifier="2-BBB-222", account=self.account
        )
        self.alice.projects.add(other)
        csv = (
            "Tool,User,Project / PTA,Start,End\n"
            "EBPG Late Cancel,alice,2-BBB-222,2026-08-10 10:00:00,2026-08-10 11:00:00\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="x.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertEqual(check.error_count, 0)
        self.assertEqual(check.rows[0].preview.get("Project / PTA"), "2-BBB-222")
        self.assertFalse(any("first project" in i.message for i in check.rows[0].issues))

    def test_blank_end_is_error(self):
        csv = (
            "Tool,User,Start,End\n"
            "EBPG Late Cancel,alice,2026-08-10 10:00:00,\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="x.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertTrue(check.rows[0].has_errors)
        self.assertTrue(any(i.column == "End" for i in check.rows[0].issues))

    def test_create_atomic_success(self):
        csv = (
            "Tool,User,Start,End,Note\n"
            "EBPG Late Cancel,alice,2026-08-10 10:00:00,2026-08-10 10:30:00,test note\n"
            "EBPG Late Cancel,bob,2026-08-10 11:00:00,2026-08-10 11:30:00,test note 2\n"
        ).encode()
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="ok.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertTrue(check.ok, check.summary_errors())
        created = create_from_check(check)
        self.assertEqual(len(created), 2)
        self.assertEqual(UsageEvent.objects.count(), 2)

    def test_failed_check_cannot_create(self):
        csv = b"Tool,User,Start,End\nAugust,,2026-08-10 10:00:00,2026-08-10 11:00:00\n"
        parse = parse_upload(BytesIO(csv), self.upload_type, filename="bad.csv")
        check = run_check(parse, self.upload_type, operator=self.operator)
        self.assertFalse(check.ok)
        with self.assertRaises(ValueError):
            create_from_check(check)


class BulkUploadViewTests(TestCase):
    def setUp(self):
        register_types()
        self.client = Client()
        self.account = Account.objects.create(name="Acct A")
        self.project = Project.objects.create(
            name="Project Alpha", application_identifier="1-AAA-111", account=self.account
        )
        self.user = User.objects.create(
            username="staffer",
            first_name="Staff",
            last_name="Er",
            email="s@example.com",
            is_staff=True,
        )
        self.user.projects.add(self.project)
        self.tool = Tool.objects.create(name="EBPG Late Cancel")
        # Grant permissions
        self.user.user_permissions.add(_perm("use_bulk_upload"))
        self.user.user_permissions.add(
            Permission.objects.get(content_type__app_label="NEMO", codename="add_usageevent")
        )
        login_as(self.client, self.user)

    def test_permission_required(self):
        other = User.objects.create(username="noperm", first_name="N", last_name="P", email="n@e.com")
        login_as(self.client, other)
        resp = self.client.get(reverse("bulk_upload"))
        self.assertEqual(resp.status_code, 403)

    def test_picker_and_check_create_flow(self):
        resp = self.client.get(reverse("bulk_upload"))
        self.assertEqual(resp.status_code, 200)
        resp = self.client.get(reverse("bulk_upload_type", args=["usage_events"]))
        self.assertEqual(resp.status_code, 200)
        csv = (
            "Tool,User,Start,End\n"
            f"EBPG Late Cancel,{self.user.username},2026-08-12 09:00:00,2026-08-12 09:15:00\n"
        ).encode()
        uploaded = SimpleUploadedFile("u.csv", csv, content_type="text/csv")
        resp = self.client.post(
            reverse("bulk_upload_type", args=["usage_events"]),
            {"action": "check", "file": uploaded},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "No errors")
        self.assertTrue(BulkUploadLog.objects.filter(outcome="checked").exists())
        resp = self.client.post(
            reverse("bulk_upload_type", args=["usage_events"]),
            {"action": "create"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Created 1 tool usage")
        self.assertEqual(UsageEvent.objects.count(), 1)
        self.assertTrue(BulkUploadLog.objects.filter(outcome="created").exists())

    def test_template_download(self):
        resp = self.client.get(reverse("bulk_upload_template_xlsx", args=["usage_events"]))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("spreadsheetml", resp["Content-Type"])
        from openpyxl import load_workbook

        wb = load_workbook(BytesIO(resp.content))
        self.assertEqual(wb.sheetnames, ["Data"])
