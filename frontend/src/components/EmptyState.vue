<template>
  <!-- Ported from Frappe Helpdesk's components/EmptyState.vue (default variant) -->
  <div class="flex flex-col items-center gap-2 text-center">
    <span
      v-if="icon"
      :class="icon"
      class="size-10 text-ink-gray-4"
      aria-hidden="true"
    />
    <div class="flex flex-col items-center justify-center gap-0.5">
      <span class="text-lg font-medium text-ink-gray-8">{{ title }}</span>
      <span
        v-if="description"
        class="mt-1 max-w-md text-center text-p-base text-ink-gray-6"
        >{{ description }}</span
      >
    </div>
    <slot />
  </div>
</template>

<script setup>
defineProps({
  title: { type: String, required: true },
  description: { type: String, default: "" },
  icon: { type: String, default: "lucide-inbox" },
});
</script>
