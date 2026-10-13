"""Background (prepared) reports: starting a stored run when there is none, and telling the client.

Stored runs are inserted without their hooks, so no real report job is queued, and are rolled
back after each test. Queuing the MCP's own job is patched out, and so is Frappe's check of Link
filter values, which needs a real report (test_mcp runs it for real).
"""

from unittest.mock import patch

import frappe
from frappe.core.doctype.prepared_report.prepared_report import process_filters_for_prepared_report
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime

from rtcamp_mcp.mcp.reports import (
    PREPARE_JOB,
    ReportCall,
    _prepare_job_id,
    get_report_runs,
    get_stored_run_filters,
    prepare_stored_run,
    read_stored_run,
    start_stored_run,
)
from rtcamp_mcp.utils.contants import MAX_QUEUED_REPORT_RUNS

REPORT = "rtcamp_mcp test report"
FILTERS = {"company": "rtCamp"}


LINK_FILTERS = [{"fieldname": "company", "fieldtype": "Link", "options": "Company"}]


def report_call(filters: dict | None = FILTERS) -> ReportCall:
    return ReportCall(REPORT, True, dict(filters or {}), filters or None, False, LINK_FILTERS)


def stored_run(status: str, filters: dict | None = FILTERS, owner: str = "Administrator", error=None) -> str:
    run = frappe.get_doc(
        {
            "doctype": "Prepared Report",
            "report_name": REPORT,
            "filters": process_filters_for_prepared_report(filters or None),
            "status": status,
            "error_message": error,
        }
    )
    run.name = frappe.generate_hash(length=12)
    run.owner, run.creation, run.modified = owner, now_datetime(), now_datetime()
    run.db_insert()
    return run.name


