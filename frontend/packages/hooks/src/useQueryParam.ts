/**
 * External dependencies.
 */
import { useState, useEffect, Dispatch, SetStateAction } from "react";
import { useLocation } from "react-router-dom";

type UseQueryParam<T> = [T, Dispatch<SetStateAction<T>>];

/**
 * Select-list filters historically wrote JSON arrays like ["employee"].
 * After another wrap that becomes [["employee"]], which breaks scalar readers
 * (e.g. rollup-period=["day"] is truthy but !== "day" → Month Total headers).
 */
function unwrapScalar(value: unknown): unknown {
    let current = value;
    while (Array.isArray(current)) {
        if (current.length === 0) {
            return undefined;
        }
        current = current[0];
    }
    return current;
}

function normalizeQueryParamValue<T>(rawValue: unknown, initialState: T): T {
    if (typeof initialState === "string") {
        const unwrapped = unwrapScalar(rawValue);
        if (typeof unwrapped === "string" && unwrapped !== "") {
            return unwrapped as T;
        }
        return initialState;
    }

    // Keep real multi-select arrays, but flatten accidental extra nesting:
    // [["a","b"]] → ["a","b"], [["a"]] → ["a"]
    if (Array.isArray(initialState) && Array.isArray(rawValue)) {
        if (rawValue.length === 1 && Array.isArray(rawValue[0])) {
            return rawValue[0] as T;
        }
        return rawValue as T;
    }

    return rawValue as T;
}

function parseQueryParamValue<T>(raw: string | null, initialState: T): T {
    if (raw === null || raw === "") {
        return initialState;
    }
    try {
        return normalizeQueryParamValue(JSON.parse(raw), initialState);
    } catch {
        return normalizeQueryParamValue(raw, initialState);
    }
}

function serializeQueryParamValue(value: unknown): string {
    if (typeof value === "string") {
        return JSON.stringify(value);
    }
    if (Array.isArray(value)) {
        // Defend against nested [["employee"]] writes from stale state
        const flat =
            value.length === 1 && Array.isArray(value[0]) ? value[0] : value;
        return JSON.stringify(flat);
    }
    return JSON.stringify(value);
}

export const useQueryParam = <T>(
    param: string,
    initialState: T,
): UseQueryParam<T> => {
    const location = useLocation();

    // State for managing the value derived from the query parameter
    const [value, setValue] = useState<T>(() => {
        if (typeof window === "undefined") return initialState;

        const searchParams = new URLSearchParams(window.location.search);
        return parseQueryParamValue(searchParams.get(param), initialState);
    });
    useEffect(() => {
        const currentSearchParams = new URLSearchParams(window.location.search);
        const normalized = normalizeQueryParamValue(value, initialState);

        // Update the query parameter with the current state value
        if (
            normalized !== null &&
            normalized !== "" &&
            !(Array.isArray(normalized) && normalized.length === 0)
        ) {
            currentSearchParams.set(param, serializeQueryParamValue(normalized));
        } else {
            // Remove the query parameter if the value is null or empty
            currentSearchParams.delete(param);
        }

        // Update the URL with the modified search parameters
        const newUrl = [window.location.pathname, currentSearchParams.toString()]
            .filter(Boolean)
            .join("?");

        // Update the browser's history without triggering a page reload
        window.history.replaceState(window.history.state, "", newUrl);
        // initialState is a stable default for this hook instance
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [param, value, location.pathname]);

    return [value, setValue];
};
