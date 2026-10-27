<template>
  <!-- A Link field: frappe-ui Autocomplete searching the DocType on the server -->
  <Autocomplete
    class="w-full"
    :model-value="
      modelValue ? { label: labelFor(modelValue), value: modelValue } : null
    "
    :options="options"
    :loading="search.loading.value"
    :placeholder="placeholder"
    :label="label"
    @update:query="onQuery"
    @update:model-value="
      (option) => emit('update:modelValue', option?.value ?? '')
    "
  />
</template>

<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { Autocomplete } from "frappe-ui";
import { getList } from "../api/client";
import { useLoader } from "../composables/useLoader";

/**
 * Pick a record of `doctype` by searching on the server through frappe.client.get_list,
 * so the user sees only records they may read.
 */
const props = defineProps({
  modelValue: { type: String, default: "" },
  doctype: { type: String, default: "DocType" },
  /** A second field searched and shown with the name, e.g. full_name. */
  titleField: { type: String, default: "" },
  placeholder: { type: String, default: "" },
  label: { type: String, default: undefined },
  exclude: { type: Array, default: () => [] },
  /** Options shown before any search, e.g. users with a Crema role: [{ label, value }]. */
  suggestions: { type: Array, default: () => [] },
  /** Filters every search keeps to, e.g. [["user_type", "=", "System User"]]. */
  filters: { type: Array, default: () => [] },
});
const emit = defineEmits(["update:modelValue"]);

const query = ref("");
const search = useLoader(
  (text) => {
    const pattern = `%${text}%`;
    return getList(props.doctype, {
      fields: props.titleField ? ["name", props.titleField] : ["name"],
      filters: [
        ...props.filters,
        ...(text && !props.titleField ? [["name", "like", pattern]] : []),
      ],
      orFilters:
        text && props.titleField
          ? [
              ["name", "like", pattern],
              [props.titleField, "like", pattern],
            ]
          : undefined,
      orderBy: "name asc",
      pageLength: 20,
    });
  },
  { immediate: false, initial: [] },
);

const options = computed(() => {
  const seen = new Set(props.exclude);
  const list = [];
  const add = (value, label) => {
    if (value && !seen.has(value)) {
      seen.add(value);
      list.push({ label: label || value, value });
    }
  };
  if (!query.value) {
    for (const option of props.suggestions) {
      add(option.value, option.label);
    }
  }
  for (const row of search.data.value || []) {
    const title = props.titleField ? row[props.titleField] : "";
    add(
      row.name,
      title && title !== row.name ? `${title} (${row.name})` : row.name,
    );
  }
  return list;
});

// The chosen record's title, read on its own: it need not be among the first results.
const chosen = useLoader(
  (value) =>
    getList(props.doctype, {
      fields: ["name", props.titleField],
      filters: [["name", "=", value]],
      pageLength: 1,
    }),
  { immediate: false, initial: [] },
);
watch(
  () => props.modelValue,
  (value) => {
    if (value && props.titleField) {
      chosen.load(value);
    }
  },
  { immediate: true },
);

function labelFor(value) {
  const found = options.value.find((option) => option.value === value);
  if (found) {
    return found.label;
  }
  const row = (chosen.data.value || []).find((item) => item.name === value);
  return row?.[props.titleField] || value;
}

let timer = null;
function onQuery(text) {
  query.value = text || "";
  clearTimeout(timer);
  timer = setTimeout(() => search.load(query.value), 250);
}

onMounted(() => search.load(""));
</script>
