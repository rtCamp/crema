<template>
  <!-- Ported from Frappe Helpdesk's components/Section.vue: a collapsible section of a record's side panel -->
  <div class="px-4">
    <div
      class="section-header sticky top-0 z-10 flex cursor-pointer select-none items-center gap-1 bg-surface-base py-3.5"
      @click="opened = !opened"
    >
      <span class="text-base font-medium text-ink-gray-8">{{ label }}</span>
      <span
        class="lucide-chevron-right size-3.5 text-ink-gray-5 transition-transform"
        :class="{ 'rotate-90': opened }"
        aria-hidden="true"
      />
      <span class="ms-auto flex items-center gap-1" @click.stop
        ><slot name="actions"
      /></span>
    </div>
    <div v-show="opened" class="space-y-2.5 pb-3 pt-0.5">
      <slot />
    </div>
  </div>
</template>

<script setup>
import { ref } from "vue";

const props = defineProps({
  label: { type: String, required: true },
  open: { type: Boolean, default: true },
});
const opened = ref(props.open);
</script>
