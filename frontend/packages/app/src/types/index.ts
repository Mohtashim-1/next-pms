import { TaskStatusType } from "./task";
import { type ViewState } from "../store/view";
export type Employee = {
  name: string;
  image: string;
  employee_name: string;
};

export type WorkingFrequency = "Per Day" | "Per Week";

export interface TaskData {
  name: string;
  project: string;
  subject: string;
  project_name: string | null;
  priority: "Low" | "Medium" | "High" | "Urgent";
  status: TaskStatusType;
  description: string | null;
  custom_is_billable: boolean;
  project_default_is_billable?: boolean | number;
  custom_require_timesheet_description?: boolean | number;
  custom_show_description_in_approval?: boolean | number;
  custom_include_description_on_invoice?: boolean | number;
  actual_time: number;
  due_date: string;
  expected_time: number;
  _liked_by: string;
}

export type ProjectProps = {
  project_name: string;
  name: string;
};

export type sortOrder = "asc" | "desc";

export type fieldMetaProps = {
  label: string;
  fieldname: string;
  fieldtype: string;
  options?: string;
};

export interface DocMetaProps {
  default_fields: Array<fieldMetaProps>;
  doctype: string;
  fields: Array<fieldMetaProps>;
  title_field: string;
}
declare global {
  interface Window {
    frappe: {
      boot?: {
        user?: {
          roles?: string[];
          can_create: string[];
          can_write?: string[];
        };
        currencies?: string[];
        has_business_unit?: boolean;
        has_industry?: boolean;
        /** The user is a View-only Manager of some employees (Team page, read-only). */
        view_only_team?: boolean;
        desk_theme?: string;
        views: ViewState["views"];
        is_calendar_setup: boolean;
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        global_filters: { [key: string]: Array<any> };
      };
      realtime?: {
        on: (event: string, handler: (data: unknown) => void) => void;
        off: (event: string, handler: (data: unknown) => void) => void;
      };
    };
  }
}

export type Project = {
  name: string;
  project_name: string;
};
