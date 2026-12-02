import json

from frappe import (
    DoesNotExistError,
    _,
    _dict,
    db,
    enqueue,
    get_all,
    get_doc,
    get_roles,
    get_value,
    log_error,
    only_for,
    sendmail,
    session,
    throw,
    whitelist,
)
from frappe.utils.data import add_days, getdate

from next_pms.api.utils import error_logger
from next_pms.resource_management.api.utils.query import get_employee_leaves
from next_pms.timesheet.doc_events.timesheet import flush_cache, publish_timesheet_update

from . import filter_employees
from .employee import get_employee_daily_working_norm, get_employee_working_hours
from .timesheet import get_timesheet_state
from .utils import employee_has_higher_access, get_holidays, get_week_dates

TEAM_PORTAL_ROLES = [
    "Timesheet Manager",
    "Timesheet User",
    "Projects Manager",
    "Team Lead",
    "System Manager",
]


@whitelist()
@error_logger
def get_compact_view_data(
    date: str,
    max_week: int = 2,
    employee_name: str | None = None,
    employee_ids: list[str] | str | None = None,
    department: str | None = None,
    project: str | None = None,
    user_group: str | None = None,
    page_length: int = 10,
    start: int = 0,
    status_filter: list | str | None = None,
    status: list | str | None = None,
    reports_to: str | None = None,
    designation: str | None = None,
    customer: str | None = None,
    project_type: str | None = None,
    task: str | None = None,
    by_pass_access_check: bool = False,
):
    if not by_pass_access_check:
        only_for(TEAM_PORTAL_ROLES, message=True)

    dates = []
    data = {}
    if status_filter and isinstance(status_filter, str):
        status_filter = json.loads(status_filter)

    for i in range(max_week):
        week = get_week_dates(date=date)
        dates.append(week)
        date = add_days(getdate(week["start_date"]), -1)

    dates.reverse()
    res = {"dates": dates}

    employees, total_count = filter_employee_by_timesheet_status(
        employee_name=employee_name,
        department=department,
        project=project,
        user_group=user_group,
        page_length=page_length,
        start=start,
        reports_to=reports_to,
        status=status,
        timesheet_status=status_filter,
        employee_ids=employee_ids,
        designation=designation,
        customer=customer,
        project_type=project_type,
        task=task,
        start_date=dates[0].get("start_date"),
        end_date=dates[-1].get("end_date"),
    )
    employee_names = [employee.name for employee in employees]

    # Get all the timesheet between the date range for the employees
    timesheet_data = get_all(
        "Timesheet",
        filters={
            "employee": ["in", employee_names],
            "start_date": [">=", dates[0].get("start_date")],
            "end_date": ["<=", dates[-1].get("end_date")],
            "docstatus": ["!=", 2],
        },
        fields=[
            "employee",
            "start_date",
            "end_date",
            "total_hours",
            "note",
            "custom_approval_status",
        ],
    )

    #  Group the timesheet data by employee in the dictionary
    timesheet_map = {}
    for ts in timesheet_data:
        if ts.employee not in timesheet_map:
            timesheet_map[ts.employee] = []
        timesheet_map[ts.employee].append(ts)

    for employee in employees:
        working_hours = get_employee_working_hours(employee.name)
        daily_working_hours = get_employee_daily_working_norm(employee.name)
        local_data = {**employee, **working_hours}
        employee_timesheets = timesheet_map.get(employee.name, [])

        status = get_timesheet_state(
            employee=employee.name,
            start_date=dates[0].get("start_date"),
            end_date=dates[-1].get("end_date"),
        )
        local_data["status"] = status
        local_data["data"] = []

        leaves = get_employee_leaves(
            start_date=add_days(dates[0].get("start_date"), -max_week * 7),
            end_date=add_days(dates[-1].get("end_date"), max_week * 7),
            employee=employee.name,
        ) or []
        holidays = get_holidays(employee.name, dates[0].get("start_date"), dates[-1].get("end_date")) or []

        for date_info in dates:
            for date in date_info.get("dates"):
                hour = 0
                on_leave = False

                for leave in leaves:
                    if leave["from_date"] <= date <= leave["to_date"]:
                        if leave.get("half_day") and leave.get("half_day_date") == date:
                            hour += daily_working_hours / 2
                        else:
                            hour += daily_working_hours
                        on_leave = True

                for holiday in holidays:
                    if date == holiday.holiday_date:
                        if not holiday.weekly_off:
                            hour = daily_working_hours
                        else:
                            hour = 0
                        on_leave = False
                total_hours = 0
                notes = ""
                for ts in employee_timesheets:
                    if ts.start_date == date and ts.end_date == date:
                        total_hours += ts.get("total_hours")
                        notes += ts.get("note", "")
                hour += total_hours

                local_data["data"].append(
                    {
                        "date": date,
                        "hour": hour,
                        "is_leave": on_leave,
                        "note": notes.replace("<br>", "\n"),
                    }
                )

        data[employee.name] = local_data

    res["data"] = data
    res["total_count"] = total_count
    res["has_more"] = int(start) + int(page_length) < total_count

    return res


