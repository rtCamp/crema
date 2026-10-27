<template>
  <section
    class="flex min-w-0 flex-col gap-3 rounded-lg border border-outline-gray-2 bg-surface-cards p-4"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h2 class="text-lg font-medium text-ink-gray-9">{{ title }}</h2>
      <slot name="actions" />
    </div>
    <slot />
  </section>
</template>

<script setup>
/** A titled chart card on the overview. */
defineProps({
  title: { type: String, required: true },
  boxed: { type: Boolean, default: true },
});
</script>
