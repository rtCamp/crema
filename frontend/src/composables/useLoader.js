import { ref, shallowRef } from "vue";

/**
 * Run `fetcher` and keep its result, whether it is loading and why it failed.
 * A newer `load()` wins over a slower earlier one.
 */
export function useLoader(fetcher, { immediate = true, initial = null } = {}) {
  const data = ref(initial);
  const loading = ref(false);
  const error = shallowRef(null);
  let latest = 0;

  async function load(...args) {
    const request = ++latest;
    loading.value = true;
    error.value = null;
    try {
      const result = await fetcher(...args);
      if (request === latest) {
        data.value = result;
      }
      return result;
    } catch (failure) {
      if (request === latest) {
        error.value = failure;
      }
      return undefined;
    } finally {
      if (request === latest) {
        loading.value = false;
      }
    }
  }

  if (immediate) {
    load();
  }

  return { data, loading, error, load };
}