def _view_only_scoped() -> bool:
    """A user without a team-wide role who is a View-only Manager: limited to their assigned employees."""
    from . import TEAM_WIDE_ROLES
    from .employee import get_employee_from_user
    from .utils import get_view_only_employees

    if session.user == "Administrator" or set(get_roles()).intersection(TEAM_WIDE_ROLES):
        return False
    return bool(get_view_only_employees(get_employee_from_user()))


def _employees_for_daily_chart(
    start_date,
    end_date,
    employee_name=None,
    department=None,
    project=None,
    user_group=None,
    status_filter=None,
    reports_to=None,
    status=None,
    designation=None,
    customer=None,
    project_type=None,
    task=None,
):
    """Employees matching the Team filters, without the table's page limit."""
    if status_filter and isinstance(status_filter, str):
        status_filter = json.loads(status_filter)

    employees, _count = filter_employees(
        employee_name=employee_name,
        department=department,
        project=project,
        user_group=user_group,
        page_length=0,
        start=0,
        reports_to=reports_to,
        status=status,
        designation=designation,
        customer=customer,
        project_type=project_type,
        task=task,
        # Company-wide, except for users scoped to the employees assigned to them (view-only).
        ignore_permissions=not _view_only_scoped(),
    )
    if not status_filter or not employees:
        return employees

    matched = set(
        get_all(
            "Timesheet",
            filters={
                "start_date": [">=", getdate(start_date)],
                "end_date": ["<=", getdate(end_date)],
                "custom_weekly_approval_status": ["in", status_filter],
                "docstatus": ["!=", 2],
            },
            pluck="employee",
            limit_page_length=0,
        )
    )
    return [employee for employee in employees if employee.name in matched]


@whitelist()
@error_logger
def get_daily_hours_chart(
    date: str,
    employee_name: str | None = None,
    department: str | None = None,
    project: str | None = None,
    user_group: str | None = None,
    status_filter: list | str | None = None,
    reports_to: str | None = None,
    status: list | str | None = None,
    designation: str | None = None,
    customer: str | None = None,
    project_type: str | None = None,
    task: str | None = None,
):
    """Daily logged hours for the selected week.

    With no employee filter this is the company total for each day.
    With an employee filter it is that person's daily hours (or each match, when the name matches more than one).
    """
    only_for(TEAM_PORTAL_ROLES, message=True)

    week = get_week_dates(date=date)
    dates = [str(getdate(day)) for day in week.get("dates") or []]
    labels = [getdate(day).strftime("%a %d") for day in dates]
    date_index = {day: index for index, day in enumerate(dates)}

    employees = _employees_for_daily_chart(
        start_date=week.get("start_date"),
        end_date=week.get("end_date"),
        employee_name=employee_name,
        department=department,
        project=project,
        user_group=user_group,
        status_filter=status_filter,
        reports_to=reports_to,
        status=status,
        designation=designation,
        customer=customer,
        project_type=project_type,
        task=task,
    )
    employee_names = [employee.name for employee in employees]
    focused = bool((employee_name or "").strip())

    buckets = {name: [0.0] * len(dates) for name in employee_names}
    if employee_names and dates:
        timesheets = get_all(
            "Timesheet",
            filters={
                "employee": ["in", employee_names],
                "start_date": [">=", getdate(dates[0])],
                "end_date": ["<=", getdate(dates[-1])],
                "docstatus": ["!=", 2],
            },
            fields=["employee", "start_date", "end_date", "total_hours"],
            limit_page_length=0,
        )
        for timesheet in timesheets:
            if getdate(timesheet.start_date) != getdate(timesheet.end_date):
                continue
            index = date_index.get(str(getdate(timesheet.start_date)))
            if index is None or timesheet.employee not in buckets:
                continue
            buckets[timesheet.employee][index] += float(timesheet.total_hours or 0)

    series = []
    expected = None
    if focused:
        ranked = sorted(
            employees,
            key=lambda employee: sum(buckets.get(employee.name, [])),
            reverse=True,
        )
        shown = ranked[:25]
        for employee in shown:
            hours = [round(hour, 2) for hour in buckets.get(employee.name, [])]
            series.append({"name": employee.employee_name or employee.name, "employee": employee.name, "hours": hours})
        if len(shown) == 1:
            norm = float(get_employee_daily_working_norm(shown[0].name) or 0)
            expected = [0 if getdate(day).weekday() >= 5 else round(norm, 2) for day in dates]
        title = series[0]["name"] if len(series) == 1 else "Selected employees"
        mode = "employee"
    else:
        totals = [0.0] * len(dates)
        for hours in buckets.values():
            for index, hour in enumerate(hours):
                totals[index] += hour
        series.append({"name": "Logged hours", "hours": [round(hour, 2) for hour in totals]})
        title = "Company daily hours"
        mode = "company"

    total_hours = round(sum(sum(item["hours"]) for item in series), 2)
    return {
        "mode": mode,
        "title": title,
        "week_label": week.get("key"),
        "dates": dates,
        "labels": labels,
        "series": series,
        "expected": expected,
        "employee_count": len(employees),
        "shown_count": len(series) if focused else len(employees),
        "truncated": focused and len(employees) > len(series),
        "total_hours": total_hours,
    }


