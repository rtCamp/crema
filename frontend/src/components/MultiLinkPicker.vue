<template>
  <div class="flex flex-col gap-2">
    <Autocomplete
      class="w-full"
      multiple
      :model-value="modelValue"
      :options="options"
      :loading="search.loading.value"
      :placeholder="placeholder"
      :label="label"
      @update:query="onQuery"
      @update:model-value="
        (selected) =>
          emit(
            'update:modelValue',
            (selected || []).map((option) => option?.value ?? option),
          )
      "
    >
      <template v-if="disabled" #target>
        <span />
      </template>
    </Autocomplete>
    <p v-if="description" class="text-p-xs text-ink-gray-5">
      {{ description }}
    </p>
    <div v-if="modelValue.length" class="flex flex-wrap gap-1.5">
      <Badge v-for="value in modelValue" :key="value" size="lg" :label="value">
        <template v-if="!disabled" #suffix>
          <button
            type="button"
            class="-me-1 flex size-4 items-center justify-center rounded-full hover:bg-surface-gray-4"
            :aria-label="__('Remove {0}', [value])"
            @click="remove(value)"
          >
            <span class="lucide-x size-3" aria-hidden="true" />
          </button>
        </template>
      </Badge>
    </div>
    <p v-else-if="emptyText" class="text-p-sm text-ink-gray-5">
      {{ emptyText }}
    </p>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { Autocomplete, Badge } from "frappe-ui";
import { __ } from "../boot";
import { getList } from "../api/client";
import { useLoader } from "../composables/useLoader";

/** Pick several records of `doctype` (DocTypes, Roles...), searched on the server; shown as chips. */
const props = defineProps({
  modelValue: { type: Array, default: () => [] },
  doctype: { type: String, default: "DocType" },
  placeholder: { type: String, default: "" },
  label: { type: String, default: undefined },
  description: { type: String, default: undefined },
  disabled: { type: Boolean, default: false },
  emptyText: { type: String, default: "" },
});
const emit = defineEmits(["update:modelValue"]);

const search = useLoader(
  (text) =>
    getList(props.doctype, {
      fields: ["name"],
      filters: text ? [["name", "like", `%${text}%`]] : [],
      orderBy: "name asc",
      pageLength: 20,
    }),
  { immediate: false, initial: [] },
);

const options = computed(() => {
  const names = new Set(props.modelValue);
  for (const row of search.data.value || []) {
    names.add(row.name);
  }
  return [...names].map((name) => ({ label: name, value: name }));
});

let timer = null;
const query = ref("");
function onQuery(text) {
  query.value = text || "";
  clearTimeout(timer);
  timer = setTimeout(() => search.load(query.value), 250);
}

onMounted(() => {
  if (!props.disabled) {
    search.load("");
  }
});

function remove(value) {
  emit(
    "update:modelValue",
    props.modelValue.filter((item) => item !== value),
  );
}
</script>
