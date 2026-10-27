<template>
  <!-- frappe-ui Autocomplete over a fixed list, as Helpdesk's quick filters and selects use it -->
  <Autocomplete
    class="w-full"
    :model-value="modelValue || null"
    :options="options"
    :placeholder="placeholder"
    :label="label"
    :hide-search="hideSearch"
    @update:model-value="
      (option) => emit('update:modelValue', option?.value ?? '')
    "
  />
  <p v-if="description" class="mt-1.5 text-p-xs text-ink-gray-5">
    {{ description }}
  </p>
</template>

<script setup>
import { Autocomplete } from "frappe-ui";

/** Pick one of a fixed list of options: [{ label, value, description? }] or groups [{ group, items }]. */
defineProps({
  modelValue: { type: [String, Number], default: "" },
  options: { type: Array, required: true },
  placeholder: { type: String, default: "" },
  label: { type: String, default: undefined },
  description: { type: String, default: "" },
  hideSearch: { type: Boolean, default: false },
});
const emit = defineEmits(["update:modelValue"]);
</script>
