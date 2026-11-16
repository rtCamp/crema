<template>
  <section
    class="flex flex-col gap-4 border-b border-outline-gray-1 py-5 last:border-b-0"
  >
    <div v-if="title" class="flex flex-col gap-0.5">
      <h2 class="text-base font-semibold text-ink-gray-9">{{ title }}</h2>
      <p v-if="description" class="text-p-sm text-ink-gray-5">
        {{ description }}
      </p>
    </div>
    <div
      :class="
        columns === 1
          ? 'flex flex-col gap-4'
          : 'grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2'
      "
    >
      <slot />
    </div>
  </section>
</template>

<script setup>
/** A section of a form view, its fields in one or two columns. */
defineProps({
  title: { type: String, default: "" },
  description: { type: String, default: "" },
  columns: { type: Number, default: 2 },
});
</script>
