<template>
  <!-- After Frappe Helpdesk's view-controls/SortBy.vue (single sort: direction, then field) -->
  <div class="flex items-center">
    <Button
      class="rounded-e-none border-e"
      :icon="
        direction === 'asc'
          ? 'lucide-arrow-up-narrow-wide'
          : 'lucide-arrow-down-wide-narrow'
      "
      :tooltip="direction === 'asc' ? __('Ascending') : __('Descending')"
      :aria-label="direction === 'asc' ? __('Ascending') : __('Descending')"
      @click="
        emit(
          'update:modelValue',
          `${field} ${direction === 'asc' ? 'desc' : 'asc'}`,
        )
      "
    />
    <Autocomplete
      :model-value="field"
      :options="options"
      hide-search
      @update:model-value="
        (option) =>
          option && emit('update:modelValue', `${option.value} ${direction}`)
      "
    >
      <template #target="{ togglePopover }">
        <Button
          class="rounded-s-none"
          :label="hideLabel ? undefined : label"
          icon-right="lucide-chevron-down"
          @click="togglePopover()"
        />
      </template>
    </Autocomplete>
  </div>
</template>

<script setup>
import { computed } from "vue";
import { Autocomplete, Button } from "frappe-ui";
import { __ } from "../../boot";

/** v-model is "field asc|desc"; `options` the sortable fields [{ label, value }]. */
const props = defineProps({
  modelValue: { type: String, required: true },
  options: { type: Array, required: true },
  hideLabel: { type: Boolean, default: false },
});
const emit = defineEmits(["update:modelValue"]);

const field = computed(() => props.modelValue.split(" ")[0]);
const direction = computed(() =>
  props.modelValue.split(" ")[1] === "asc" ? "asc" : "desc",
);
const label = computed(
  () =>
    props.options.find((option) => option.value === field.value)?.label ||
    __("Sort"),
);
</script>
