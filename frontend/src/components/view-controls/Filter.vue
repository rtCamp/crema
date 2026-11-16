<template>
  <!-- After Frappe Helpdesk's view-controls/filter/Filter.vue: conditions on any listed field -->
  <Popover>
    <template #trigger>
      <Button
        :label="hideLabel ? undefined : __('Filter')"
        icon-left="lucide-list-filter"
        :aria-label="__('Filter')"
      >
        <template v-if="conditions.length" #suffix>
          <span
            class="flex h-5 w-5 items-center justify-center rounded-[5px] bg-surface-base pt-px text-xs font-medium text-ink-gray-8 shadow-sm"
          >
            {{ conditions.length }}
          </span>
        </template>
      </Button>
    </template>
    <template #default="{ close }">
      <div class="flex w-[min(36rem,90vw)] flex-col gap-3 p-2">
        <p
          v-if="!draft.length"
          class="flex h-7 items-center px-1 text-sm text-ink-gray-5"
        >
          {{ __("Empty - Choose a field to filter by") }}
        </p>
        <div
          v-for="(row, index) in draft"
          :key="index"
          class="flex flex-col gap-2 sm:flex-row sm:items-center"
        >
          <span
            class="w-12 shrink-0 text-end text-sm text-ink-gray-5 max-sm:text-start"
          >
            {{ index === 0 ? __("Where") : __("And") }}
          </span>
          <div class="w-full sm:w-36">
            <OptionPicker
              :model-value="row[0]"
              :options="fieldOptions"
              @update:model-value="(name) => setField(index, name)"
            />
          </div>
          <div class="w-full sm:w-28">
            <OptionPicker
              :model-value="row[1]"
              :options="operatorsFor(fieldOf(row[0]).type)"
              hide-search
              @update:model-value="(operator) => (row[1] = operator)"
            />
          </div>
          <div class="w-full min-w-0 flex-1">
            <FilterValue
              :field="fieldOf(row[0])"
              :operator="row[1]"
              :model-value="row[2]"
              @update:model-value="
                (value) => (row[2] = storedValue(row[1], value))
              "
            />
          </div>
          <Button
            variant="ghost"
            icon="lucide-x"
            :aria-label="__('Remove')"
            @click="draft.splice(index, 1)"
          />
        </div>
        <div class="flex items-center justify-between gap-2">
          <div class="w-40">
            <OptionPicker
              :model-value="''"
              :options="fieldOptions"
              :placeholder="__('+ Add filter')"
              @update:model-value="add"
            />
          </div>
          <div class="flex gap-2">
            <Button
              v-if="draft.length"
              variant="ghost"
              :label="__('Clear filters')"
              @click="clear(close)"
            />
            <Button
              variant="solid"
              :label="__('Apply')"
              @click="apply(close)"
            />
          </div>
        </div>
      </div>
    </template>
  </Popover>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { Button, Popover } from "frappe-ui";
import { __ } from "../../boot";
import { defaultOperator, operatorsFor, storedValue } from "./operators";
import FilterValue from "./FilterValue.vue";
import OptionPicker from "../OptionPicker.vue";

/** `fields` are the filterable fields; `conditions` the applied [field, operator, value] list. */
const props = defineProps({
  fields: { type: Array, required: true },
  conditions: { type: Array, required: true },
  hideLabel: { type: Boolean, default: false },
});
const emit = defineEmits(["apply"]);

const draft = ref([]);
watch(
  () => props.conditions,
  (value) => {
    draft.value = JSON.parse(JSON.stringify(value));
  },
  { immediate: true },
);

const fieldOptions = computed(() =>
  props.fields.map((field) => ({ label: field.label, value: field.name })),
);

function fieldOf(name) {
  return (
    props.fields.find((field) => field.name === name) || {
      name,
      label: name,
      type: "Data",
    }
  );
}

function add(name) {
  if (name) {
    draft.value.push([name, defaultOperator(fieldOf(name).type), ""]);
  }
}

function setField(index, name) {
  draft.value[index] = [name, defaultOperator(fieldOf(name).type), ""];
}

function apply(close) {
  emit(
    "apply",
    draft.value.filter(
      (row) =>
        row[0] && row[2] !== "" && row[2] !== undefined && row[2] !== null,
    ),
  );
  close();
}

function clear(close) {
  draft.value = [];
  emit("apply", []);
  close();
}
</script>
