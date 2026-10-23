import { reactive, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

/**
 * A reactive object kept in step with the URL's query string, so a filtered,
 * sorted and paged view can be shared and survives a reload. Each key's type
 * comes from its default: a number, an array of strings, a boolean or a
 * string. Values equal to their default are left out of the URL.
 */
export function useQueryState(defaults) {
  const route = useRoute();
  const router = useRouter();
  const routeName = route.name;
  const state = reactive(clone(defaults));

  function parse(key, raw) {
    const fallback = defaults[key];
    if (raw === undefined || raw === null) {
      return clone(fallback);
    }
    if (Array.isArray(fallback)) {
      return [].concat(raw).filter(Boolean).map(String);
    }
    const text = Array.isArray(raw) ? raw[0] : raw;
    if (typeof fallback === "number") {
      const number = Number(text);
      return Number.isFinite(number) ? number : fallback;
    }
    if (typeof fallback === "boolean") {
      return text === "1" || text === "true";
    }
    return String(text ?? "");
  }

  function readQuery(query) {
    for (const key of Object.keys(defaults)) {
      const value = parse(key, query[key]);
      if (JSON.stringify(value) !== JSON.stringify(state[key])) {
        state[key] = value;
      }
    }
  }

  function toQuery() {
    const query = {};
    for (const key of Object.keys(defaults)) {
      const value = state[key];
      if (JSON.stringify(value) === JSON.stringify(defaults[key])) {
        continue;
      }
      if (Array.isArray(value)) {
        if (value.length) {
          query[key] = [...value];
        }
      } else if (typeof value === "boolean") {
        query[key] = value ? "1" : "0";
      } else if (value !== "" && value !== null && value !== undefined) {
        query[key] = String(value);
      }
    }
    return query;
  }

  readQuery(route.query);

  watch(
    () => route.query,
    (query) => {
      if (route.name === routeName) {
        readQuery(query);
      }
    },
  );

  watch(
    state,
    () => {
      if (route.name !== routeName) {
        return;
      }
      const query = toQuery();
      const current = {};
      for (const key of Object.keys(defaults)) {
        if (route.query[key] !== undefined) {
          current[key] = route.query[key];
        }
      }
      if (JSON.stringify(query) !== JSON.stringify(current)) {
        const others = { ...route.query };
        for (const key of Object.keys(defaults)) {
          delete others[key];
        }
        router.replace({ query: { ...others, ...query } });
      }
    },
    { deep: true },
  );

  function reset(keys = Object.keys(defaults)) {
    for (const key of keys) {
      state[key] = clone(defaults[key]);
    }
  }

  return { state, reset };
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}
