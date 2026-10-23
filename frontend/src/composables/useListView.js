import { computed, ref, watch } from "vue";
import { frappeCall, getList } from "../api/client";
import { useQueryState } from "./useQueryState";

/**
 * The data behind a list page, after Frappe Helpdesk's ListViewBuilder: conditions
 * ([field, operator, value]), one sort and a page length that "Load more" grows, all kept
 * in the URL (?filters=…&sort=…&count=…) so a view can be shared and survives a reload.
 *
 * Server mode (`doctype`) reads through frappe.client.get_list and get_count, which apply
 * the user's permissions. Client mode (`source`, a ref of every row) filters, sorts and
 * pages rows the console already has, for endpoints that return everything at once.
 */
export function useListView({
  doctype,
  fields,
  source,
  baseFilters = () => [],
  defaultSort,
  extra = {},
}) {
  const { state: q, reset } = useQueryState({
    filters: "",
    sort: defaultSort,
    count: 20,
    ...extra,
  });

  const conditions = computed(() => {
    try {
      const parsed = JSON.parse(q.filters || "[]");
      return Array.isArray(parsed)
        ? parsed.filter((item) => Array.isArray(item) && item.length >= 2)
        : [];
    } catch {
      return [];
    }
  });

  function applyFilters(next) {
    q.filters = next.length ? JSON.stringify(next) : "";
    limit.value = q.count;
  }

  function applySort(next) {
    q.sort = next;
  }

  // How many rows are shown: the page length, plus every "Load more".
  const limit = ref(q.count);
  function setCount(count) {
    q.count = count;
    limit.value = count;
  }
  function loadMore() {
    limit.value += q.count;
  }

  const serverRows = ref([]);
  const serverTotal = ref(null);
  const loading = ref(false);
  const error = ref(null);
  let request = 0;

  async function reload() {
    if (!doctype) {
      return;
    }
    const current = ++request;
    const filters = [...baseFilters(), ...conditions.value];
    loading.value = true;
    error.value = null;
    try {
      const [rows, total] = await Promise.all([
        getList(doctype, {
          fields,
          filters,
          orderBy: q.sort,
          pageLength: limit.value,
        }),
        frappeCall("frappe.client.get_count", { doctype, filters }),
      ]);
      if (current === request) {
        serverRows.value = rows || [];
        serverTotal.value = total ?? 0;
      }
    } catch (failure) {
      if (current === request) {
        error.value = failure;
      }
    } finally {
      if (current === request) {
        loading.value = false;
      }
    }
  }

  const matching = computed(() => {
    if (doctype) {
      return [];
    }
    const all = (source?.value || []).filter((row) =>
      conditions.value.every((condition) => matches(row, condition)),
    );
    const [field, order] = (q.sort || "").split(" ");
    if (!field) {
      return all;
    }
    const sign = order === "asc" ? 1 : -1;
    return [...all].sort((a, b) => compare(a[field], b[field]) * sign);
  });

  const rows = computed(() =>
    doctype ? serverRows.value : matching.value.slice(0, limit.value),
  );
  const total = computed(() =>
    doctype ? serverTotal.value : matching.value.length,
  );

  if (doctype) {
    watch(
      () =>
        JSON.stringify([baseFilters(), conditions.value, q.sort, limit.value]),
      () => reload(),
      { immediate: true },
    );
  }

  return {
    q,
    reset,
    rows,
    total,
    loading,
    error,
    conditions,
    applyFilters,
    applySort,
    setCount,
    loadMore,
    reload,
  };
}

function compare(left, right) {
  if (typeof left === "number" || typeof right === "number") {
    return (left || 0) - (right || 0);
  }
  return String(left ?? "").localeCompare(String(right ?? ""));
}

/** Whether a row meets one condition, for lists filtered in the browser. */
export function matches(row, [field, operator, value]) {
  const actual = row[field];
  const text = (item) => String(item ?? "").toLowerCase();
  const pattern = (item) => text(item).replaceAll("%", "");
  switch (String(operator).toLowerCase()) {
    case "=":
      return Array.isArray(actual)
        ? actual.includes(value)
        : text(actual) === text(value);
    case "!=":
      return Array.isArray(actual)
        ? !actual.includes(value)
        : text(actual) !== text(value);
    case "like":
      return (Array.isArray(actual) ? actual.join(" ") : text(actual))
        .toLowerCase()
        .includes(pattern(value));
    case "not like":
      return !(Array.isArray(actual) ? actual.join(" ") : text(actual))
        .toLowerCase()
        .includes(pattern(value));
    case ">":
      return Number(actual) > Number(value);
    case "<":
      return Number(actual) < Number(value);
    case ">=":
      return Number(actual) >= Number(value);
    case "<=":
      return Number(actual) <= Number(value);
    case "is":
      return value === "set"
        ? Boolean(actual) && actual.length !== 0
        : !actual || actual.length === 0;
    default:
      return true;
  }
}
