<template>
  <!-- One filter value control, by field type (after Helpdesk's QuickFilterField / FilterValueEditor) -->
  <OptionPicker
    v-if="operator === 'is'"
    :model-value="modelValue"
    :options="setOptions"
    :placeholder="placeholder"
    hide-search
    @update:model-value="(value) => emit('update:modelValue', value)"
  />
  <OptionPicker
    v-else-if="field.type === 'Select' || field.type === 'Check'"
    :model-value="modelValue"
    :options="field.type === 'Check' ? checkOptions : field.options"
    :placeholder="placeholder"
    @update:model-value="(value) => emit('update:modelValue', value)"
  />
  <LinkPicker
    v-else-if="field.type === 'Link'"
    :model-value="modelValue"
    :doctype="field.doctype"
    :title-field="field.titleField || ''"
    :placeholder="placeholder"
    @update:model-value="(value) => emit('update:modelValue', value)"
  />
  <DateRangePicker
    v-else-if="field.type === 'DateRange'"
    class="w-full"
    :model-value="Array.isArray(modelValue) ? modelValue : []"
    :placeholder="placeholder"
    @update:model-value="
      (value) => emit('update:modelValue', value && value.length ? value : '')
    "
  />
  <DatePicker
    v-else-if="field.type === 'Date'"
    class="w-full"
    :model-value="modelValue || ''"
    :placeholder="placeholder"
    @update:model-value="(value) => emit('update:modelValue', value)"
  />
  <TextInput
    v-else
    class="w-full"
    :type="field.type === 'Int' ? 'number' : 'text'"
    :model-value="shownValue(modelValue)"
    :debounce="400"
    :placeholder="placeholder"
    @update:model-value="(value) => emit('update:modelValue', value)"
  />
</template>

<script setup>
import { DatePicker, DateRangePicker, TextInput } from "frappe-ui";
import { __ } from "../../boot";
import { shownValue } from "./operators";
import LinkPicker from "../LinkPicker.vue";
import OptionPicker from "../OptionPicker.vue";

defineProps({
  field: { type: Object, required: true },
  modelValue: { type: [String, Number, Array, Boolean], default: "" },
  operator: { type: String, default: "=" },
  placeholder: { type: String, default: "" },
});
const emit = defineEmits(["update:modelValue"]);

const setOptions = [
  { label: __("set"), value: "set" },
  { label: __("not set"), value: "not set" },
];
const checkOptions = [
  { label: __("Yes"), value: 1 },
  { label: __("No"), value: 0 },
];
</script>
