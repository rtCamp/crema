<template>
  <!-- The bar above a list, laid out as Frappe Helpdesk's ListViewBuilder does -->
  <div class="flex items-center justify-between gap-2 px-3 pb-4 pt-3 sm:px-5">
    <template v-if="!isMobileView">
      <slot name="before" />
      <QuickFilters
        v-if="quickFields.length"
        :fields="quickFields"
        :conditions="conditions"
        @apply="(next) => emit('apply', next)"
      />
      <div v-else class="flex-1" />
      <div class="-ms-2 h-5 border-s" />
      <div class="flex h-full items-start justify-end gap-2 py-1 ps-0.5">
        <slot name="actions" />
        <Reload :loading="loading" @click="emit('reload')" />
        <Filter
          :fields="fields"
          :conditions="conditions"
          @apply="(next) => emit('apply', next)"
        />
        <SortBy
          v-if="sortOptions.length"
          :model-value="sort"
          :options="sortOptions"
          @update:model-value="(value) => emit('sort', value)"
        />
      </div>
    </template>
    <div v-else class="flex w-full flex-col gap-2">
      <slot name="before" />
      <div class="flex w-full items-center justify-between">
        <Filter
          :fields="fields"
          :conditions="conditions"
          @apply="(next) => emit('apply', next)"
        />
        <div class="flex items-center gap-2">
          <slot name="actions" />
          <Reload :loading="loading" @click="emit('reload')" />
          <SortBy
            v-if="sortOptions.length"
            hide-label
            :model-value="sort"
            :options="sortOptions"
            @update:model-value="(value) => emit('sort', value)"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from "vue";
import { useScreenSize } from "../../composables/useScreenSize";
import Filter from "./Filter.vue";
import QuickFilters from "./QuickFilters.vue";
import Reload from "./Reload.vue";
import SortBy from "./SortBy.vue";

/** `fields`: filterable fields; those with `quick: true` also show as quick filters. */
const props = defineProps({
  fields: { type: Array, required: true },
  conditions: { type: Array, required: true },
  sort: { type: String, default: "" },
  sortOptions: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
});
const emit = defineEmits(["apply", "sort", "reload"]);
const { isMobileView } = useScreenSize();
const quickFields = computed(() => props.fields.filter((field) => field.quick));
</script>