def _assert_may_approve(employee: str, timesheets: list) -> None:
    """Line managers and HR approve; view-only managers and other approvers' sheets are refused."""
    import frappe

    from .employee import get_employee_from_user
    from .utils import APPROVAL_ADMIN_ROLES, is_view_only_for

    if session.user == "Administrator" or set(frappe.get_roles()).intersection(APPROVAL_ADMIN_ROLES):
        return
    actor = get_employee_from_user()
    if is_view_only_for(employee, actor):
        throw(_("You have view-only access to this employee's timesheets."), exc=frappe.PermissionError)
    if any(row.get("custom_timesheet_approver") and row.custom_timesheet_approver != actor for row in timesheets):
        throw(_("This timesheet is assigned to another Line Manager."), exc=frappe.PermissionError)


@whitelist(methods=["POST"])
@error_logger
def approve_or_reject_timesheet(employee: str, status: str, dates: list[str] | None = None, note: str = ""):
    only_for(["Timesheet Approver", "HR Manager", "HR User"], message=True)
    from next_pms.timesheet.utils.rejection import require_rejection_comment

    require_rejection_comment(status, note)
    if not dates:
        return throw(_("Please select the dates to approve or reject the timesheet."))
    current_week = get_week_dates(dates[0])
    timesheets = get_all(
        "Timesheet",
        {
            "employee": employee,
            "start_date": [">=", current_week.get("start_date")],
            "end_date": ["<=", current_week.get("end_date")],
            "docstatus": ["=", 0],
        },
        ["name", "start_date", "employee", "custom_timesheet_approver"],
    )
    if not timesheets:
        return throw(
            _("No timesheet found for the given date range."),
            exc=DoesNotExistError,
        )
    _assert_may_approve(employee, [row for row in timesheets if str(row.start_date) in dates])
    for timesheet in timesheets:
        if str(timesheet.start_date) not in dates:
            continue
        db.set_value("Timesheet", timesheet.name, "custom_approval_status", "Processing Timesheet")
        db.set_value("Timesheet", timesheet.name, "custom_weekly_approval_status", "Processing Timesheet")
    doc = _dict(
        {
            "employee": employee,
            "start_date": current_week.get("start_date"),
        }
    )
    db.commit()  # nosemgrep Need to do as we need to publish status changes.
    flush_cache(doc)
    publish_timesheet_update(employee=employee, start_date=current_week.get("start_date"))
    enqueue(
        _approve_or_reject_timesheet,
        status=status,
        employee=employee,
        dates=dates,
        timesheets=timesheets,
        enqueue_after_commit=True,
        queue="long",
        note=note,
        job_name=f"Timesheet Approval for {employee} - {status}",
        at_front=True,
    )

    return _(
        "Timesheet approval or rejection has been queued for processing. Please do not make any changes to it. You may continue with other tasks."
    )


def filter_employee_by_timesheet_status(
    employee_name=None,
    employee_ids: list[str] | str | None = None,
    department=None,
    project=None,
    page_length=10,
    start=0,
    user_group=None,
    timesheet_status=None,
    reports_to: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    status=None,
    designation=None,
    customer=None,
    project_type=None,
    task=None,
):
    """
    This wrapper method to filter the employees based on the certain filters.
    For example, when the timesheet_status is provided,
    it will filter the employees based on the timesheet status. After filtering the employees,
    it will return the employees and the count of the employees using the `filter_employees` method.
    """
    import frappe

    start = int(start)
    page_length = int(page_length)

    if employee_ids and isinstance(employee_ids, str):
        employee_ids = json.loads(employee_ids)

    common_filters = {
        "employee_name": employee_name,
        "department": department,
        "project": project,
        "status": status,
        "user_group": user_group,
        "reports_to": reports_to,
        "designation": designation,
        "customer": customer,
        "project_type": project_type,
        "task": task,
    }

    if not timesheet_status:
        employees, count = filter_employees(
            **common_filters,
            page_length=page_length,
            start=start,
            ids=employee_ids,
        )

        return employees, count

    if timesheet_status and isinstance(timesheet_status, str):
        timesheet_status = json.loads(timesheet_status)

    timesheet = frappe.qb.DocType("Timesheet")
    # get the list of the employees from the timesheet based on the timesheet status.
    employees = (
        frappe.qb.from_(timesheet)
        .select("employee")
        .where(timesheet.start_date >= getdate(start_date))
        .where(timesheet.end_date <= getdate(end_date))
        .where(timesheet.custom_weekly_approval_status.isin(timesheet_status))
        .groupby("employee")
        .orderby(timesheet.employee_name, order=frappe.qb.asc)
    ).run(as_dict=True)

    if not employees:
        return [], 0
    employees = [emp.employee for emp in employees]
    employees = employees[start : start + page_length]

    employees, count = filter_employees(
        **common_filters,
        ids=employees,
        page_length=page_length,
        start=start,
    )

    if start + page_length > count:
        page_length = count - start

    return employees, count


