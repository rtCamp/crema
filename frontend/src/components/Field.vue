<template>
  <!--
    A labelled value in a record's side panel: a fixed-width label on the left and the value on the right. An editable value is a borderless
    control (.inline-field in index.css) that shows its edges only on hover and focus.
  -->
  <div
    class="flex gap-2 leading-5"
    :class="top ? 'items-start' : 'items-center'"
  >
    <div
      class="flex w-[106px] shrink-0 items-center gap-0.5 truncate text-base text-ink-gray-5"
      :class="top ? 'pt-1' : ''"
    >
      <Tooltip :text="label"
        ><span class="truncate">{{ label }}</span></Tooltip
      >
      <span v-if="required" class="text-ink-red-6" aria-hidden="true">*</span>
    </div>
    <div
      class="inline-field -m-1 flex min-h-[28px] min-w-0 flex-1 items-center break-words p-1 text-base text-ink-gray-8"
      :class="mono ? 'font-mono text-sm' : ''"
    >
      <slot>{{ display(value) }}</slot>
    </div>
  </div>
</template>

<script setup>
import { Tooltip } from "frappe-ui";
import { display } from "../utils";

defineProps({
  label: { type: String, required: true },
  value: { type: [String, Number, Boolean], default: null },
  mono: { type: Boolean, default: false },
  required: { type: Boolean, default: false },
  /** Label at the top, for a value of several lines. */
  top: { type: Boolean, default: false },
});
</script>