class TestBackgroundReports(IntegrationTestCase):
    def setUp(self):
        enqueue = patch("rtcamp_mcp.mcp.reports.frappe.enqueue")
        self.enqueue = enqueue.start()
        self.addCleanup(enqueue.stop)
        job_waiting = patch("rtcamp_mcp.mcp.reports.is_job_enqueued", return_value=False)
        self.job_waiting = job_waiting.start()
        self.addCleanup(job_waiting.stop)
        check_link_filters = patch("rtcamp_mcp.mcp.reports.validate_filters_permissions")
        self.check_link_filters = check_link_filters.start()
        self.addCleanup(check_link_filters.stop)
        self.addCleanup(frappe.db.rollback)

    def test_link_filter_values_are_checked_before_anything_else(self):
        # As query_report.run checks them, with the filters the run is started with.
        start_stored_run(report_call())
        self.check_link_filters.assert_called_once_with(REPORT, FILTERS, "Administrator", LINK_FILTERS)

        self.check_link_filters.side_effect = frappe.ValidationError("You do not have permission to access Company")
        stored_run("Error")
        with self.assertRaises(frappe.ValidationError):
            start_stored_run(report_call(), refresh=True)
        self.enqueue.assert_called_once()  # only the first call queued a run

    def test_a_run_is_queued_when_there_is_none(self):
        result = start_stored_run(report_call())

        self.assertEqual(result["status"], "queued")
        self.assertIn("wait", result["message"])
        self.enqueue.assert_called_once_with(
            PREPARE_JOB,
            queue="short",
            job_id=_prepare_job_id(REPORT, FILTERS),
            deduplicate=True,
            report_name=REPORT,
            filters=FILTERS,
        )

    def test_the_job_is_queued_once_per_user_report_and_filters(self):
        self.assertEqual(_prepare_job_id(REPORT, {"b": 1, "a": 2}), _prepare_job_id(REPORT, {"a": 2, "b": 1}))
        self.assertNotEqual(_prepare_job_id(REPORT, FILTERS), _prepare_job_id(REPORT, {"company": "Other"}))
        administrators = _prepare_job_id(REPORT, FILTERS)
        with patch.dict(frappe.local.session, {"user": "someone@example.com"}):
            self.assertNotEqual(_prepare_job_id(REPORT, FILTERS), administrators)

    def test_a_run_on_its_way_is_reported_instead_of_queued_again(self):
        for status in ("Queued", "Started"):
            run = stored_run(status)
            result = start_stored_run(report_call())
            self.assertEqual((result["status"], result["stored_run"]), ("preparing", run), status)
            frappe.db.delete("Prepared Report", run)
        self.enqueue.assert_not_called()

    def test_a_job_still_waiting_to_start_the_run_counts_as_on_its_way(self):
        self.job_waiting.return_value = True

        result = start_stored_run(report_call())
        self.assertEqual(result["status"], "preparing")
        self.assertNotIn("stored_run", result)
        self.job_waiting.assert_called_with(_prepare_job_id(REPORT, FILTERS))
        self.enqueue.assert_not_called()

    def test_a_failed_run_is_reported_and_retried_with_refresh(self):
        run = stored_run("Error", error="Query timed out")

        result = start_stored_run(report_call())
        self.assertEqual((result["status"], result["stored_run"], result["error"]), ("failed", run, "Query timed out"))
        self.enqueue.assert_not_called()

        self.assertEqual(start_stored_run(report_call(), refresh=True)["status"], "queued")

    def test_refresh_starts_a_new_run_even_when_one_is_stored(self):
        stored_run("Completed")
        self.assertEqual(start_stored_run(report_call(), refresh=True)["status"], "queued")

    def test_each_user_may_have_only_a_few_runs_on_their_way(self):
        for n in range(MAX_QUEUED_REPORT_RUNS):
            stored_run("Queued", filters={"n": n})

        result = start_stored_run(report_call())
        self.assertEqual(result["status"], "busy")
        self.enqueue.assert_not_called()

    def test_other_users_runs_do_not_count(self):
        for n in range(MAX_QUEUED_REPORT_RUNS):
            stored_run("Queued", filters={"n": n}, owner="someone@example.com")
        stored_run("Queued", owner="someone@example.com")

        self.assertEqual(start_stored_run(report_call())["status"], "queued")

    def test_only_the_users_own_runs_are_listed(self):
        own = stored_run("Completed")
        stored_run("Completed", owner="someone@example.com")

        runs = get_report_runs(REPORT, 20)
        self.assertEqual([run["run"] for run in runs], [own])
        self.assertEqual(runs[0]["filters"], FILTERS)

    def test_only_the_users_own_runs_can_be_read(self):
        self.assertEqual(get_stored_run_filters(REPORT, stored_run("Completed")), FILTERS)

        someone_elses = stored_run("Completed", owner="someone@example.com")
        with self.assertRaisesRegex(frappe.DoesNotExistError, "not one of your runs"):
            get_stored_run_filters(REPORT, someone_elses)
        with self.assertRaisesRegex(frappe.DoesNotExistError, "not one of your runs"):
            get_stored_run_filters(REPORT, "missing")  # refused the same way

    def test_a_run_started_without_filters_reads_as_no_filters(self):
        run = stored_run("Completed", filters=None)
        self.assertEqual(frappe.db.get_value("Prepared Report", run, "filters"), "null")  # as Frappe stores it
        self.assertEqual(get_stored_run_filters(REPORT, run), {})
        self.assertEqual(get_report_runs(REPORT, 20)[0]["filters"], {})

        # Reading it runs the report on the stored run alone.
        with (
            patch("rtcamp_mcp.mcp.reports.get_permitted_report", return_value=frappe._dict(prepared_report=1)),
            patch("rtcamp_mcp.mcp.reports.get_report_filters", return_value=([], False)),
            patch("rtcamp_mcp.mcp.reports.run_query_report", return_value={"result": []}) as run_query_report,
        ):
            applied, _data = read_stored_run(REPORT, None, run)
        self.assertEqual(applied, {})
        self.assertEqual(run_query_report.call_args.kwargs["filters"], {"prepared_report_name": run})

    def test_the_job_starts_a_run_unless_one_is_on_its_way(self):
        with patch("rtcamp_mcp.mcp.reports.make_prepared_report") as make_prepared_report:
            prepare_stored_run(REPORT, FILTERS)
            make_prepared_report.assert_called_once_with(REPORT, FILTERS)

            stored_run("Queued")
            prepare_stored_run(REPORT, FILTERS)
            make_prepared_report.assert_called_once()
