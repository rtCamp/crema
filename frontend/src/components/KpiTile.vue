<template>
  <div
    class="flex min-w-0 flex-col gap-1.5 rounded-lg border border-outline-gray-2 bg-surface-cards px-4 py-3.5"
  >
    <span class="text-xs text-ink-gray-5">{{ label }}</span>
    <span class="tabular-nums text-2xl font-semibold" :class="toneClass">{{
      display(value)
    }}</span>
    <span v-if="note" class="text-xs text-ink-gray-5">{{ note }}</span>
  </div>
</template>

<script setup>
import { computed } from "vue";
import { display } from "../utils";

const props = defineProps({
  label: { type: String, required: true },
  value: { type: [Number, String], default: null },
  note: { type: String, default: "" },
  tone: { type: String, default: "" },
});

const toneClass = computed(
  () =>
    ({
      amber: "text-ink-amber-6",
      red: "text-ink-red-6",
      green: "text-ink-green-6",
      blue: "text-ink-blue-6",
    })[props.tone] || "text-ink-gray-9",
);
</script>