@error_logger
def _approve_or_reject_timesheet(
    timesheets: list,
    status: str,
    employee: str,
    dates: list[str] | None = None,
    note: str = "",
):
    if not dates:
        return

    # Convert dates to set for O(1) lookup
    dates_set = set(dates)

    # Filter timesheets first (no DB query)
    timesheets_to_process = [ts for ts in timesheets if str(ts.start_date) in dates_set]

    if not timesheets_to_process:
        return

    db.begin()
    try:
        # Calculate permission once instead of per timesheet
        has_permission = employee_has_higher_access(employee, ptype="write")

        from next_pms.timesheet.utils.rejection import apply_entry_rejection, return_timesheet_to_draft

        from next_pms.timesheet.api.approval_queue import _assert_can_act, _notify_company_hr

        for timesheet in timesheets_to_process:
            doc = get_doc("Timesheet", timesheet.name)
            doc.flags.skip_date_window_validation = True
            stage = _assert_can_act(doc)
            for log in doc.time_logs:
                if status == "Rejected":
                    apply_entry_rejection(log, note)
                else:
                    log.custom_entry_approval_status = status
                    log.custom_rejection_comment = None
                    log.custom_rejected_by = None
                    log.custom_rejected_on = None
            if status == "Rejected":
                doc.custom_approval_stage = "Rejected"
                return_timesheet_to_draft(doc)
            elif stage == "Pending Line Manager":
                # Line Manager done → hold for HR; do not submit yet.
                doc.custom_approval_status = "Pending HR Approval"
                doc.custom_weekly_approval_status = "Pending HR Approval"
                doc.custom_approval_stage = "Pending HR"
                doc.custom_line_manager_approved_by = session.user
                doc.save(ignore_permissions=has_permission)
                _notify_company_hr(doc)
            else:
                doc.custom_approval_status = "Approved"
                doc.custom_approval_stage = "Approved"
                doc.custom_hr_approved_by = session.user
                doc.save(ignore_permissions=has_permission)
                doc.submit()

        enqueue(
            trigger_notification_for_approved_or_rejected_timesheet,
            enqueue_after_commit=True,
            status=status,
            employee=employee,
            dates=dates,
            note=note,
            job_name="Timesheet Approval Notification",
        )
        db.commit()
    except:  # noqa: E722
        db.rollback()
        log_error(title=_("Error in Timesheet Approval"))
        subject = _("Error in Timesheet Approval")
        date_param = f"?date='{dates[0]}'" if dates else ""
        message = _(
            "An error occurred while processing the timesheet approval for {employee}. Please follow <a href='{link}'>link</a> to check the time-entries."
        ).format(
            employee=employee,
            link=f"/next-pms/team/employee/{employee}{date_param}",
        )
        sendmail(recipients=[session.user], subject=subject, message=message)


def trigger_notification_for_approved_or_rejected_timesheet(
    status: str, employee: str, dates: list[str] | None = None, note: str = ""
):
    import frappe

    if status not in ["Approved", "Rejected"]:
        return
    if status == "Approved":
        template = frappe.db.get_single_value("Timesheet Settings", "timesheet_approval_template")
    else:
        template = frappe.db.get_single_value("Timesheet Settings", "timesheet_rejection_template")

    if not template:
        return
    template = get_doc("Email Template", template)
    employee = get_doc("Employee", employee)
    email_message = ""
    if template.use_html:
        email_message = template.response_html
    else:
        email_message = template.response

    email_subject = template.subject
    args = {
        "employee": employee,
        "note": note,
        "dates": dates,
        "updated_by": get_value("User", frappe.session.user, "full_name"),
    }
    message = frappe.render_template(email_message, args)  # nosemgrep - trusted Email Template from DB
    subject = frappe.render_template(email_subject, args)  # nosemgrep - trusted Email Template from DB
    frappe.sendmail(recipients=employee.user_id, subject=subject, message=message)
