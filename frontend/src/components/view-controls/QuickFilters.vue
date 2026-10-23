<template>
  <!-- Ported from Frappe Helpdesk's view-controls/QuickFilters.vue -->
  <div
    class="quick-filters -ms-1 flex flex-1 items-center gap-2 overflow-x-auto py-1 pe-4 ps-1"
  >
    <div
      v-for="field in fields"
      :key="field.name"
      :class="field.type === 'DateRange' ? 'min-w-56' : 'min-w-40'"
    >
      <FilterValue
        :field="field"
        :operator="operatorFor(field)"
        :model-value="valueOf(field)"
        :placeholder="field.label"
        @update:model-value="(value) => apply(field, value)"
      />
    </div>
  </div>
</template>

<script setup>
import { defaultOperator, shownValue } from "./operators";
import FilterValue from "./FilterValue.vue";

/** `fields`: [{ name, label, type: Data|Select|Link|Check|Int|Date|DateRange, options?, doctype? }]. */
const props = defineProps({
  fields: { type: Array, required: true },
  conditions: { type: Array, required: true },
});
const emit = defineEmits(["apply"]);

function operatorFor(field) {
  return field.type === "DateRange" ? "between" : defaultOperator(field.type);
}

function valueOf(field) {
  const condition = props.conditions.find(
    (item) => item[0] === field.name && item[1] === operatorFor(field),
  );
  return condition
    ? shownValue(condition[2])
    : field.type === "DateRange"
      ? []
      : "";
}

function apply(field, value) {
  const others = props.conditions.filter((item) => item[0] !== field.name);
  const empty =
    value === "" ||
    value === null ||
    value === undefined ||
    (Array.isArray(value) && !value.length);
  if (empty) {
    emit("apply", others);
    return;
  }
  const operator = operatorFor(field);
  emit("apply", [
    ...others,
    [field.name, operator, operator === "like" ? `%${value}%` : value],
  ]);
}
</script>

<style scoped>
.quick-filters {
  scrollbar-width: none;
}
.quick-filters::-webkit-scrollbar {
  display: none;
}
</style>
