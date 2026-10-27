<template>
  <pre
    class="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-outline-gray-1 bg-surface-gray-1 p-3 font-mono text-xs leading-relaxed text-ink-gray-7"
    >{{ text }}</pre>
</template>

<script setup>
/** Code, JSON or Markdown shown as plain text, never rendered as HTML. */
defineProps({ text: { type: String, default: "" } });
</script>
