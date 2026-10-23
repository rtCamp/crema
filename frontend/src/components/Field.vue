<template>
  <!-- A labelled value in a side panel, laid out as Helpdesk's FieldLabel + TicketField rows -->
  <div class="flex items-start gap-2 leading-5">
    <div class="w-[106px] shrink-0 truncate text-base text-ink-gray-5">
      <Tooltip :text="label"
        ><span>{{ label }}</span></Tooltip
      >
    </div>
    <div
      class="min-h-5 min-w-0 flex-1 break-words text-base text-ink-gray-8"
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
});
</script>
