import { getMonthKey } from "@next-pms/design-system/date";

import type { AllocationDataProps, DateProps, EmployeeResourceObjectProps, EmployeeResourceProps } from "../store/types";
import type { RollupPeriod } from "../store/types";

export type RollupColumn = {
  key: string;
  label: string;
  dates: string[];
  weekKey?: string;
  weekIndex?: number;
  dateIndex?: number;
};

const VALID_ROLLUP_PERIODS: RollupPeriod[] = ["day", "week", "month"];

/** Coerce select-list / URL values that may arrive as string[] into a scalar. */
export const firstSelectValue = (value: unknown, fallback: string): string => {
  if (Array.isArray(value)) {
    const nested = value[0];
    if (Array.isArray(nested)) {
      return String(nested[0] || fallback);
    }
    return String(nested || fallback);
  }
  if (typeof value === "string" && value) {
    return value;
  }
  return fallback;
};

export const normalizeRollupPeriod = (
  rollupPeriod?: RollupPeriod | string | string[],
  combineWeekHours?: boolean
): RollupPeriod => {
  const raw = firstSelectValue(rollupPeriod, "");
  if (VALID_ROLLUP_PERIODS.includes(raw as RollupPeriod)) {
    return raw as RollupPeriod;
  }
  return combineWeekHours ? "week" : "day";
};

/** Round planned/actual hours for display and totals (avoids 3.6000000000000005). */
export const roundHours = (value: number | string | null | undefined, decimals = 1): number => {
  const num = Number(value);
  if (!Number.isFinite(num)) {
    return 0;
  }
  const factor = 10 ** decimals;
  return Math.round(num * factor) / factor;
};

export const formatHours = (value: number | string | null | undefined, decimals = 1): string => {
  return roundHours(value, decimals).toFixed(decimals);
};

export const getRollupColumns = (dates: DateProps[], period: RollupPeriod): RollupColumn[] => {
  if (period === "week") {
    return dates.map((week) => ({
      key: week.key,
      label: week.key,
      dates: week.dates,
      weekKey: week.key,
    }));
  }

  if (period === "month") {
    const monthMap = new Map<string, string[]>();

    dates.forEach((week) => {
      week.dates.forEach((date) => {
        const monthKey = getMonthKey(date);
        const bucket = monthMap.get(monthKey) ?? [];
        bucket.push(date);
        monthMap.set(monthKey, bucket);
      });
    });

    return Array.from(monthMap.entries()).map(([monthKey, monthDates]) => ({
      key: monthKey,
      label: monthKey,
      dates: monthDates,
    }));
  }

  return dates.flatMap((week, weekIndex) =>
    week.dates.map((date, dateIndex) => ({
      key: date,
      label: date,
      dates: [date],
      weekKey: week.key,
      weekIndex,
      dateIndex,
    }))
  );
};

const emptyPeriodData = (date: string): EmployeeResourceProps => ({
  date,
  total_allocated_hours: 0,
  total_working_hours: 0,
  total_worked_hours: 0,
  employee_resource_allocation_for_given_date: [],
  is_on_leave: false,
  total_leave_hours: 0,
  total_allocation_count: 0,
});

export const aggregateEmployeePeriod = (
  allDatesData: EmployeeResourceObjectProps,
  dates: string[],
  dailyWorkingHours: number
): EmployeeResourceProps => {
  if (dates.length === 1) {
    return (
      allDatesData[dates[0]] ?? {
        ...emptyPeriodData(dates[0]),
        total_working_hours: dailyWorkingHours,
      }
    );
  }

  const allocationsByName = new Map<string, AllocationDataProps>();
  let totalAllocatedHours = 0;
  let totalWorkedHours = 0;
  let totalWorkingHours = 0;
  let totalLeaveHours = 0;
  let isOnLeave = false;

  dates.forEach((date) => {
    const dayData = allDatesData[date];
    if (!dayData) {
      totalWorkingHours += dailyWorkingHours;
      return;
    }

    totalAllocatedHours += dayData.total_allocated_hours;
    totalWorkedHours += dayData.total_worked_hours;
    totalWorkingHours += dayData.total_working_hours;
    totalLeaveHours += dayData.total_leave_hours;
    isOnLeave = isOnLeave || dayData.is_on_leave;

    dayData.employee_resource_allocation_for_given_date?.forEach((allocation) => {
      allocationsByName.set(allocation.name, allocation);
    });
  });

  return {
    date: dates[0],
    total_allocated_hours: roundHours(totalAllocatedHours),
    total_worked_hours: roundHours(totalWorkedHours),
    total_working_hours: roundHours(totalWorkingHours),
    total_leave_hours: roundHours(totalLeaveHours),
    is_on_leave: isOnLeave,
    total_allocation_count: allocationsByName.size,
    employee_resource_allocation_for_given_date: Array.from(allocationsByName.values()),
  };
};
